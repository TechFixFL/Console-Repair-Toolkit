"""Native 64-bit Windows CH341A SPI NOR Flasher (Read / Write / Verify / Erase).

Uses WCH's signed 64-bit CH341DLLA64.DLL talking to the standard CH341W64.SYS driver
(no Zadig/WinUSB driver swap required — works alongside NeoProgrammer / ASProgrammer).
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable

# Standard JEDEC SPI NOR Flash Commands
CMD_WRITE_ENABLE = 0x06
CMD_WRITE_DISABLE = 0x04
CMD_READ_STATUS_1 = 0x05
CMD_WRITE_STATUS_1 = 0x01
CMD_READ_DATA = 0x03
CMD_PAGE_PROGRAM = 0x02
CMD_SECTOR_ERASE_4K = 0x20
CMD_CHIP_ERASE = 0xC7
CMD_JEDEC_ID = 0x9F

STATUS_BUSY_BIT = 0x01
STATUS_WEL_BIT = 0x02
STATUS_BP_MASK = 0x1C  # BP0, BP1, BP2 block-protect bits

PAGE_SIZE = 256
SECTOR_SIZE = 4096
READ_CHUNK = 2048  # Verified reliable SPI bulk transfer chunk size for CH341A
PS5_NOR_SIZE = 2_097_152  # 2 MB (16 Mbit)


@dataclass(frozen=True)
class SpiChipInfo:
    jedec_bytes: bytes
    manufacturer: str
    model: str
    size_bytes: int | None
    voltage: str
    is_ps5_2mb: bool
    note: str = ""

    @property
    def jedec_hex(self) -> str:
        return " ".join(f"{b:02X}" for b in self.jedec_bytes)


KNOWN_JEDEC_CHIPS: dict[bytes, tuple[str, str, int, str, str]] = {
    bytes((0xEF, 0x40, 0x15)): ("Winbond", "W25Q16JV / BV", 2 * 1024 * 1024, "3.3V", "Standard PS5 2 MB NOR"),
    bytes((0xEF, 0x70, 0x15)): ("Winbond", "W25Q16JV-IM", 2 * 1024 * 1024, "3.3V", "PS5 2 MB NOR (IM variant)"),
    bytes((0xEF, 0x60, 0x15)): ("Winbond", "W25Q16JW", 2 * 1024 * 1024, "1.8V", "WARNING: 1.8V chip — use 1.8V adapter!"),
    bytes((0xC2, 0x20, 0x15)): ("Macronix", "MX25L1606E / 1633E", 2 * 1024 * 1024, "3.3V", "Compatible 2 MB 3.3V NOR"),
    bytes((0xC2, 0x25, 0x35)): ("Macronix", "MX25U1635F", 2 * 1024 * 1024, "1.8V", "WARNING: 1.8V chip — use 1.8V adapter!"),
    bytes((0xC8, 0x40, 0x15)): ("GigaDevice", "GD25Q16C / E", 2 * 1024 * 1024, "3.3V", "Compatible 2 MB 3.3V NOR"),
    bytes((0xC8, 0x60, 0x15)): ("GigaDevice", "GD25LQ16", 2 * 1024 * 1024, "1.8V", "WARNING: 1.8V chip — use 1.8V adapter!"),
    bytes((0x1C, 0x70, 0x15)): ("EON", "EN25QH16", 2 * 1024 * 1024, "3.3V", "Compatible 2 MB 3.3V NOR"),
    bytes((0xEF, 0x40, 0x16)): ("Winbond", "W25Q32JV", 4 * 1024 * 1024, "3.3V", "4 MB chip (not standard 2 MB PS5 NOR)"),
    bytes((0xEF, 0x40, 0x18)): ("Winbond", "W25Q128JV", 16 * 1024 * 1024, "3.3V", "16 MB chip (not standard 2 MB PS5 NOR)"),
}

JEDEC_MANUFACTURERS: dict[int, str] = {
    0xEF: "Winbond",
    0xC2: "Macronix",
    0xC8: "GigaDevice",
    0x1C: "EON",
    0x20: "Micron / ST",
    0xBF: "SST / Microchip",
    0x01: "Spansion / Infineon",
}


def identify_jedec(jedec: bytes) -> SpiChipInfo:
    jedec = bytes(jedec[:3])
    if jedec == b"\xFF\xFF\xFF":
        return SpiChipInfo(
            jedec_bytes=jedec,
            manufacturer="None",
            model="No Chip Detected",
            size_bytes=None,
            voltage="-",
            is_ps5_2mb=False,
            note="Read FF FF FF: check SOIC-8 clip seating, pin 1 dot orientation, CS (pin 1), and MISO (pin 2).",
        )
    if jedec == b"\x00\x00\x00":
        return SpiChipInfo(
            jedec_bytes=jedec,
            manufacturer="None",
            model="Bus Stuck Low",
            size_bytes=None,
            voltage="-",
            is_ps5_2mb=False,
            note="Read 00 00 00: check 3.3V power & GND, or verify MOSI/MISO aren't swapped.",
        )

    known = KNOWN_JEDEC_CHIPS.get(jedec)
    if known:
        manuf, model, size, volt, note = known
        return SpiChipInfo(
            jedec_bytes=jedec,
            manufacturer=manuf,
            model=model,
            size_bytes=size,
            voltage=volt,
            is_ps5_2mb=(size == PS5_NOR_SIZE),
            note=note,
        )

    manuf = JEDEC_MANUFACTURERS.get(jedec[0], f"Unknown (0x{jedec[0]:02X})")
    # Standard JEDEC capacity byte (e.g. 0x15 -> 2^21 = 2 MB)
    cap_byte = jedec[2]
    size = (1 << cap_byte) if 0x10 <= cap_byte <= 0x1B else None
    return SpiChipInfo(
        jedec_bytes=jedec,
        manufacturer=manuf,
        model=f"Unlisted ({jedec.hex().upper()})",
        size_bytes=size,
        voltage="Check marking",
        is_ps5_2mb=(size == PS5_NOR_SIZE),
        note="Verify chip marking (W25Q..JV = 3.3V; W25Q..JW / 25U / GD25LQ = 1.8V).",
    )


class CH341Error(Exception):
    """Raised on CH341A driver, USB, or SPI flash errors."""


class CH341Cancelled(Exception):
    """Raised when the user cancels an in-progress Read/Write/Verify."""


def _find_dll_candidates() -> list[str]:
    bundle_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    exe_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    is_64 = sys.maxsize > 2**32
    names = ["CH341DLLA64.DLL", "CH341DLL.DLL"] if is_64 else ["CH341DLL.DLL"]

    candidates: list[str] = []
    for name in names:
        candidates.append(os.path.join(bundle_dir, name))
        candidates.append(os.path.join(exe_dir, name))
        candidates.append(name)  # System32 / PATH lookup
    return candidates


def check_ch341_environment() -> tuple[bool, str]:
    """Return (ready, status_message) describing CH341A driver & DLL availability."""
    if sys.platform != "win32":
        return (False, "CH341A DLL programmer is only supported on Windows.")

    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    has_sys_drv = any(
        os.path.exists(os.path.join(sysroot, "System32", "drivers", fn))
        for fn in ("CH341W64.SYS", "CH341WDM.SYS")
    )

    dll_found = None
    dll_ver = None
    for path in _find_dll_candidates():
        try:
            lib = ctypes.WinDLL(path)
            if hasattr(lib, "CH341StreamSPI4"):
                dll_found = os.path.basename(path)
                if hasattr(lib, "CH341GetVersion"):
                    dll_ver = lib.CH341GetVersion()
                break
        except OSError:
            continue

    if not dll_found:
        return (False, "Missing 64-bit CH341DLLA64.DLL (place next to EXE or install WCH CH341PAR).")

    ver_str = f" v{dll_ver / 10:.1f}" if dll_ver else ""
    drv_str = "CH341W64.SYS installed" if has_sys_drv else "CH341PAR kernel driver not detected"
    return (has_sys_drv, f"{dll_found}{ver_str} ready  |  {drv_str}")


class CH341SpiFlasher:
    """High-level SPI NOR Read / Write / Verify / Erase interface for CH341A."""

    def __init__(self, device_index: int = 0) -> None:
        self._index = device_index
        self._dll = self._load_dll()
        self._open = False

    def _load_dll(self) -> ctypes.WinDLL:
        last_err: Exception | None = None
        for path in _find_dll_candidates():
            try:
                dll = ctypes.WinDLL(path)
                dll.CH341OpenDevice.argtypes = [wintypes.ULONG]
                dll.CH341OpenDevice.restype = ctypes.c_void_p
                dll.CH341CloseDevice.argtypes = [wintypes.ULONG]
                dll.CH341CloseDevice.restype = None
                dll.CH341SetStream.argtypes = [wintypes.ULONG, wintypes.ULONG]
                dll.CH341SetStream.restype = wintypes.BOOL
                dll.CH341StreamSPI4.argtypes = [
                    wintypes.ULONG,
                    wintypes.ULONG,
                    wintypes.ULONG,
                    ctypes.c_void_p,
                ]
                dll.CH341StreamSPI4.restype = wintypes.BOOL
                return dll
            except OSError as exc:
                last_err = exc
                continue
        raise CH341Error(
            f"Could not load 64-bit CH341DLLA64.DLL.\n"
            f"Ensure CH341DLLA64.DLL is present and the WCH CH341PAR driver is installed.\nDetail: {last_err}"
        )

    def open(self) -> None:
        handle = self._dll.CH341OpenDevice(self._index)
        # INVALID_HANDLE_VALUE on 64-bit Windows is 0xFFFFFFFFFFFFFFFF (-1) or None/0
        if handle in (None, 0, -1, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF):
            raise CH341Error(
                "CH341A programmer not detected.\n\n"
                "Check:\n"
                "• CH341A is plugged in via USB\n"
                "• Mode jumper is on pins 1-2 (EPP/MEM/SPI mode, NOT UART serial mode)\n"
                "• WCH CH341PAR driver (CH341W64.SYS) is active in Device Manager"
            )
        # Mode 0x81 = MSB-first SPI, standard clock
        if not self._dll.CH341SetStream(self._index, 0x81):
            self._dll.CH341CloseDevice(self._index)
            raise CH341Error("Connected to CH341A, but failed to configure SPI stream mode (CH341SetStream).")
        self._open = True

    def close(self) -> None:
        if self._open:
            try:
                self._dll.CH341CloseDevice(self._index)
            finally:
                self._open = False

    def __enter__(self) -> CH341SpiFlasher:
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _spi_transfer(self, out_bytes: bytes, chip_select: int = 0x80) -> bytes:
        if not self._open:
            raise CH341Error("CH341A device is not open.")
        buf = ctypes.create_string_buffer(out_bytes, len(out_bytes))
        ok = self._dll.CH341StreamSPI4(self._index, chip_select, len(out_bytes), buf)
        if not ok:
            raise CH341Error("SPI transfer failed (CH341StreamSPI4). Check USB cable and clip connection.")
        return buf.raw[: len(out_bytes)]

    def read_jedec_id(self) -> SpiChipInfo:
        resp = self._spi_transfer(bytes([CMD_JEDEC_ID, 0, 0, 0]))
        return identify_jedec(resp[1:4])

    def read_status(self) -> int:
        return self._spi_transfer(bytes([CMD_READ_STATUS_1, 0]))[1]

    def write_enable(self) -> None:
        self._spi_transfer(bytes([CMD_WRITE_ENABLE]))

    def clear_block_protect_if_needed(self) -> bool:
        """Clear BP0-BP2 status register bits if set. Returns True if unlock was performed."""
        sr = self.read_status()
        if (sr & STATUS_BP_MASK) == 0:
            return False
        self.write_enable()
        self._spi_transfer(bytes([CMD_WRITE_STATUS_1, 0x00]))
        self.wait_ready(timeout_s=5.0)
        new_sr = self.read_status()
        if (new_sr & STATUS_BP_MASK) != 0:
            raise CH341Error(
                f"Chip has hardware write protection active (SR1=0x{new_sr:02X}). "
                "Ensure /WP (pin 3) is pulled HIGH (3.3V)."
            )
        return True

    def wait_ready(self, timeout_s: float = 15.0) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if (self.read_status() & STATUS_BUSY_BIT) == 0:
                return
            time.sleep(0.005)
        raise CH341Error("Timed out waiting for SPI flash chip busy bit (WIP) to clear.")

    def read_nor(
        self,
        size: int = PS5_NOR_SIZE,
        progress_cb: Callable[[int, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> bytes:
        out = bytearray()
        addr = 0
        while addr < size:
            if cancel_check and cancel_check():
                raise CH341Cancelled("Operation cancelled by user.")
            chunk_len = min(READ_CHUNK, size - addr)
            cmd = bytes([CMD_READ_DATA, (addr >> 16) & 0xFF, (addr >> 8) & 0xFF, addr & 0xFF]) + bytes(chunk_len)
            resp = self._spi_transfer(cmd)
            out.extend(resp[4:])
            addr += chunk_len
            if progress_cb:
                progress_cb(addr, size)
        return bytes(out)

    def erase_chip(self, status_cb: Callable[[str], None] | None = None) -> None:
        self.clear_block_protect_if_needed()
        if status_cb:
            status_cb("Erasing 2 MB NOR chip (this takes ~5-20 seconds)...")
        self.write_enable()
        self._spi_transfer(bytes([CMD_CHIP_ERASE]))
        self.wait_ready(timeout_s=120.0)

    def program_nor(
        self,
        data: bytes,
        progress_cb: Callable[[int, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
        skip_blank_pages: bool = True,
    ) -> int:
        """Write buffer via 256-byte Page Program (chip must be erased first).
        Returns count of programmed non-blank pages.
        """
        size = len(data)
        addr = 0
        programmed = 0
        blank_page = b"\xFF" * PAGE_SIZE

        while addr < size:
            if cancel_check and cancel_check():
                raise CH341Cancelled("Write cancelled by user (chip is partially written!).")
            page = data[addr : addr + PAGE_SIZE]
            if not (skip_blank_pages and len(page) == PAGE_SIZE and page == blank_page):
                self.write_enable()
                cmd = bytes([CMD_PAGE_PROGRAM, (addr >> 16) & 0xFF, (addr >> 8) & 0xFF, addr & 0xFF]) + page
                self._spi_transfer(cmd)
                self.wait_ready(timeout_s=5.0)
                programmed += 1
            addr += len(page)
            if progress_cb and (addr % (PAGE_SIZE * 16) == 0 or addr == size):
                progress_cb(addr, size)
        return programmed
