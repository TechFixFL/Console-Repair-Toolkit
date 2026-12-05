"""Thread-safe USB Serial client for Raspberry Pi Pico / Pico 2 running PicoDurangoPOST + UF2 flasher."""

from __future__ import annotations

import shutil
import string
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

try:
    import serial
    import serial.tools.list_ports

    PYSERIAL_AVAILABLE = True
except ImportError:
    serial = None  # type: ignore[assignment]
    PYSERIAL_AVAILABLE = False

from xbox_error_db import XboxCodeInfo, lookup_xbox_code, parse_pico_post_line

PICO_DEFAULT_BAUD = 115200
PICO_VID = 0x2E8A  # Official Raspberry Pi USB Vendor ID (Pico & Pico 2)
UF2_MAGIC_START0 = 0x0A324655
UF2_MAGIC_START1 = 0x9E5D5157


@dataclass
class XboxPostEvent:
    index: int
    timestamp_wall: str
    elapsed_ms: int
    code_hex: str
    info: XboxCodeInfo
    raw_line: str
    is_divider: bool = False
    divider_label: str = ""


@dataclass
class PicoBootselDrive:
    drive_root: Path
    model: str
    board_id: str
    is_pico2: bool

    def label(self) -> str:
        chip = "Pico 2 (RP2350)" if self.is_pico2 else "Pico (RP2040)"
        return f"{self.drive_root} — {self.model} [{chip}]"


def list_xbox_serial_ports() -> list[tuple[str, str, bool]]:
    """Return list of (device, display_label, is_pico) with Raspberry Pi Pico / Pico 2 ports first."""
    if not PYSERIAL_AVAILABLE:
        return []
    out: list[tuple[str, str, bool]] = []
    for p in serial.tools.list_ports.comports():
        desc = p.description or "Serial Port"
        is_pico = (getattr(p, "vid", None) == PICO_VID) or any(
            k in desc.lower() for k in ("pico", "rp2", "rp2350", "raspberry", "pico2")
        )
        badge = " [Pico / Pico 2]" if is_pico else ""
        label = f"{p.device} — {desc}{badge}"
        out.append((p.device, label, is_pico))
    out.sort(key=lambda item: (not item[2], item[0]))
    return out


def find_pico_bootsel_drives() -> list[PicoBootselDrive]:
    """Scan Windows drive letters for a Pico / Pico 2 mounted in BOOTSEL (UF2) mode."""
    found: list[PicoBootselDrive] = []
    for letter in string.ascii_uppercase:
        if letter in ("A", "B", "C"):
            continue
        root = Path(f"{letter}:\\")
        info_file = root / "INFO_UF2.TXT"
        try:
            if not info_file.exists():
                continue
            text = info_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        model = "Raspberry Pi Pico"
        board_id = ""
        for line in text.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                kl = k.strip().lower()
                if kl == "model":
                    model = v.strip()
                elif kl == "board-id":
                    board_id = v.strip()
        combined = f"{model} {board_id} {text}".upper()
        is_pico2 = ("RP2350" in combined) or ("PICO 2" in combined) or ("PICO2" in combined)
        found.append(PicoBootselDrive(drive_root=root, model=model, board_id=board_id, is_pico2=is_pico2))
    return found


def validate_uf2_file(uf2_path: Path) -> tuple[bool, str]:
    """Validate that a file is a genuine UF2 firmware image (checks magic header & 512B alignment)."""
    if not uf2_path.exists():
        return False, f"File not found: {uf2_path}"
    size = uf2_path.stat().st_size
    if size < 512 or size % 512 != 0:
        return False, f"Invalid UF2 size ({size:,} bytes; must be a non-empty multiple of 512 bytes)."
    head = uf2_path.read_bytes()[:8]
    m0 = int.from_bytes(head[0:4], "little")
    m1 = int.from_bytes(head[4:8], "little")
    if m0 != UF2_MAGIC_START0 or m1 != UF2_MAGIC_START1:
        return False, "Invalid UF2 magic header (not a valid Raspberry Pi .uf2 firmware file)."
    return True, f"Valid UF2 firmware ({size:,} bytes, {size // 512:,} blocks)"


def flash_uf2_to_drive(uf2_path: Path, drive_root: Path) -> None:
    """Copy a validated .uf2 firmware image to a Pico / Pico 2 BOOTSEL drive."""
    ok, msg = validate_uf2_file(uf2_path)
    if not ok:
        raise ValueError(msg)
    if not (drive_root / "INFO_UF2.TXT").exists():
        raise FileNotFoundError(
            f"No Pico BOOTSEL drive found at {drive_root}. Hold BOOTSEL while plugging in the Pico 2."
        )
    dest = drive_root / uf2_path.name
    shutil.copyfile(uf2_path, dest)


class XboxPicoClient:
    """Background-streaming serial monitor for PicoDurangoPOST on Pico / Pico 2."""

    def __init__(self) -> None:
        self._ser = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._on_raw: Callable[[str], None] | None = None
        self._on_code: Callable[[str, str], None] | None = None
        self._on_disconnect: Callable[[str], None] | None = None

    @property
    def is_connected(self) -> bool:
        return self._ser is not None and bool(getattr(self._ser, "is_open", False))

    def connect(
        self,
        port: str,
        baudrate: int = PICO_DEFAULT_BAUD,
        on_raw: Callable[[str], None] | None = None,
        on_code: Callable[[str, str], None] | None = None,
        on_disconnect: Callable[[str], None] | None = None,
    ) -> None:
        if not PYSERIAL_AVAILABLE:
            raise RuntimeError("pyserial is not installed.")
        self.disconnect()
        self._on_raw = on_raw
        self._on_code = on_code
        self._on_disconnect = on_disconnect
        self._ser = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.15,
            write_timeout=1.0,
        )
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

    def disconnect(self) -> None:
        self._stop_event.set()
        with self._lock:
            if self._ser is not None:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None

    def send_text(self, text: str, append_newline: bool = True) -> None:
        with self._lock:
            if not self.is_connected:
                raise RuntimeError("Pico 2 serial port is not connected.")
            payload = (text + ("\r\n" if append_newline else "")).encode("utf-8", errors="ignore")
            self._ser.write(payload)
            self._ser.flush()

    def send_ctrl_c(self) -> None:
        with self._lock:
            if not self.is_connected:
                raise RuntimeError("Pico 2 serial port is not connected.")
            self._ser.write(b"\x03")
            self._ser.flush()

    def _reader_loop(self) -> None:
        buf = bytearray()
        reason = ""
        while not self._stop_event.is_set():
            ser = self._ser
            if ser is None or not ser.is_open:
                break
            try:
                chunk = ser.read(256)
            except Exception as exc:
                reason = str(exc)
                break
            if not chunk:
                continue
            buf.extend(chunk)
            while b"\n" in buf or b"\r" in buf:
                # Split on whichever line ending arrives first
                idx_n = buf.find(b"\n")
                idx_r = buf.find(b"\r")
                indices = [i for i in (idx_n, idx_r) if i != -1]
                cut = min(indices)
                raw_bytes = bytes(buf[:cut])
                del buf[: cut + 1]
                line = raw_bytes.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                if self._on_raw:
                    self._on_raw(line)
                codes = parse_pico_post_line(line)
                if codes and self._on_code:
                    for c in codes:
                        self._on_code(c, line)

        if reason and not self._stop_event.is_set():
            self.disconnect()
            if self._on_disconnect:
                self._on_disconnect(reason)


def format_xbox_post_report(
    events: list[XboxPostEvent],
    console_model: str = "Xbox Series X|S",
    customer_prefix: str = "",
) -> str:
    """Format captured Xbox POST / SMC events into a clean bench text report."""
    lines = [
        "=" * 82,
        "CONSOLE REPAIR TOOLKIT — XBOX POST / SMC DIAGNOSTIC LOG",
        "=" * 82,
        f"Console Family : {console_model}",
    ]
    if customer_prefix:
        lines.append(f"Customer / Job : {customer_prefix}")
    code_events = [e for e in events if not e.is_divider]
    lines.append(f"Captured Codes : {len(code_events)}")
    if code_events:
        last = code_events[-1]
        lines.append(f"Last / Hang    : 0x{last.code_hex} — {last.info.name} ({last.info.description})")
    lines.append("-" * 82)
    lines.append(f"{'#':>4}  {'Time':>9}  {'Code':<6}  {'Subsys':<9}  {'Severity':<9}  Description")
    lines.append("-" * 82)
    for ev in events:
        if ev.is_divider:
            lines.append(f"--- {ev.divider_label} ---")
            continue
        lines.append(
            f"{ev.index:>4}  +{ev.elapsed_ms:>7}ms  0x{ev.code_hex:<4}  {ev.info.subsystem:<9}  "
            f"{ev.info.severity.upper():<9}  {ev.info.name} — {ev.info.description}"
        )
        if ev.info.checks:
            lines.append(f"      Check: {ev.info.checks}")
    return "\n".join(lines) + "\n"
