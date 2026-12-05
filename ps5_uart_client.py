"""Live PS5 Southbridge/EMC UART serial reader & command interface."""

from __future__ import annotations

import queue
import threading
import time
from typing import Callable

import serial
import serial.tools.list_ports

from ps5_nor_core import ErrorLogEntry, parse_uart_errlog_line

DEFAULT_BAUDRATE = 115200
COMMON_BAUDRATES = [115200, 57600, 38400, 19200, 9600, 230400, 460800]


def checksum_emc_command(cmd: str) -> str:
    """Append Sony PS5 EMC UART checksum (:XX = sum of ASCII bytes & 0xFF)."""
    clean = cmd.strip()
    total = sum(ord(ch) for ch in clean) & 0xFF
    return f"{clean}:{total:02X}"


def list_serial_ports() -> list[tuple[str, str]]:
    """Return list of (port_device, human_label) for available COM ports."""
    ports = []
    for p in sorted(serial.tools.list_ports.comports(), key=lambda x: x.device):
        desc = p.description or "Serial Device"
        ports.append((p.device, f"{p.device} — {desc}"))
    return ports


class PS5UartClient:
    """Thread-safe serial client for PS5 Southbridge/EMC UART (3.3V TTL, 115200 8N1)."""

    def __init__(self) -> None:
        self._ser: serial.Serial | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._rx_queue: queue.Queue[str] = queue.Queue()
        self._on_line: Callable[[str], None] | None = None
        self._on_error: Callable[[str], None] | None = None
        self._lock = threading.Lock()

    @property
    def is_connected(self) -> bool:
        return self._ser is not None and self._ser.is_open

    def connect(
        self,
        port: str,
        baudrate: int = DEFAULT_BAUDRATE,
        on_line: Callable[[str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.disconnect()
        self._on_line = on_line
        self._on_error = on_error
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
        self._drain_queue()
        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

    def disconnect(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

    def _drain_queue(self) -> None:
        while True:
            try:
                self._rx_queue.get_nowait()
            except queue.Empty:
                break

    def _reader_loop(self) -> None:
        buf = bytearray()
        try:
            while not self._stop_event.is_set() and self._ser is not None and self._ser.is_open:
                chunk = self._ser.read(256)
                if chunk:
                    buf.extend(chunk)
                    while b"\n" in buf:
                        raw_line, _, rest = buf.partition(b"\n")
                        buf = bytearray(rest)
                        text = raw_line.replace(b"\x00", b"").decode("utf-8", errors="replace").rstrip("\r")
                        if text:
                            self._rx_queue.put(text)
                            if self._on_line is not None:
                                self._on_line(text)
                else:
                    time.sleep(0.01)
        except Exception as exc:
            if not self._stop_event.is_set() and self._on_error is not None:
                self._on_error(str(exc))

    def send_raw(self, command: str, add_checksum: bool = True) -> str:
        """Send a command line over UART and return the exact transmitted string."""
        if not self.is_connected or self._ser is None:
            raise RuntimeError("UART port is not connected.")
        payload = checksum_emc_command(command) if add_checksum else command.strip()
        with self._lock:
            self._ser.write((payload + "\r\n").encode("ascii", errors="ignore"))
            self._ser.flush()
        return payload

    def send_and_wait(
        self,
        command: str,
        add_checksum: bool = True,
        timeout: float = 1.2,
    ) -> list[str]:
        """Send a command and collect reply lines until an OK/NG response or timeout."""
        self._drain_queue()
        sent = self.send_raw(command, add_checksum=add_checksum)
        replies: list[str] = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(0.02, deadline - time.monotonic())
            try:
                line = self._rx_queue.get(timeout=min(0.15, remaining))
            except queue.Empty:
                continue
            # Skip simple command echo
            if line.strip() == sent:
                continue
            replies.append(line)
            upper = line.strip().upper()
            if upper.startswith("OK ") or upper.startswith("OK:") or upper.startswith("NG ") or upper.startswith("NG:"):
                break
        return replies

    def read_error_logs(
        self,
        max_slots: int = 64,
        epoch_year: int = 2012,
        use_local_tz: bool = True,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> tuple[list[ErrorLogEntry], list[str]]:
        """Query errlog 0 .. errlog (max_slots-1) over live UART.
        Stops early on empty slot (FFFFFFFF) or NG response.
        Returns (decoded_entries, raw_lines).
        """
        entries: list[ErrorLogEntry] = []
        raw_lines: list[str] = []

        for idx in range(max_slots):
            if on_progress is not None:
                on_progress(idx + 1, max_slots)
            cmd = f"errlog {idx:X}"
            replies = self.send_and_wait(cmd, add_checksum=True, timeout=1.0)
            if not replies:
                if idx == 0:
                    raise TimeoutError(
                        "No response from PS5 UART on 'errlog 0'. "
                        "Verify console AC power is plugged in (standby), 3.3V TTL logic, "
                        "and TX/RX are crossed."
                    )
                break

            ok_line = None
            ng_line = None
            for r in replies:
                raw_lines.append(r)
                u = r.strip().upper()
                if u.startswith("OK "):
                    ok_line = r
                    break
                if u.startswith("NG "):
                    ng_line = r
            if ng_line and not ok_line:
                break
            if not ok_line:
                continue

            entry = parse_uart_errlog_line(
                ok_line,
                slot=idx,
                epoch_year=epoch_year,
                use_local_tz=use_local_tz,
            )
            if entry is None:
                continue
            if entry.is_empty:
                break
            entries.append(entry)

        return (entries, raw_lines)

    def clear_error_logs(self) -> list[str]:
        return self.send_and_wait("errlog clear", add_checksum=True, timeout=2.0)

    def read_version(self) -> list[str]:
        return self.send_and_wait("version", add_checksum=True, timeout=1.2)
