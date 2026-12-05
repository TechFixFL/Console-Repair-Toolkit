"""Core PS5 2 MB Winbond NOR parsing, diffing, HDMI/Realtek patching, and EMC/UART error decoding."""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import struct
from dataclasses import dataclass
from pathlib import Path

from ps5_error_db import lookup_error_code, lookup_seq_no

EXPECTED_SIZE = 2_097_152  # Exact 2 MB (0x200000) PS5 Winbond W25Q16JV NOR

# Identity & HDMI chip selector block (covered by 16-bit LE sum checksum at 0x1C41FE)
IDENTITY_BLOCK_START = 0x001C4000
IDENTITY_BLOCK_END = 0x001C4200
OFFSET_CHIP_SELECT = 0x001C4062
OFFSET_CHECKSUM = 0x001C41FE
OFFSET_ZERO_BLOCK_1 = 0x001C40C6
ZERO_BLOCK_1_LEN = 20  # 0x1C40C6 .. 0x1C40D9 inclusive
OFFSET_ZERO_BYTE = 0x001C4923
OFFSET_WRITE_COUNTER = 0x001C49BE  # 2 bytes big-endian

CHIP_REALTEK = 0x01
CHIP_NUVOTON_PANASONIC = 0xFF

HDMI_TARGET_REALTEK = "realtek"
HDMI_TARGET_NUVOTON = "nuvoton"
HDMI_TARGET_PANASONIC = "panasonic"

HDMI_TARGET_LABELS: dict[str, str] = {
    HDMI_TARGET_REALTEK: "Realtek RTD2175P (Full Patch)",
    HDMI_TARGET_PANASONIC: "Panasonic MN864739 (Full Patch)",
    HDMI_TARGET_NUVOTON: "Nuvoton MN864739 (Minimal Patch)",
}

# Critical console type, serial & SKU region
CONFIG_START = 0x001C7000
CONFIG_END = 0x001C7400
OFFSET_CONSOLE_TYPE = 0x001C7010
CONSOLE_TYPE_LEN = 4
OFFSET_MOBO_SERIAL = 0x001C7200
MOBO_SERIAL_LEN = 16
OFFSET_CONSOLE_SERIAL = 0x001C7210
CONSOLE_SERIAL_LEN = 17
OFFSET_SKU = 0x001C7230
SKU_LEN = 13
OFFSET_LAN_MAC = 0x001C4020
OFFSET_WIFI_MAC = 0x001C73C0
MAC_LEN = 6
OFFSET_FW_CURRENT = 0x001C8C30
FW_LEN = 8

EDITION_BYTES: dict[str, bytes] = {
    "slim": bytes.fromhex("22010101"),
    "disc": bytes.fromhex("22020101"),
    "digital": bytes.fromhex("22030101"),
}

# Dual EMC / UART Error Log circular buffers inside NVS (64 slots x 32 bytes = 0x800 each)
ERRLOG_PRIMARY_START = 0x001C5100
ERRLOG_MIRROR_START = 0x001CE100
ERRLOG_START = ERRLOG_PRIMARY_START
ERRLOG_SLOTS = 64
ERRLOG_ENTRY_SIZE = 32
ERRLOG_END = ERRLOG_MIRROR_START + ERRLOG_SLOTS * ERRLOG_ENTRY_SIZE

RTC_EPOCH_OPTIONS: dict[str, int] = {
    "2012-01-01 (PS5 Std)": 2012,
    "2013-01-01 (Alt +1y)": 2013,
    "2008-01-01 (Alt -4y)": 2008,
}

# Any RTC value decoding before 2020-01-01 (PS5 launched Nov 2020) indicates an unsynced/reset CMOS clock.
PS5_MIN_SYNCED_YEAR = 2020

# Standard PS5 2 MB NOR partition & notable NVS sub-region map
NOR_REGIONS: list[tuple[int, int, str]] = [
    (0x000000, 0x001000, "Header / MBR0"),
    (0x001000, 0x002000, "Active Slot Flag"),
    (0x002000, 0x003000, "MBR1"),
    (0x003000, 0x004000, "MBR2"),
    (0x004000, 0x082000, "EMC IPL (Slot A)"),
    (0x082000, 0x100000, "EMC IPL (Slot B)"),
    (0x100000, 0x110000, "USB-C PDC FW (Slot A)"),
    (0x110000, 0x120000, "USB-C PDC FW (Slot B)"),
    (0x120000, 0x1C4000, "Unallocated / System Area"),
    (0x1C4000, 0x1C4200, "NVS (Identity Block / HDMI IC Selector / Checksum)"),
    (0x1C4200, 0x1C5100, "NVS (Early NVS / Counters)"),
    (0x1C5100, 0x1C5900, "NVS (EMC / UART Error Log — Primary Bank)"),
    (0x1C5900, 0x1C7000, "NVS (Runtime Data)"),
    (0x1C7000, 0x1C7400, "NVS (Critical Edition / Serial / SKU / Wi-Fi Block)"),
    (0x1C7400, 0x1CE100, "NVS (EAP Keys / FW Versions / Runtime Data)"),
    (0x1CE100, 0x1CE900, "NVS (EMC / UART Error Log — Mirror Bank)"),
    (0x1CE900, 0x1D0000, "NVS (Tail / Counters)"),
    (0x1D0000, 0x200000, "Reserved"),
]

PS_REGIONS: dict[str, str] = {
    "00": "Japan",
    "01": "North America (US / Canada)",
    "02": "Australia / New Zealand",
    "03": "UK / Ireland",
    "04": "Europe / Middle East / Africa",
    "05": "South Korea",
    "06": "Southeast Asia / Hong Kong",
    "07": "Taiwan",
    "08": "Russia / Ukraine / India / Central Asia",
    "09": "Mainland China",
    "11": "Mexico / Central & South America",
    "14": "Mexico / Central & South America",
    "15": "North America (US / Canada)",
    "16": "Europe / Middle East / Africa",
    "18": "Singapore / Korea / Asia",
}

PS_MODELS: dict[int, str] = {
    0x01: "Slim Edition",
    0x02: "Disc Edition",
    0x03: "Digital Edition",
}

# Full Sony EMC system power state & transition table (low 16 bits of PowState)
SYS_POWER_STATES: dict[int, str] = {
    0x0000: "AC_IN_L (Before Standby)",
    0x0001: "Standby",
    0x0002: "PG2 On",
    0x0003: "EFC On",
    0x0004: "EAP On",
    0x0005: "Main SoC On",
    0x0006: "Error Detected",
    0x0007: "Fatal Shutdown",
    0x0008: "Never Boot",
    0x0009: "Forced Off",
    0x000A: "BT FW Download",
    0x0010: "AC In -> Standby",
    0x0011: "Standby -> PG2 On",
    0x0021: "Standby -> EMC/SC Reset",
    0x00E1: "Standby -> AC Lost",
    0x00F1: "Standby -> Fatal",
    0x0012: "PG2 On -> Standby",
    0x0022: "PG2 On -> EAP On",
    0x0032: "PG2 On -> EFC On",
    0x0042: "PG2 On -> BT FW Download",
    0x00D2: "PG2 On -> Forced Off",
    0x00E2: "PG2 On -> AC Lost",
    0x00F2: "PG2 On -> Fatal",
    0x0013: "EFC On -> PG2 On",
    0x0023: "EFC On -> SoC On",
    0x00D3: "EFC On -> Forced Off",
    0x00E3: "EFC On -> AC Lost",
    0x00F3: "EFC On -> Fatal",
    0x0014: "EAP On -> PG2 On",
    0x00D4: "EAP On -> Forced Off",
    0x00E4: "EAP On -> AC Lost",
    0x00F4: "EAP On -> Fatal",
    0x0015: "SoC On -> EFC On",
    0x00D5: "SoC On -> Forced Off",
    0x00E5: "SoC On -> AC Lost",
    0x00F5: "SoC On -> Fatal",
    0x00E6: "Error Detect -> AC Lost",
    0x00F6: "Error Detect -> Fatal",
    0x0017: "Fatal -> Standby",
    0x00E7: "Fatal -> AC Lost",
    0x001A: "BT FW Download -> PG2 On",
    0x00DA: "BT FW Download -> Forced Off",
    0x00EA: "BT FW Download -> AC Lost",
}

UPCAUSE_BITS: list[tuple[int, str]] = [
    (0, "PSU"),
    (8, "Power Button"),
    (9, "Disc Inserted"),
    (10, "Eject Button"),
    (16, "Main SoC"),
    (17, "EAP"),
    (18, "HDMI-CEC"),
    (19, "Bluetooth"),
    (26, "UART"),
]

DEVPM_BITS: list[tuple[int, str]] = [
    (0, "WLAN"),
    (1, "USB"),
    (2, "HDMI-CEC"),
    (3, "BD Drive"),
    (4, "HDMI 5V"),
]


def describe_offset_region(offset: int) -> str:
    for start, end, name in NOR_REGIONS:
        if start <= offset < end:
            return name
    return "Unknown Region"


def detect_hdmi_chip(data: bytes) -> tuple[int, str]:
    raw = data[OFFSET_CHIP_SELECT]
    if raw == CHIP_REALTEK:
        return (raw, "Realtek RTD2175P (0x01)")
    if raw == CHIP_NUVOTON_PANASONIC:
        return (raw, "Nuvoton / Panasonic MN864739 (0xFF)")
    return (raw, f"Unknown (0x{raw:02X})")


def compute_identity_checksum(buf: bytes | bytearray) -> bytes:
    """Compute 2-byte LE checksum for 0x1C41FE so u16 LE sum of 0x1C4000..0x1C41FF == 0."""
    total = 0
    for i in range(IDENTITY_BLOCK_START, OFFSET_CHECKSUM, 2):
        total += buf[i] | (buf[i + 1] << 8)
    val = (-total) & 0xFFFF
    return bytes([val & 0xFF, val >> 8])


def verify_identity_checksum(data: bytes | bytearray) -> tuple[bool, int, bytes, bytes]:
    """Return (is_valid, current_sum_mod_65536, stored_bytes, expected_bytes)."""
    total = 0
    for i in range(IDENTITY_BLOCK_START, IDENTITY_BLOCK_END, 2):
        total = (total + (data[i] | (data[i + 1] << 8))) & 0xFFFF
    stored = bytes(data[OFFSET_CHECKSUM : OFFSET_CHECKSUM + 2])
    expected = compute_identity_checksum(data)
    return (total == 0, total, stored, expected)


def _decode_os_state(val: int) -> str:
    if val == 0x00:
        return "SYS_READY"
    if val == 0x01:
        return "MAIN_ON_STANDBY"
    if 0x02 <= val <= 0x0F:
        return "RESERVED"
    if 0x10 <= val <= 0x1F:
        return "PSP"
    if 0x20 <= val <= 0x3F:
        return "BIOS"
    if val == 0x40:
        return "EAP_READY"
    if 0x41 <= val <= 0x4F:
        return "EAP"
    if 0x50 <= val <= 0xBF:
        return "KERNEL"
    if 0xC0 <= val <= 0xFE:
        return "INIT"
    if val == 0xFF:
        return "HOST_OS_OFF"
    return f"0x{val:02X}"


def decode_pow_state(pow_state: int) -> tuple[str, str, str]:
    """Return (os_state, eap_sub_state, sys_power_state) from 32-bit PowState."""
    if pow_state == 0xFFFFFFFF:
        return ("-", "-", "-")
    os_byte = (pow_state >> 24) & 0xFF
    sub_byte = (pow_state >> 16) & 0xFF
    sys_word = pow_state & 0xFFFF
    sys_name = SYS_POWER_STATES.get(sys_word)
    if sys_name is None:
        base = SYS_POWER_STATES.get(sys_word & 0x0F, f"State 0x{sys_word:04X}")
        sys_name = f"{base} (0x{sys_word:04X})"
    return (_decode_os_state(os_byte), _decode_os_state(sub_byte), sys_name)


def decode_upcause(upcause: int) -> str:
    if upcause == 0xFFFFFFFF:
        return "-"
    if upcause == 0:
        return "Boot-Up / Power-On (PSU)"
    flags = [name for bit, name in UPCAUSE_BITS if upcause & (1 << bit)]
    return ", ".join(flags) if flags else f"0x{upcause:08X}"


def decode_devpm(devpm: int) -> str:
    if devpm == 0xFFFF:
        return "-"
    if devpm == 0:
        return "None"
    flags = [name for bit, name in DEVPM_BITS if devpm & (1 << bit)]
    return ", ".join(flags) if flags else f"0x{devpm:04X}"


def decode_temp_c(raw_u16: int) -> float | None:
    if raw_u16 in (0xFFFF, 0x0000):
        return None
    return round(raw_u16 / 256.0, 2)


def format_elapsed_rtc(seconds: int, include_seconds: bool = False) -> str:
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if include_seconds:
        return f"+{days}d {hours:02d}h {mins:02d}m {secs:02d}s"
    return f"+{days}d {hours:02d}h {mins:02d}m"


def decode_rtc(
    rtc_u32: int,
    epoch_year: int = 2012,
    use_local_tz: bool = True,
) -> tuple[datetime.datetime | None, str, str, bool]:
    """Decode PS5 EMC RTC seconds since epoch_year-01-01 00:00:00 UTC.

    Returns (datetime_or_none, display_str, epoch_date_str, is_synced).
    If the decoded date falls before 2020 (PS5 launch year), the CMOS/RTC clock was
    unsynced or reset, so display_str shows elapsed uptime ('Unsynced (+Xd XXh XXm)')
    instead of a misleading 2012/2013 calendar date.
    """
    if rtc_u32 in (0xFFFFFFFF, 0x00000000):
        return (None, "N/A", "N/A", False)
    try:
        base_utc = datetime.datetime(epoch_year, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc)
        dt_utc = base_utc + datetime.timedelta(seconds=rtc_u32)
        if use_local_tz:
            dt_shown = dt_utc.astimezone()
            epoch_str = dt_shown.strftime("%Y-%m-%d %H:%M:%S")
        else:
            dt_shown = dt_utc
            epoch_str = dt_utc.strftime("%Y-%m-%d %H:%M:%S UTC")

        is_synced = dt_utc.year >= PS5_MIN_SYNCED_YEAR
        if is_synced:
            return (dt_shown, epoch_str, epoch_str, True)
        return (dt_shown, f"Unsynced ({format_elapsed_rtc(rtc_u32)})", epoch_str, False)
    except (OverflowError, OSError, ValueError):
        raw_s = f"0x{rtc_u32:08X}"
        return (None, raw_s, raw_s, False)


def _clean_ascii(raw: bytes) -> str:
    text = raw.split(b"\x00", 1)[0].split(b"\xff", 1)[0].decode("ascii", errors="ignore").strip()
    return text if text else "-"


def _fmt_mac(raw: bytes) -> str:
    if raw == b"\xff" * len(raw) or raw == b"\x00" * len(raw):
        return "-"
    return ":".join(f"{b:02X}" for b in raw)


def _fmt_fw(raw: bytes) -> str:
    if raw == b"\xff" * len(raw) or raw == b"\x00" * len(raw):
        return "-"
    rev = raw[::-1][:4]
    return ".".join(f"{b:02X}" for b in rev)


@dataclass(frozen=True)
class NorInfo:
    filename: str
    md5: str
    sha256: str
    mobo: str
    board_id_hex: str
    model: str
    active_slot: str
    hdmi_chip_raw: int
    hdmi_chip_name: str
    id_checksum_ok: bool
    id_checksum_stored: str
    id_checksum_expected: str
    sku: str
    region: str
    console_sn: str
    mobo_sn: str
    kiban_id: str
    lan_mac: str
    wifi_mac: str
    fw_current: str
    fw_factory: str
    fw_min: str
    magic_status: str


@dataclass(frozen=True)
class ErrorLogEntry:
    slot: int
    offset: int | None  # None when read live over UART
    code_u32: int
    code_hex: str
    description: str
    is_empty: bool
    rtc_u32: int
    rtc_hex: str
    rtc_dt: datetime.datetime | None
    rtc_str: str
    rtc_epoch_str: str
    rtc_synced: bool
    pow_state_u32: int
    pow_state_hex: str
    os_state: str
    eap_state: str
    sys_state: str
    up_cause_u32: int
    up_cause_hex: str
    up_cause_str: str
    seq_no_u16: int
    seq_no_hex: str
    seq_desc: str
    dev_pm_u16: int
    dev_pm_hex: str
    dev_pm_str: str
    t_soc_raw: int
    t_soc_c: float | None
    t_env_raw: int
    t_env_c: float | None

    @property
    def severity(self) -> str:
        if self.is_empty:
            return "empty"
        c = self.code_hex
        if c.startswith(("8081", "8005", "8006", "808D", "80000004", "80000005", "80000006", "8000000A", "808011")):
            return "critical"
        if c.startswith(("C002", "C081", "C00C", "B008", "8087", "808E", "8091")):
            return "hardware"
        if c == "80000009":
            return "power"
        return "other"

    def temp_soc_str(self) -> str:
        return f"{self.t_soc_c:.2f} °C" if self.t_soc_c is not None else "N/A"

    def temp_env_str(self) -> str:
        return f"{self.t_env_c:.2f} °C" if self.t_env_c is not None else "N/A"

    def offset_str(self) -> str:
        return f"0x{self.offset:06X}" if self.offset is not None else "Live UART"

    def rtc_detail_str(self) -> str:
        if self.rtc_u32 in (0xFFFFFFFF, 0x00000000):
            return f"N/A  (Raw: 0x{self.rtc_hex})"
        if self.rtc_synced:
            return f"{self.rtc_str}  (Raw: 0x{self.rtc_hex})"
        elapsed = format_elapsed_rtc(self.rtc_u32, include_seconds=True)
        return f"Unsynced CMOS ({elapsed})  [Raw: 0x{self.rtc_hex} | Epoch Date: {self.rtc_epoch_str}]"


@dataclass(frozen=True)
class PatchChange:
    offset: int
    old: bytes
    new: bytes
    description: str

    def format_line(self) -> str:
        old_hex = " ".join(f"{b:02X}" for b in self.old)
        new_hex = " ".join(f"{b:02X}" for b in self.new)
        if len(self.old) > 8:
            old_hex = f"{old_hex[:23]} ... ({len(self.old)}B)"
            new_hex = f"{new_hex[:23]} ... ({len(self.new)}B)"
        return f"  0x{self.offset:06X}  [{old_hex}] -> [{new_hex}]  ({self.description})"


@dataclass(frozen=True)
class PatchResult:
    data: bytes
    changes: list[PatchChange]


def _make_entry(
    slot: int,
    offset: int | None,
    code: int,
    rtc: int,
    pow_state: int,
    up_cause: int,
    seq_no: int,
    dev_pm: int,
    t_soc: int,
    t_env: int,
    epoch_year: int = 2012,
    use_local_tz: bool = True,
) -> ErrorLogEntry:
    code_hex = f"{code:08X}"
    is_empty = code in (0xFFFFFFFF, 0x00000000)
    rtc_dt, rtc_str, rtc_epoch_str, rtc_synced = decode_rtc(rtc, epoch_year=epoch_year, use_local_tz=use_local_tz)
    os_state, eap_state, sys_state = decode_pow_state(pow_state)
    seq_hex = f"{seq_no:04X}"
    return ErrorLogEntry(
        slot=slot,
        offset=offset,
        code_u32=code,
        code_hex=code_hex,
        description=lookup_error_code(code_hex),
        is_empty=is_empty,
        rtc_u32=rtc,
        rtc_hex=f"{rtc:08X}",
        rtc_dt=rtc_dt,
        rtc_str=rtc_str,
        rtc_epoch_str=rtc_epoch_str,
        rtc_synced=rtc_synced,
        pow_state_u32=pow_state,
        pow_state_hex=f"{pow_state:08X}",
        os_state=os_state,
        eap_state=eap_state,
        sys_state=sys_state,
        up_cause_u32=up_cause,
        up_cause_hex=f"{up_cause:08X}",
        up_cause_str=decode_upcause(up_cause),
        seq_no_u16=seq_no,
        seq_no_hex=seq_hex,
        seq_desc=lookup_seq_no(seq_hex),
        dev_pm_u16=dev_pm,
        dev_pm_hex=f"{dev_pm:04X}",
        dev_pm_str=decode_devpm(dev_pm),
        t_soc_raw=t_soc,
        t_soc_c=decode_temp_c(t_soc),
        t_env_raw=t_env,
        t_env_c=decode_temp_c(t_env),
    )


def validate_nor_bytes(path: Path) -> tuple[bytes | None, str | None]:
    if not path.exists():
        return (None, f"Could not find file:\n{path}")
    size = path.stat().st_size
    if size != EXPECTED_SIZE:
        return (
            None,
            f"{path.name} is {size:,} bytes.\n\n"
            f"A valid PS5 Winbond W25Q16JV NOR dump must be exactly {EXPECTED_SIZE:,} bytes (2 MB).",
        )
    return (path.read_bytes(), None)


def extract_nor_info(data: bytes, filename: str = "") -> NorInfo:
    if len(data) != EXPECTED_SIZE:
        raise ValueError(f"Expected {EXPECTED_SIZE} bytes, got {len(data)}")

    act_slot = "A" if data[0x001000] == 0x00 else "B"
    board = data[0x1C4000:0x1C4008]
    board_hex = ":".join(f"{b:02X}" for b in board)
    if board != b"\xff" * 8 and board != b"\x00" * 8:
        bd_map = {0x01: "BD:Yes", 0x03: "BD:No"}
        bd_str = bd_map.get(board[5], "BD:?")
        retail = "Retail" if board[1] == 0x02 else "Non-Retail"
        mobo = f"EDM-0{board[2]}X ({bd_str}, {retail})"
    else:
        mobo = "Unknown"

    model_byte = data[0x1C7011]
    model = PS_MODELS.get(model_byte, f"Unknown (0x{model_byte:02X})")

    hdmi_raw, hdmi_name = detect_hdmi_chip(data)
    csum_ok, _csum_sum, stored_csum, expected_csum = verify_identity_checksum(data)

    sku = _clean_ascii(data[0x1C7230:0x1C723D])
    reg_code = _clean_ascii(data[0x1C7236:0x1C7238])
    region_name = PS_REGIONS.get(reg_code, "Unknown")
    region = f"[{reg_code}] {region_name}" if reg_code != "-" else "-"

    console_sn = _clean_ascii(data[0x1C7210:0x1C7221])
    mobo_sn = _clean_ascii(data[0x1C7200:0x1C7210])
    kiban_id = _clean_ascii(data[0x1C7250:0x1C725D])

    lan_mac = _fmt_mac(data[0x1C4020:0x1C4026])
    wifi_mac = _fmt_mac(data[0x1C73C0:0x1C73C6])

    fw_min = _fmt_fw(data[0x1C8C10:0x1C8C18])
    fw_factory = _fmt_fw(data[0x1C8C20:0x1C8C28])
    fw_current = _fmt_fw(data[0x1C8C30:0x1C8C38])

    magics = [
        ("MBR0", data[0x0000:0x0020] == b"SONY COMPUTER ENTERTAINMENT INC."),
        ("MBR1", data[0x2000:0x2020] == b"Sony Computer Entertainment Inc."),
        ("MBR2", data[0x3000:0x3020] == b"Sony Computer Entertainment Inc."),
        ("EAP1", data[0x1C75FC:0x1C7600] == b"\xE5\xE5\xE5\x01"),
        ("EAP2", data[0x1C81FC:0x1C8200] == b"\xE5\xE5\xE5\x01"),
        ("EAP3", data[0x1CB1FC:0x1CB200] == b"\xE5\xE5\xE5\x01"),
    ]
    bad_magics = [name for name, ok in magics if not ok]
    magic_status = "All OK (MBR0/1/2 + EAP1/2/3)" if not bad_magics else f"WARNING — Missing: {', '.join(bad_magics)}"

    return NorInfo(
        filename=filename,
        md5=hashlib.md5(data).hexdigest().upper(),
        sha256=hashlib.sha256(data).hexdigest().upper(),
        mobo=mobo,
        board_id_hex=board_hex,
        model=model,
        active_slot=act_slot,
        hdmi_chip_raw=hdmi_raw,
        hdmi_chip_name=hdmi_name,
        id_checksum_ok=csum_ok,
        id_checksum_stored=stored_csum.hex().upper(),
        id_checksum_expected=expected_csum.hex().upper(),
        sku=sku,
        region=region,
        console_sn=console_sn,
        mobo_sn=mobo_sn,
        kiban_id=kiban_id,
        lan_mac=lan_mac,
        wifi_mac=wifi_mac,
        fw_current=fw_current,
        fw_factory=fw_factory,
        fw_min=fw_min,
        magic_status=magic_status,
    )


def extract_error_log(
    data: bytes,
    bank: str = "auto",
    epoch_year: int = 2012,
    use_local_tz: bool = True,
) -> tuple[list[ErrorLogEntry], str, bool]:
    """Extract 64 EMC/UART error log slots from NOR.

    bank: 'auto' (fresher of 0x1C5100 vs 0x1CE100), 'primary' (0x1C5100), or 'mirror' (0x1CE100).
    Returns (entries, bank_label_used, banks_differ).
    """
    if len(data) != EXPECTED_SIZE:
        raise ValueError(f"Expected {EXPECTED_SIZE} bytes, got {len(data)}")

    p_raw = data[ERRLOG_PRIMARY_START : ERRLOG_PRIMARY_START + ERRLOG_SLOTS * ERRLOG_ENTRY_SIZE]
    m_raw = data[ERRLOG_MIRROR_START : ERRLOG_MIRROR_START + ERRLOG_SLOTS * ERRLOG_ENTRY_SIZE]
    banks_differ = p_raw != m_raw

    def _read_bank(base_offset: int) -> list[ErrorLogEntry]:
        out: list[ErrorLogEntry] = []
        for slot in range(ERRLOG_SLOTS):
            offset = base_offset + slot * ERRLOG_ENTRY_SIZE
            chunk = data[offset : offset + ERRLOG_ENTRY_SIZE]
            code, rtc, pow_state, up_cause, seq_no, dev_pm, t_soc, t_env, _p0, _p1 = struct.unpack(
                "<IIIIHHHHII", chunk
            )
            out.append(
                _make_entry(
                    slot=slot,
                    offset=offset,
                    code=code,
                    rtc=rtc,
                    pow_state=pow_state,
                    up_cause=up_cause,
                    seq_no=seq_no,
                    dev_pm=dev_pm,
                    t_soc=t_soc,
                    t_env=t_env,
                    epoch_year=epoch_year,
                    use_local_tz=use_local_tz,
                )
            )
        return out

    if bank == "primary":
        return (_read_bank(ERRLOG_PRIMARY_START), "Primary (0x1C5100)", banks_differ)
    if bank == "mirror":
        return (_read_bank(ERRLOG_MIRROR_START), "Mirror (0x1CE100)", banks_differ)

    p_entries = _read_bank(ERRLOG_PRIMARY_START)
    m_entries = _read_bank(ERRLOG_MIRROR_START)

    def _bank_score(entries: list[ErrorLogEntry]) -> tuple[int, int]:
        valid = [e for e in entries if not e.is_empty]
        max_rtc = max((e.rtc_u32 for e in valid if e.rtc_u32 != 0xFFFFFFFF), default=0)
        return (max_rtc, len(valid))

    if _bank_score(p_entries) >= _bank_score(m_entries):
        return (p_entries, "Primary (0x1C5100)", banks_differ)
    return (m_entries, "Mirror (0x1CE100)", banks_differ)


def parse_uart_errlog_line(
    line: str,
    slot: int,
    epoch_year: int = 2012,
    use_local_tz: bool = True,
) -> ErrorLogEntry | None:
    """Parse a live PS5 EMC UART response line:
    OK 00000000 <code> <rtc> <powstate> <upcause> <seqno> <devpm> <tsoc> <tenv>[:XX]
    """
    cleaned = line.strip()
    if ":" in cleaned:
        cleaned = cleaned.rsplit(":", 1)[0].strip()
    parts = cleaned.split()
    try:
        ok_idx = parts.index("OK")
    except ValueError:
        return None
    fields = parts[ok_idx:]
    if len(fields) < 3:
        return None

    def _hex(idx: int, default: int) -> int:
        if idx >= len(fields):
            return default
        try:
            return int(fields[idx], 16)
        except ValueError:
            return default

    code = _hex(2, 0xFFFFFFFF)
    rtc = _hex(3, 0xFFFFFFFF)
    pow_state = _hex(4, 0xFFFFFFFF)
    up_cause = _hex(5, 0xFFFFFFFF)
    seq_no = _hex(6, 0xFFFF) & 0xFFFF
    dev_pm = _hex(7, 0xFFFF) & 0xFFFF
    t_soc = _hex(8, 0xFFFF) & 0xFFFF
    t_env = _hex(9, 0xFFFF) & 0xFFFF

    return _make_entry(
        slot=slot,
        offset=None,
        code=code,
        rtc=rtc,
        pow_state=pow_state,
        up_cause=up_cause,
        seq_no=seq_no,
        dev_pm=dev_pm,
        t_soc=t_soc,
        t_env=t_env,
        epoch_year=epoch_year,
        use_local_tz=use_local_tz,
    )


# =============================================================================
# REALTEK / HDMI IC, CHECKSUM, DONOR TRANSPLANT, EDITION & SERIAL PATCHERS
# =============================================================================
def apply_hdmi_patch(original: bytes, target: str) -> PatchResult:
    """Apply Realtek RTD2175P <-> Nuvoton/Panasonic MN864739 HDMI NOR patch.

    Verified against real PS5 Slim / EDM-03x/04x NOR dumps:
    - 'realtek':   0x1C4062 = 0x01, clear 0x1C40C6 (20B) & 0x1C4923 (1B) to 0xFF,
                   increment 0x1C49BE counter (+1 BE), recompute 0x1C41FE LE checksum.
    - 'panasonic': 0x1C4062 = 0xFF + same full clear/counter + recompute 0x1C41FE checksum.
    - 'nuvoton':   0x1C4062 = 0xFF + recompute 0x1C41FE checksum only.
    """
    if len(original) != EXPECTED_SIZE:
        raise ValueError(f"Expected {EXPECTED_SIZE} bytes, got {len(original)}")
    if target not in HDMI_TARGET_LABELS:
        raise ValueError(f"Invalid HDMI target: {target}")

    buf = bytearray(original)
    changes: list[PatchChange] = []

    new_chip = CHIP_REALTEK if target == HDMI_TARGET_REALTEK else CHIP_NUVOTON_PANASONIC
    old_chip = bytes([buf[OFFSET_CHIP_SELECT]])
    buf[OFFSET_CHIP_SELECT] = new_chip
    changes.append(
        PatchChange(
            OFFSET_CHIP_SELECT,
            old_chip,
            bytes([new_chip]),
            f"HDMI IC selector -> {HDMI_TARGET_LABELS[target]}",
        )
    )

    if target in (HDMI_TARGET_REALTEK, HDMI_TARGET_PANASONIC):
        old_blk = bytes(buf[OFFSET_ZERO_BLOCK_1 : OFFSET_ZERO_BLOCK_1 + ZERO_BLOCK_1_LEN])
        new_blk = b"\xFF" * ZERO_BLOCK_1_LEN
        buf[OFFSET_ZERO_BLOCK_1 : OFFSET_ZERO_BLOCK_1 + ZERO_BLOCK_1_LEN] = new_blk
        changes.append(PatchChange(OFFSET_ZERO_BLOCK_1, old_blk, new_blk, "Clear 20-byte HDMI pairing block"))

        old_flag = bytes([buf[OFFSET_ZERO_BYTE]])
        buf[OFFSET_ZERO_BYTE] = 0xFF
        changes.append(PatchChange(OFFSET_ZERO_BYTE, old_flag, b"\xFF", "Clear conversion flag byte"))

        old_cnt = bytes(buf[OFFSET_WRITE_COUNTER : OFFSET_WRITE_COUNTER + 2])
        cnt_val = ((old_cnt[0] << 8) | old_cnt[1]) + 1
        cnt_val &= 0xFFFF
        new_cnt = bytes([(cnt_val >> 8) & 0xFF, cnt_val & 0xFF])
        buf[OFFSET_WRITE_COUNTER : OFFSET_WRITE_COUNTER + 2] = new_cnt
        changes.append(PatchChange(OFFSET_WRITE_COUNTER, old_cnt, new_cnt, "Increment write counter (+1 BE)"))

    old_csum = bytes(buf[OFFSET_CHECKSUM : OFFSET_CHECKSUM + 2])
    new_csum = compute_identity_checksum(buf)
    buf[OFFSET_CHECKSUM : OFFSET_CHECKSUM + 2] = new_csum
    changes.append(PatchChange(OFFSET_CHECKSUM, old_csum, new_csum, "Recalculate 0x1C4000-0x1C41FF LE checksum"))

    return PatchResult(data=bytes(buf), changes=changes)


def apply_fix_identity_checksum(original: bytes) -> PatchResult:
    """Recalculate only the 0x1C41FE-0x1C41FF identity block checksum."""
    if len(original) != EXPECTED_SIZE:
        raise ValueError(f"Expected {EXPECTED_SIZE} bytes, got {len(original)}")
    buf = bytearray(original)
    old_csum = bytes(buf[OFFSET_CHECKSUM : OFFSET_CHECKSUM + 2])
    new_csum = compute_identity_checksum(buf)
    buf[OFFSET_CHECKSUM : OFFSET_CHECKSUM + 2] = new_csum
    return PatchResult(
        data=bytes(buf),
        changes=[PatchChange(OFFSET_CHECKSUM, old_csum, new_csum, "Recalculate 0x1C4000-0x1C41FF LE checksum")],
    )


def apply_donor_identity(
    donor: bytes,
    customer: bytes,
    include_mobo_sn: bool = False,
    include_macs: bool = False,
) -> PatchResult:
    """Transplant customer Console Serial, SKU, and Current FW (and optional Mobo SN / MACs)
    onto a known-good donor NOR dump. Skips blank (all-0xFF) customer fields safely."""
    if len(donor) != EXPECTED_SIZE or len(customer) != EXPECTED_SIZE:
        raise ValueError("Both donor and customer dumps must be 2,097,152 bytes.")

    buf = bytearray(donor)
    changes: list[PatchChange] = []

    fields: list[tuple[int, int, str]] = [
        (OFFSET_CONSOLE_SERIAL, CONSOLE_SERIAL_LEN, "Transplant Customer Console Serial"),
        (OFFSET_SKU, SKU_LEN, "Transplant Customer SKU & Region"),
        (OFFSET_FW_CURRENT, FW_LEN, "Transplant Customer Current Firmware"),
    ]
    if include_mobo_sn:
        fields.append((OFFSET_MOBO_SERIAL, MOBO_SERIAL_LEN, "Transplant Customer Motherboard Serial"))
    if include_macs:
        fields.append((OFFSET_LAN_MAC, MAC_LEN, "Transplant Customer LAN MAC"))
        fields.append((OFFSET_WIFI_MAC, MAC_LEN, "Transplant Customer Wi-Fi MAC"))

    touched_id_block = False
    for offset, length, desc in fields:
        old = bytes(buf[offset : offset + length])
        new = customer[offset : offset + length]
        if new.count(0xFF) == length or new.count(0x00) == length:
            changes.append(PatchChange(offset, old, old, f"{desc} (SKIPPED — blank in customer dump)"))
            continue
        buf[offset : offset + length] = new
        changes.append(PatchChange(offset, old, new, desc))
        if IDENTITY_BLOCK_START <= offset < IDENTITY_BLOCK_END:
            touched_id_block = True

    if touched_id_block:
        old_csum = bytes(buf[OFFSET_CHECKSUM : OFFSET_CHECKSUM + 2])
        new_csum = compute_identity_checksum(buf)
        buf[OFFSET_CHECKSUM : OFFSET_CHECKSUM + 2] = new_csum
        changes.append(PatchChange(OFFSET_CHECKSUM, old_csum, new_csum, "Recalculate 0x1C4000-0x1C41FF LE checksum"))

    return PatchResult(data=bytes(buf), changes=changes)


def apply_edition_patch(original: bytes, edition: str) -> PatchResult:
    """Change PS5 Console Type / Edition at 0x1C7010 (slim / disc / digital)."""
    if len(original) != EXPECTED_SIZE:
        raise ValueError(f"Expected {EXPECTED_SIZE} bytes, got {len(original)}")
    if edition not in EDITION_BYTES:
        raise ValueError(f"Invalid edition: {edition}")
    buf = bytearray(original)
    old = bytes(buf[OFFSET_CONSOLE_TYPE : OFFSET_CONSOLE_TYPE + CONSOLE_TYPE_LEN])
    new = EDITION_BYTES[edition]
    buf[OFFSET_CONSOLE_TYPE : OFFSET_CONSOLE_TYPE + CONSOLE_TYPE_LEN] = new
    return PatchResult(
        data=bytes(buf),
        changes=[PatchChange(OFFSET_CONSOLE_TYPE, old, new, f"Set Console Edition -> {edition.title()}")],
    )


def apply_serial_patch(original: bytes, new_serial: str) -> PatchResult:
    """Update the 17-byte ASCII Console Serial at 0x1C7210."""
    if len(original) != EXPECTED_SIZE:
        raise ValueError(f"Expected {EXPECTED_SIZE} bytes, got {len(original)}")
    clean = new_serial.strip().upper()
    if not clean or len(clean) > CONSOLE_SERIAL_LEN or not clean.isascii():
        raise ValueError(f"Console serial must be 1-{CONSOLE_SERIAL_LEN} ASCII characters.")
    buf = bytearray(original)
    old = bytes(buf[OFFSET_CONSOLE_SERIAL : OFFSET_CONSOLE_SERIAL + CONSOLE_SERIAL_LEN])
    pad_byte = 0xFF if old.endswith(b"\xff") else 0x00
    encoded = clean.encode("ascii").ljust(CONSOLE_SERIAL_LEN, bytes([pad_byte]))
    buf[OFFSET_CONSOLE_SERIAL : OFFSET_CONSOLE_SERIAL + CONSOLE_SERIAL_LEN] = encoded
    return PatchResult(
        data=bytes(buf),
        changes=[PatchChange(OFFSET_CONSOLE_SERIAL, old, encoded, f"Set Console Serial -> {clean}")],
    )


# =============================================================================
# REPORT FORMATTERS
# =============================================================================
def format_error_log_report(
    info: NorInfo | None,
    entries: list[ErrorLogEntry],
    include_empty: bool = False,
    source_label: str = "NOR Dump",
) -> str:
    shown = entries if include_empty else [e for e in entries if not e.is_empty]
    lines = [
        "=" * 78,
        f"PS5 UART/EMC ERROR LOG REPORT ({source_label})",
        "=" * 78,
    ]
    if info is not None:
        csum_txt = f"OK (0x{info.id_checksum_stored})" if info.id_checksum_ok else f"BAD (0x{info.id_checksum_stored}, expected 0x{info.id_checksum_expected})"
        lines.extend(
            [
                f"File           : {info.filename}",
                f"MD5            : {info.md5}",
                f"Motherboard    : {info.mobo} [{info.board_id_hex}]",
                f"HDMI IC Flag   : {info.hdmi_chip_name}   |   ID Checksum: {csum_txt}",
                f"Model / Slot   : {info.model} / Active Slot {info.active_slot}",
                f"SKU / Region   : {info.sku} / {info.region}",
                f"Console SN     : {info.console_sn}   |   Mobo SN: {info.mobo_sn}",
                f"Firmware       : Current {info.fw_current}  |  Factory {info.fw_factory}  |  Min {info.fw_min}",
                f"MAC Addresses  : LAN {info.lan_mac}  |  Wi-Fi {info.wifi_mac}",
                f"NOR Integrity  : {info.magic_status}",
                "-" * 78,
            ]
        )

    lines.append(f"Logged Errors  : {sum(1 for e in entries if not e.is_empty)} entries shown ({len(shown)} listed)")
    lines.append("=" * 78)
    lines.append("")

    if not shown:
        lines.append("No logged EMC/UART errors found.")
        return "\n".join(lines)

    for e in shown:
        lines.append(
            f"[Slot {e.slot:02d} @ {e.offset_str()}]  {e.rtc_str} (RTC 0x{e.rtc_hex})  |  Code: {e.code_hex}  —  {e.description}"
        )
        lines.append(
            f"   PowState: {e.pow_state_hex} (OS: {e.os_state}, Sub: {e.eap_state}, Sys: {e.sys_state})"
        )
        lines.append(
            f"   UpCause : {e.up_cause_hex} ({e.up_cause_str})   |   DevPm: {e.dev_pm_hex} ({e.dev_pm_str})"
        )
        lines.append(
            f"   SeqNo   : {e.seq_no_hex} ({e.seq_desc})   |   Temp: SoC {e.temp_soc_str()} / Env {e.temp_env_str()}"
        )
        lines.append("")
    return "\n".join(lines)


def build_comparison_report(
    data1: bytes,
    data2: bytes,
    f1_name: str,
    f2_name: str,
    epoch_year: int = 2012,
    use_local_tz: bool = True,
) -> str:
    """Compare Reference Patched BIN vs Newly Pulled Dump BIN with HDMI/config checks & UART delta."""
    lines = [
        f"Reference Patched File : {f1_name}",
        f"Newly Pulled Dump      : {f2_name}",
        "-" * 74,
    ]

    if data1 == data2:
        lines.append("[RESULT] 100% IDENTICAL")
        lines.append("Every single byte in the 2 MB NOR matches your patched file.")
        lines.append("The firmware patch was NOT modified by any system update.")
        return "\n".join(lines)

    # 1. HDMI IC & Identity block (0x001C4000 - 0x001C41FF)
    id_diffs = [i for i in range(IDENTITY_BLOCK_START, IDENTITY_BLOCK_END) if data1[i] != data2[i]]
    _, hdmi1 = detect_hdmi_chip(data1)
    _, hdmi2 = detect_hdmi_chip(data2)
    csum2_ok, _, csum2_stored, csum2_exp = verify_identity_checksum(data2)
    if not id_diffs:
        lines.append(f"[IDENTITY / HDMI BLOCK] INTACT ({hdmi2}, Checksum {'OK' if csum2_ok else 'BAD'})")
    else:
        lines.append(
            f"[IDENTITY / HDMI BLOCK] MODIFIED ({len(id_diffs)} byte(s): {hdmi1} -> {hdmi2}, "
            f"Pulled Checksum: {'OK' if csum2_ok else f'BAD {csum2_stored.hex().upper()} != {csum2_exp.hex().upper()}'})"
        )
        for offset in id_diffs[:20]:
            lines.append(f"  Offset 0x{offset:08X} : Expected 0x{data1[offset]:02X} -> Pulled 0x{data2[offset]:02X}")
        if len(id_diffs) > 20:
            lines.append(f"  ... and {len(id_diffs) - 20} more byte(s) in identity block.")
    lines.append("")

    # 2. Critical edition / serial / SKU config block (0x001C7000 - 0x001C73FF)
    config_diffs = [i for i in range(CONFIG_START, CONFIG_END) if data1[i] != data2[i]]
    if not config_diffs:
        lines.append("[PATCH STATUS] INTACT (UNCHANGED)")
        lines.append("The Edition / Serial / SKU config block (0x001C7000 - 0x001C73FF) is 100% intact.")
        lines.append("Any differences below are normal runtime logs/counters written during use.\n")
    else:
        lines.append(f"[PATCH STATUS] MODIFIED ({len(config_diffs)} byte(s) changed in config block!)")
        for offset in config_diffs[:30]:
            lines.append(f"  Offset 0x{offset:08X} : Expected 0x{data1[offset]:02X} -> Pulled 0x{data2[offset]:02X}")
        if len(config_diffs) > 30:
            lines.append(f"  ... and {len(config_diffs) - 30} more byte(s) in this region.\n")
        else:
            lines.append("")

    # 3. Check for newly recorded UART/EMC errors in the pulled dump
    err1, _, _ = extract_error_log(data1, bank="auto", epoch_year=epoch_year, use_local_tz=use_local_tz)
    err2, bank2, _ = extract_error_log(data2, bank="auto", epoch_year=epoch_year, use_local_tz=use_local_tz)
    new_errors = [
        e2
        for e1, e2 in zip(err1, err2)
        if not e2.is_empty and (e1.code_u32 != e2.code_u32 or e1.rtc_u32 != e2.rtc_u32)
    ]
    if new_errors:
        lines.append(f"[NEW UART ERRORS DETECTED — {bank2}] {len(new_errors)} slot(s) changed/added:")
        for e in sorted(new_errors, key=lambda x: (x.rtc_u32, x.slot), reverse=True)[:15]:
            lines.append(
                f"  Slot {e.slot:02d} ({e.rtc_str}) : {e.code_hex} — {e.description} "
                f"[Sys: {e.sys_state}, SoC: {e.temp_soc_str()}]"
            )
        if len(new_errors) > 15:
            lines.append(f"  ... and {len(new_errors) - 15} more. Open the 'UART Error Log' tab for the full table.")
        lines.append("")

    # 4. Summarize all differing offset ranges across the full 2 MB file
    all_diffs = [i for i in range(EXPECTED_SIZE) if data1[i] != data2[i]]
    lines.append(f"Total Differing Bytes Across 2 MB Chip: {len(all_diffs):,}")
    lines.append("\nChanged Offset Ranges:")

    ranges: list[tuple[int, int]] = []
    start = prev = all_diffs[0]
    for offset in all_diffs[1:]:
        if offset == prev + 1:
            prev = offset
        else:
            ranges.append((start, prev))
            start = prev = offset
    ranges.append((start, prev))

    for r_start, r_end in ranges[:40]:
        length = r_end - r_start + 1
        region = describe_offset_region(r_start)
        lines.append(
            f"  0x{r_start:08X} - 0x{r_end:08X}  ({length:,} byte{'s' if length > 1 else ''})  [{region}]"
        )
    if len(ranges) > 40:
        lines.append(f"  ... and {len(ranges) - 40} additional range(s).")

    return "\n".join(lines)


# =============================================================================
# CUSTOMER / JOB NAMING, DOUBLE-READ PATHS & SETTINGS PERSISTENCE
# =============================================================================
_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_SPACE_OR_MULTI_US_RE = re.compile(r"[\s_]+")
_READ_SUFFIX_RE = re.compile(r"(_read[12])$", re.IGNORECASE)


def sanitize_filename_part(text: str) -> str:
    """Sanitize a customer name or asset ID for Windows filenames (spaces -> underscores)."""
    cleaned = _INVALID_FILENAME_RE.sub("", text.strip())
    cleaned = _SPACE_OR_MULTI_US_RE.sub("_", cleaned)
    return cleaned.strip("_.")


def build_job_prefix(customer_name: str, asset_id: str) -> str:
    """Build 'CustomerName_AssetID' prefix (or whichever part is provided)."""
    parts = [p for p in (sanitize_filename_part(customer_name), sanitize_filename_part(asset_id)) if p]
    return "_".join(parts)


def build_job_filename(
    customer_name: str,
    asset_id: str,
    suffix: str,
    ext: str,
    fallback_stem: str = "PS5",
) -> str:
    """Build an auto-named output filename using CustomerName_AssetID if set."""
    prefix = build_job_prefix(customer_name, asset_id)
    stem = prefix if prefix else sanitize_filename_part(fallback_stem) or "PS5"
    clean_suffix = suffix.lstrip("_")
    clean_ext = ext if ext.startswith(".") else f".{ext}"
    if clean_suffix:
        return f"{stem}_{clean_suffix}{clean_ext}"
    return f"{stem}{clean_ext}"


def resolve_job_directory(
    base_dir: str,
    customer_name: str,
    asset_id: str,
    create_subfolder: bool = True,
    ensure_exists: bool = False,
) -> Path | None:
    """Return target save directory (<BaseFolder>/<CustomerName_AssetID> when enabled)."""
    raw = base_dir.strip()
    if not raw:
        return None
    base = Path(raw)
    prefix = build_job_prefix(customer_name, asset_id)
    target = (base / prefix) if (create_subfolder and prefix) else base
    if ensure_exists:
        target.mkdir(parents=True, exist_ok=True)
    return target


def derive_double_read_paths(chosen_path: str | Path) -> tuple[Path, Path]:
    """Derive distinct (_Read1, _Read2) paths from a single Save As file path."""
    p = Path(chosen_path)
    ext = p.suffix if p.suffix else ".bin"
    base_stem = _READ_SUFFIX_RE.sub("", p.stem)
    return (p.with_name(f"{base_stem}_Read1{ext}"), p.with_name(f"{base_stem}_Read2{ext}"))


def get_settings_path() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(local_app) / "PS5_Repair_Toolkit" / "settings.json"


def load_toolkit_settings() -> dict:
    path = get_settings_path()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_toolkit_settings(settings: dict) -> None:
    path = get_settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except Exception:
        pass

