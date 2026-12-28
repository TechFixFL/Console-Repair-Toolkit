"""Native Windows Xbox One Replacement HDD/SSD Preparation, GPT GUID Patcher, OSU1 & Data Copy."""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import struct
import subprocess
import sys
import uuid
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Callable

GIB = 1024 * 1024 * 1024  # 1,073,741,824 bytes
MIB = 1024 * 1024

# Exact Microsoft / XFiX Xbox One GPT Disk GUIDs
DISK_GUID_500GB = "A2344BDB-D6DE-4766-9EB5-4109A12228E5"
DISK_GUID_1TB = "25E8A1B2-0B2A-4474-93FA-35B847D97EE5"
DISK_GUID_2TB = "5B114955-4A1C-45C4-86DC-D95070008139"

KNOWN_XBOX_ONE_DISK_GUIDS: dict[str, str] = {
    DISK_GUID_500GB: "Standard 500 GB",
    DISK_GUID_1TB: "Standard 1 TB",
    DISK_GUID_2TB: "Standard 2 TB",
}

# Microsoft Basic Data Partition Type GUID
BASIC_DATA_TYPE_GUID = "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"

# Exact 5 Xbox One Partition Definitions (order is mandatory!)
PART_TEMP_GUID = "B3727DA5-A3AC-4B3D-9FD6-2EA54441011B"
PART_USER_GUID = "869BB5E0-3356-4BE6-85F7-29323A675CC7"
PART_SUPPORT_GUID = "C90D7A47-CCB9-4CBA-8C66-0459F6B85724"
PART_UPDATE_GUID = "9A056AD7-32ED-4141-AEB1-AFB9BD5565DC"
PART_UPDATE2_GUID = "24B2197C-9D01-45F9-A8E1-DBBCFA161EB2"

FIXED_TEMP_GIB = 41       # 44,023,414,784 bytes
FIXED_SUPPORT_GIB = 40    # 42,949,672,960 bytes
FIXED_UPDATE_GIB = 12     # 12,884,901,888 bytes
FIXED_UPDATE2_GIB = 7     #  7,516,192,768 bytes
FIXED_OVERHEAD_GIB = FIXED_TEMP_GIB + FIXED_SUPPORT_GIB + FIXED_UPDATE_GIB + FIXED_UPDATE2_GIB  # 100 GiB

STD_USER_GIB = {
    "standard_500gb": (365, DISK_GUID_500GB, "Standard 500 GB"),
    "standard_1tb": (781, DISK_GUID_1TB, "Standard 1 TB"),
    "standard_2tb": (1664, DISK_GUID_2TB, "Standard 2 TB"),
}

LAYOUT_MODE_LABELS: dict[str, str] = {
    "standard_auto": "Auto Standard (500 GB / 1 TB / 2 TB — Recommended)",
    "standard_500gb": "Standard 500 GB (365 GiB User Content)",
    "standard_1tb": "Standard 1 TB (781 GiB User Content)",
    "standard_2tb": "Standard 2 TB (1664 GiB User Content)",
    "non_standard": "Non-Standard / Autosize (e.g., 480/512/960 GB SSD)",
}

GPT_SIGNATURE = b"EFI PART"
GPT_RESERVE_BYTES = 32 * MIB  # 1 MiB start alignment + backup GPT headroom


@dataclass(frozen=True)
class XboxOnePartitionSpec:
    index: int
    name: str
    size_bytes: int
    unique_guid: str
    type_guid: str = BASIC_DATA_TYPE_GUID

    @property
    def size_gib(self) -> float:
        return self.size_bytes / GIB


@dataclass(frozen=True)
class XboxOneDriveLayout:
    mode_used: str
    mode_label: str
    disk_guid: str
    is_standard: bool
    partitions: tuple[XboxOnePartitionSpec, ...]
    warning: str = ""

    @property
    def total_partition_bytes(self) -> int:
        return sum(p.size_bytes for p in self.partitions)


@dataclass
class PhysicalDiskInfo:
    number: int
    friendly_name: str
    bus_type: str
    size_bytes: int
    logical_sector_size: int
    partition_style: str
    is_system: bool
    is_boot: bool
    drive_letters: list[str] = field(default_factory=list)
    volume_labels: list[str] = field(default_factory=list)

    @property
    def is_protected_os_disk(self) -> bool:
        return self.is_system or self.is_boot or any(d.upper() == "C" for d in self.drive_letters)

    @property
    def size_gb_decimal(self) -> float:
        return self.size_bytes / 1_000_000_000

    def display_label(self) -> str:
        letters = ", ".join(f"{d}:" for d in self.drive_letters) if self.drive_letters else "No letters"
        tag = " [OS / PROTECTED]" if self.is_protected_os_disk else ""
        return (
            f"Disk {self.number} — {self.friendly_name} ({self.size_gb_decimal:.1f} GB, "
            f"{self.bus_type}, {self.partition_style}, {letters}){tag}"
        )


@dataclass
class GptVerifyResult:
    ok: bool
    disk_guid: str
    disk_guid_label: str
    primary_crc_ok: bool
    backup_crc_ok: bool
    partition_count: int
    partition_checks: list[str]
    errors: list[str]


def _make_five_partitions(user_gib: int) -> tuple[XboxOnePartitionSpec, ...]:
    return (
        XboxOnePartitionSpec(1, "Temp Content", FIXED_TEMP_GIB * GIB, PART_TEMP_GUID),
        XboxOnePartitionSpec(2, "User Content", user_gib * GIB, PART_USER_GUID),
        XboxOnePartitionSpec(3, "System Support", FIXED_SUPPORT_GIB * GIB, PART_SUPPORT_GUID),
        XboxOnePartitionSpec(4, "System Update", FIXED_UPDATE_GIB * GIB, PART_UPDATE_GUID),
        XboxOnePartitionSpec(5, "System Update 2", FIXED_UPDATE2_GIB * GIB, PART_UPDATE2_GUID),
    )


def compute_xbox_one_layout(disk_size_bytes: int, mode: str = "standard_auto") -> XboxOneDriveLayout:
    """Calculate the exact 5-partition Xbox One layout and Disk GUID for a given drive size."""
    if mode not in LAYOUT_MODE_LABELS:
        raise ValueError(f"Unknown Xbox One layout mode: {mode}")

    usable_bytes = disk_size_bytes - GPT_RESERVE_BYTES
    min_non_std = (FIXED_OVERHEAD_GIB + 16) * GIB
    if usable_bytes < min_non_std:
        raise ValueError(
            f"Drive is too small ({disk_size_bytes / 1e9:.1f} GB). Xbox One requires at least ~125 GB "
            "(500 GB / 1 TB / 2 TB recommended)."
        )

    if mode == "standard_auto":
        if usable_bytes >= (FIXED_OVERHEAD_GIB + 1664) * GIB:
            mode = "standard_2tb"
        elif usable_bytes >= (FIXED_OVERHEAD_GIB + 781) * GIB:
            mode = "standard_1tb"
        elif usable_bytes >= (FIXED_OVERHEAD_GIB + 365) * GIB:
            mode = "standard_500gb"
        else:
            mode = "non_standard"

    if mode in STD_USER_GIB:
        user_gib, disk_guid, label = STD_USER_GIB[mode]
        required = (FIXED_OVERHEAD_GIB + user_gib) * GIB
        if usable_bytes < required:
            raise ValueError(
                f"Drive ({disk_size_bytes / 1e9:.1f} GB) is too small for {label} "
                f"(needs at least {(required + GPT_RESERVE_BYTES) / 1e9:.1f} GB). "
                "Select a smaller standard size or 'Non-Standard / Autosize'."
            )
        return XboxOneDriveLayout(
            mode_used=mode,
            mode_label=label,
            disk_guid=disk_guid,
            is_standard=True,
            partitions=_make_five_partitions(user_gib),
        )

    # Non-Standard / Autosize: floor User Content to 1 GiB boundary, cap cleanly at 1940 GiB (<= ~2 TiB max)
    avail_user_gib = int((usable_bytes - FIXED_OVERHEAD_GIB * GIB) // GIB)
    user_gib = max(16, min(avail_user_gib, 1940))
    if disk_size_bytes >= 1_200_000_000_000:
        disk_guid = DISK_GUID_2TB
    elif disk_size_bytes >= 600_000_000_000:
        disk_guid = DISK_GUID_1TB
    else:
        disk_guid = DISK_GUID_500GB

    return XboxOneDriveLayout(
        mode_used="non_standard",
        mode_label=f"Non-Standard Autosize ({user_gib} GiB User Content)",
        disk_guid=disk_guid,
        is_standard=False,
        partitions=_make_five_partitions(user_gib),
        warning=(
            "Non-Standard layout selected: uses full available capacity, but future Xbox factory resets "
            "or official OSU1 updates can sometimes complain if User Content differs from 500GB/1TB/2TB."
        ),
    )


# =============================================================================
# PURE-PYTHON GPT BINARY PATCHER & VERIFIER (PRIMARY + BACKUP HEADERS & CRCS)
# =============================================================================
def _guid_to_le(guid_str: str) -> bytes:
    return uuid.UUID(guid_str).bytes_le


def _le_to_guid(raw16: bytes) -> str:
    return str(uuid.UUID(bytes_le=raw16)).upper()


def _encode_gpt_name(name: str) -> bytes:
    enc = name.encode("utf-16-le")[:72]
    return enc.ljust(72, b"\x00")


def _decode_gpt_name(raw72: bytes) -> str:
    return raw72.decode("utf-16-le", errors="ignore").rstrip("\x00")


def _crc32_u32(data: bytes | bytearray) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def _recompute_header_crc(hdr: bytearray, header_size: int) -> None:
    hdr[16:20] = b"\x00\x00\x00\x00"
    crc = _crc32_u32(hdr[:header_size])
    struct.pack_into("<I", hdr, 16, crc)


def patch_gpt_on_stream(
    fh: BinaryIO,
    layout: XboxOneDriveLayout,
    sector_size: int = 512,
) -> None:
    """Patch Primary & Backup GPT Disk GUID and 5 Partition GUIDs/Names in-place on a seekable stream."""
    fh.seek(sector_size)
    primary_sector = bytearray(fh.read(sector_size))
    if len(primary_sector) < 92 or primary_sector[0:8] != GPT_SIGNATURE:
        raise ValueError("Primary GPT header signature ('EFI PART') not found at LBA 1.")

    header_size = struct.unpack_from("<I", primary_sector, 12)[0]
    if header_size < 92 or header_size > sector_size:
        raise ValueError(f"Unsupported GPT header size: {header_size}")

    current_lba, backup_lba, _first_u, _last_u = struct.unpack_from("<QQQQ", primary_sector, 24)
    part_entry_lba, num_entries, entry_size = struct.unpack_from("<QII", primary_sector, 72)

    if num_entries < 5 or entry_size < 128:
        raise ValueError(f"Unexpected GPT entry table geometry (count={num_entries}, size={entry_size}).")

    table_bytes_len = num_entries * entry_size
    fh.seek(part_entry_lba * sector_size)
    entries_buf = bytearray(fh.read(table_bytes_len))
    if len(entries_buf) != table_bytes_len:
        raise ValueError("Could not read full GPT partition entry array.")

    # Verify 5 populated partitions exist and patch TypeGUID, UniqueGUID, and UTF-16LE Name
    for idx, spec in enumerate(layout.partitions):
        off = idx * entry_size
        first_lba, last_lba = struct.unpack_from("<QQ", entries_buf, off + 32)
        if first_lba == 0 and last_lba == 0:
            raise ValueError(f"GPT partition entry #{idx + 1} is empty — expected 5 created partitions.")
        entries_buf[off : off + 16] = _guid_to_le(spec.type_guid)
        entries_buf[off + 16 : off + 32] = _guid_to_le(spec.unique_guid)
        entries_buf[off + 56 : off + 128] = _encode_gpt_name(spec.name)

    # Clear any extra entries beyond 5 just in case
    for idx in range(5, num_entries):
        off = idx * entry_size
        if any(entries_buf[off : off + 16]):
            raise ValueError(
                f"Unexpected extra partition found in GPT slot #{idx + 1} (Xbox One requires exactly 5 partitions)."
            )

    array_crc = _crc32_u32(entries_buf)

    # Patch Primary GPT Header
    primary_sector[56:72] = _guid_to_le(layout.disk_guid)
    struct.pack_into("<I", primary_sector, 88, array_crc)
    _recompute_header_crc(primary_sector, header_size)

    # Construct matching Backup GPT Header at backup_lba
    table_sectors = (table_bytes_len + sector_size - 1) // sector_size
    backup_entry_lba = backup_lba - table_sectors
    backup_sector = bytearray(primary_sector)
    struct.pack_into("<Q", backup_sector, 24, backup_lba)        # CurrentLBA
    struct.pack_into("<Q", backup_sector, 32, current_lba)       # BackupLBA
    struct.pack_into("<Q", backup_sector, 72, backup_entry_lba)  # PartitionEntryLBA
    struct.pack_into("<I", backup_sector, 88, array_crc)
    _recompute_header_crc(backup_sector, header_size)

    # Write Primary Entry Array + Primary Header + Backup Entry Array + Backup Header
    fh.seek(part_entry_lba * sector_size)
    fh.write(entries_buf)

    fh.seek(current_lba * sector_size)
    fh.write(primary_sector)

    fh.seek(backup_entry_lba * sector_size)
    fh.write(entries_buf)

    fh.seek(backup_lba * sector_size)
    fh.write(backup_sector)
    fh.flush()


def verify_gpt_on_stream(fh: BinaryIO, sector_size: int = 512) -> GptVerifyResult:
    """Read back and verify Primary & Backup GPT headers, CRCs, Disk GUID, and all 5 Xbox One partitions."""
    errors: list[str] = []
    checks: list[str] = []

    fh.seek(sector_size)
    pri = fh.read(sector_size)
    if len(pri) < 92 or pri[0:8] != GPT_SIGNATURE:
        return GptVerifyResult(False, "-", "Not GPT", False, False, 0, [], ["Primary GPT signature missing."])

    hdr_sz = struct.unpack_from("<I", pri, 12)[0]
    stored_pri_crc = struct.unpack_from("<I", pri, 16)[0]
    pri_check = bytearray(pri[:hdr_sz])
    pri_check[16:20] = b"\x00\x00\x00\x00"
    pri_crc_ok = (_crc32_u32(pri_check) == stored_pri_crc)
    if not pri_crc_ok:
        errors.append("Primary GPT header CRC32 mismatch.")

    _cur_lba, bak_lba = struct.unpack_from("<QQ", pri, 24)
    disk_guid = _le_to_guid(pri[56:72])
    disk_label = KNOWN_XBOX_ONE_DISK_GUIDS.get(disk_guid, "NON-XBOX / UNKNOWN Disk GUID")
    if disk_guid not in KNOWN_XBOX_ONE_DISK_GUIDS:
        errors.append(f"Disk GUID {disk_guid} is not a standard Xbox One Disk GUID.")

    part_lba, num_entries, entry_size = struct.unpack_from("<QII", pri, 72)
    stored_arr_crc = struct.unpack_from("<I", pri, 88)[0]

    fh.seek(part_lba * sector_size)
    arr = fh.read(num_entries * entry_size)
    if _crc32_u32(arr) != stored_arr_crc:
        errors.append("Primary GPT partition entry array CRC32 mismatch.")

    # Verify Backup GPT Header
    fh.seek(bak_lba * sector_size)
    bak = fh.read(sector_size)
    bak_crc_ok = False
    if len(bak) >= hdr_sz and bak[0:8] == GPT_SIGNATURE:
        stored_bak_crc = struct.unpack_from("<I", bak, 16)[0]
        bak_check = bytearray(bak[:hdr_sz])
        bak_check[16:20] = b"\x00\x00\x00\x00"
        bak_crc_ok = (_crc32_u32(bak_check) == stored_bak_crc) and (_le_to_guid(bak[56:72]) == disk_guid)
    if not bak_crc_ok:
        errors.append("Backup GPT header missing, corrupt, or Disk GUID mismatch.")

    expected_parts = [
        ("Temp Content", PART_TEMP_GUID),
        ("User Content", PART_USER_GUID),
        ("System Support", PART_SUPPORT_GUID),
        ("System Update", PART_UPDATE_GUID),
        ("System Update 2", PART_UPDATE2_GUID),
    ]

    populated = 0
    for idx in range(num_entries):
        off = idx * entry_size
        if not any(arr[off : off + 16]):
            continue
        populated += 1
        uid = _le_to_guid(arr[off + 16 : off + 32])
        f_lba, l_lba = struct.unpack_from("<QQ", arr, off + 32)
        size_gib = ((l_lba - f_lba + 1) * sector_size) / GIB
        name = _decode_gpt_name(arr[off + 56 : off + 128])
        if idx < 5:
            exp_name, exp_guid = expected_parts[idx]
            ok_p = (uid == exp_guid)
            status = "OK" if ok_p else f"BAD GUID (expected {exp_guid})"
            if not ok_p:
                errors.append(f"Partition #{idx + 1} ({name}) has wrong GUID {uid}.")
            checks.append(f"  #{idx + 1} {name:<16} | {size_gib:7.2f} GiB | {uid} | {status}")
        else:
            errors.append(f"Unexpected extra partition #{idx + 1}: {name} ({uid}).")

    if populated != 5:
        errors.append(f"Expected exactly 5 partitions, found {populated}.")

    return GptVerifyResult(
        ok=(len(errors) == 0),
        disk_guid=disk_guid,
        disk_guid_label=disk_label,
        primary_crc_ok=pri_crc_ok,
        backup_crc_ok=bak_crc_ok,
        partition_count=populated,
        partition_checks=checks,
        errors=errors,
    )


def create_synthetic_gpt_image(path: Path, layout: XboxOneDriveLayout, sector_size: int = 512) -> None:
    """Create a tiny valid sparse/minimal GPT disk image (for unit tests — never touches real hardware)."""
    # Compact virtual disk (64 MiB total with realistic LBA geometry in partition entries)
    total_sectors = 131072  # 64 MiB at 512B sectors
    buf = bytearray(total_sectors * sector_size)

    # Protective MBR at LBA 0
    buf[446 + 4] = 0xEE
    buf[510:512] = b"\x55\xAA"

    num_entries = 128
    entry_size = 128
    part_entry_lba = 2
    first_usable = 34
    last_usable = total_sectors - 34
    backup_lba = total_sectors - 1

    # Populate 5 placeholder partition entries with random Windows GUIDs (to be patched!)
    entries = bytearray(num_entries * entry_size)
    cur_lba = 2048
    for idx in range(5):
        off = idx * entry_size
        entries[off : off + 16] = _guid_to_le(BASIC_DATA_TYPE_GUID)
        entries[off + 16 : off + 32] = uuid.uuid4().bytes_le
        end_lba = cur_lba + 4095
        struct.pack_into("<QQ", entries, off + 32, cur_lba, end_lba)
        entries[off + 56 : off + 128] = _encode_gpt_name(f"Basic data partition {idx + 1}")
        cur_lba = end_lba + 1

    arr_crc = _crc32_u32(entries)
    pri = bytearray(sector_size)
    pri[0:8] = GPT_SIGNATURE
    struct.pack_into("<III", pri, 8, 0x00010000, 92, 0)
    struct.pack_into("<QQQQ", pri, 24, 1, backup_lba, first_usable, last_usable)
    pri[56:72] = uuid.uuid4().bytes_le
    struct.pack_into("<QIII", pri, 72, part_entry_lba, num_entries, entry_size, arr_crc)
    _recompute_header_crc(pri, 92)

    buf[sector_size : 2 * sector_size] = pri
    buf[2 * sector_size : 2 * sector_size + len(entries)] = entries
    path.write_bytes(bytes(buf))


# =============================================================================
# WINDOWS ADMIN ELEVATION, DISK DISCOVERY & PREPARE ORCHESTRATOR
# =============================================================================
def is_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> bool:
    """Relaunch the current executable or Python script with UAC Administrator elevation."""
    if os.name != "nt":
        return False
    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = subprocess.list2cmdline(sys.argv[1:])
    else:
        exe = sys.executable
        params = subprocess.list2cmdline(sys.argv)
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, os.getcwd(), 1)
    return rc > 32


def close_root_after_relaunch(root) -> None:
    """Cleanly disconnect hardware monitors and close the old non-admin window after UAC relaunch."""
    cb = getattr(root, "_app_close_cb", None)
    try:
        if callable(cb):
            cb()
            return
    except Exception:
        pass
    try:
        root.quit()
    except Exception:
        pass
    try:
        root.destroy()
    except Exception:
        pass


def _run_powershell(script: str, timeout: int = 180) -> str:
    proc = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-InputFormat",
            "None",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"PowerShell exited with code {proc.returncode}").strip()
        raise RuntimeError(err)
    return proc.stdout.strip()


# =============================================================================
# NATIVE WIN32 (KERNEL32 / DEVICEIOCONTROL) PHYSICAL DISK & VOLUME ENUMERATION
# =============================================================================
_BUS_TYPE_MAP: dict[int, str] = {
    0: "Unknown",
    1: "SCSI",
    2: "ATAPI",
    3: "ATA",
    4: "1394",
    5: "SSA",
    6: "Fibre",
    7: "USB",
    8: "RAID",
    9: "iSCSI",
    10: "SAS",
    11: "SATA",
    12: "SD",
    13: "MMC",
    14: "Virtual",
    15: "FileBackedVirtual",
    16: "Spaces",
    17: "NVMe",
    18: "SCM",
    19: "UFS",
}

_PART_STYLE_MAP: dict[int, str] = {
    0: "MBR",
    1: "GPT",
    2: "RAW",
}

_IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400
_IOCTL_DISK_GET_DRIVE_GEOMETRY_EX = 0x000700A0
_IOCTL_DISK_GET_LENGTH_INFO = 0x0007405C
_IOCTL_DISK_GET_DRIVE_LAYOUT_EX = 0x00070050
_IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS = 0x00560000

_FILE_SHARE_RW = 0x00000001 | 0x00000002
_OPEN_EXISTING = 3
_GENERIC_READ = 0x80000000


def _get_kernel32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.DeviceIoControl.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_void_p,
    ]
    k32.DeviceIoControl.restype = ctypes.c_int
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = ctypes.c_int
    k32.GetLogicalDriveStringsW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p]
    k32.GetLogicalDriveStringsW.restype = ctypes.c_uint32
    k32.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    k32.GetDriveTypeW.restype = ctypes.c_uint32
    k32.GetVolumeInformationW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_uint32,
    ]
    k32.GetVolumeInformationW.restype = ctypes.c_int
    return k32


def _extract_cstr(buf: bytes, offset: int) -> str:
    if offset <= 0 or offset >= len(buf):
        return ""
    end = buf.find(b"\x00", offset)
    if end < 0:
        end = len(buf)
    return buf[offset:end].decode("ascii", errors="ignore").strip()


def _enum_logical_volume_map(k32) -> dict[int, tuple[list[str], list[str]]]:
    """Map physical disk number -> ([drive_letters], [volume_labels]) using native Win32 IOCTLs (no PowerShell)."""
    invalid = ctypes.c_void_p(-1).value
    buf = ctypes.create_unicode_buffer(512)
    nchars = k32.GetLogicalDriveStringsW(512, buf)
    if not nchars:
        return {}
    roots = [r for r in buf.value.split("\x00") if r]
    # Note: buf.value stops at first NUL, so read raw slice:
    roots = [r for r in buf[:nchars].split("\x00") if r]

    disk_vols: dict[int, tuple[list[str], list[str]]] = {}
    for root in roots:
        # Only inspect DRIVE_REMOVABLE (2) and DRIVE_FIXED (3) — never stall on network/CD drives
        dtype = k32.GetDriveTypeW(root)
        if dtype not in (2, 3):
            continue
        letter = root[0].upper()
        lbl_buf = ctypes.create_unicode_buffer(261)
        fs_buf = ctypes.create_unicode_buffer(64)
        label = ""
        if k32.GetVolumeInformationW(root, lbl_buf, 261, None, None, None, fs_buf, 64):
            label = lbl_buf.value.strip()

        vh = k32.CreateFileW(rf"\\.\{letter}:", 0, _FILE_SHARE_RW, None, _OPEN_EXISTING, 0, None)
        if vh in (None, 0, invalid):
            continue
        try:
            out_buf = ctypes.create_string_buffer(256)
            ret = ctypes.c_uint32(0)
            ok = k32.DeviceIoControl(
                vh,
                _IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS,
                None,
                0,
                out_buf,
                len(out_buf),
                ctypes.byref(ret),
                None,
            )
            if ok and ret.value >= 16:
                raw = out_buf.raw[: ret.value]
                num_ext = struct.unpack_from("<I", raw, 0)[0]
                for i in range(min(num_ext, 8)):
                    ext_off = 8 + i * 24
                    if ext_off + 4 <= len(raw):
                        dnum = struct.unpack_from("<I", raw, ext_off)[0]
                        letters_list, labels_list = disk_vols.setdefault(dnum, ([], []))
                        if letter not in letters_list:
                            letters_list.append(letter)
                        if label and label not in labels_list:
                            labels_list.append(label)
        finally:
            k32.CloseHandle(vh)
    return disk_vols


def list_physical_disks(max_disks: int = 32) -> list[PhysicalDiskInfo]:
    """Enumerate Windows physical disks natively via Win32 DeviceIoControl (<20 ms, zero PowerShell/WMI timeouts)."""
    if os.name != "nt":
        return []
    k32 = _get_kernel32()
    invalid = ctypes.c_void_p(-1).value
    vol_map = _enum_logical_volume_map(k32)
    sys_drive = (os.environ.get("SystemDrive") or "C:")[0].upper()

    disks: list[PhysicalDiskInfo] = []
    sys_disk_mapped = False

    for num in range(max_disks):
        path = rf"\\.\PhysicalDrive{num}"
        # dwDesiredAccess=0 (metadata query) works BOTH as Admin AND Standard User!
        h = k32.CreateFileW(path, 0, _FILE_SHARE_RW, None, _OPEN_EXISTING, 0, None)
        if h in (None, 0, invalid):
            continue

        friendly = f"Physical Disk {num}"
        bus_type = "Unknown"
        size_bytes = 0
        sector_size = 512
        part_style = "RAW"

        try:
            # 1. Storage Device Property -> Vendor, Product (Friendly Name) & Bus Type
            query = struct.pack("<II4s", 0, 0, b"\x00\x00\x00\x00")
            prop_buf = ctypes.create_string_buffer(1024)
            ret = ctypes.c_uint32(0)
            if k32.DeviceIoControl(
                h,
                _IOCTL_STORAGE_QUERY_PROPERTY,
                query,
                len(query),
                prop_buf,
                len(prop_buf),
                ctypes.byref(ret),
                None,
            ) and ret.value >= 32:
                raw = prop_buf.raw[: ret.value]
                v_off, p_off, _r_off, _s_off, btype = struct.unpack_from("<IIIII", raw, 12)
                vendor = _extract_cstr(raw, v_off)
                product = _extract_cstr(raw, p_off)
                if vendor and product:
                    friendly = product if product.lower().startswith(vendor.lower()) else f"{vendor} {product}"
                elif product:
                    friendly = product
                elif vendor:
                    friendly = vendor
                bus_type = _BUS_TYPE_MAP.get(btype, f"Bus({btype})")

            # 2. Disk Geometry Ex -> Total Size & Logical Sector Size
            geom_buf = ctypes.create_string_buffer(256)
            ret2 = ctypes.c_uint32(0)
            if k32.DeviceIoControl(
                h,
                _IOCTL_DISK_GET_DRIVE_GEOMETRY_EX,
                None,
                0,
                geom_buf,
                len(geom_buf),
                ctypes.byref(ret2),
                None,
            ) and ret2.value >= 32:
                raw_g = geom_buf.raw[: ret2.value]
                sec = struct.unpack_from("<I", raw_g, 20)[0]
                dsize = struct.unpack_from("<q", raw_g, 24)[0]
                if sec in (512, 1024, 2048, 4096):
                    sector_size = sec
                if dsize > 0:
                    size_bytes = dsize
        finally:
            k32.CloseHandle(h)

        # 3. Partition Style & Exact Length (requires GENERIC_READ when elevated; graceful fallback otherwise)
        h_rd = k32.CreateFileW(path, _GENERIC_READ, _FILE_SHARE_RW, None, _OPEN_EXISTING, 0, None)
        if h_rd not in (None, 0, invalid):
            try:
                if size_bytes <= 0:
                    len_buf = ctypes.create_string_buffer(16)
                    ret_l = ctypes.c_uint32(0)
                    if k32.DeviceIoControl(
                        h_rd,
                        _IOCTL_DISK_GET_LENGTH_INFO,
                        None,
                        0,
                        len_buf,
                        len(len_buf),
                        ctypes.byref(ret_l),
                        None,
                    ) and ret_l.value >= 8:
                        size_bytes = struct.unpack_from("<q", len_buf.raw, 0)[0]

                lay_buf = ctypes.create_string_buffer(4096)
                ret_p = ctypes.c_uint32(0)
                if k32.DeviceIoControl(
                    h_rd,
                    _IOCTL_DISK_GET_DRIVE_LAYOUT_EX,
                    None,
                    0,
                    lay_buf,
                    len(lay_buf),
                    ctypes.byref(ret_p),
                    None,
                ) and ret_p.value >= 8:
                    pstyle_id = struct.unpack_from("<I", lay_buf.raw, 0)[0]
                    part_style = _PART_STYLE_MAP.get(pstyle_id, "RAW")
            finally:
                k32.CloseHandle(h_rd)

        letters, labels = vol_map.get(num, ([], []))
        if part_style == "RAW" and letters and not is_admin():
            part_style = "Initialized"

        is_os = any(dl.upper() == sys_drive for dl in letters)
        if is_os:
            sys_disk_mapped = True

        disks.append(
            PhysicalDiskInfo(
                number=num,
                friendly_name=friendly,
                bus_type=bus_type,
                size_bytes=max(0, size_bytes),
                logical_sector_size=sector_size,
                partition_style=part_style,
                is_system=is_os,
                is_boot=is_os,
                drive_letters=list(letters),
                volume_labels=list(labels),
            )
        )

    # Extra safety guard: if OS SystemDrive couldn't be mapped via extents, never leave Disk 0 unprotected
    if disks and not sys_disk_mapped:
        for d in disks:
            if d.number == 0:
                d.is_system = True
                d.is_boot = True
                break

    return disks


def verify_physical_drive_gpt(disk_number: int, sector_size: int = 512) -> GptVerifyResult:
    if not is_admin():
        raise PermissionError("Administrator privileges are required to read raw GPT headers.")
    raw_path = rf"\\.\PhysicalDrive{disk_number}"
    with open(raw_path, "rb", buffering=0) as fh:
        return verify_gpt_on_stream(fh, sector_size=sector_size)


def prepare_xbox_one_drive(
    disk: PhysicalDiskInfo,
    mode: str,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
) -> tuple[XboxOneDriveLayout, GptVerifyResult, dict[str, str]]:
    """Wipe, partition (5 NTFS volumes, no MSR), patch Xbox One GPT GUIDs, and verify a target drive."""
    if not is_admin():
        raise PermissionError("Administrator privileges are required to prepare an Xbox One hard drive.")
    if disk.is_protected_os_disk:
        raise PermissionError(
            f"SAFETY BLOCK: Disk {disk.number} ({disk.friendly_name}) is a Windows System/Boot drive and cannot be wiped."
        )

    def _log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    def _prog(pct: int, lbl: str) -> None:
        if progress_cb:
            progress_cb(pct, lbl)

    layout = compute_xbox_one_layout(disk.size_bytes, mode=mode)
    _log(f"[PLAN] Target: Disk {disk.number} ({disk.friendly_name}, {disk.size_gb_decimal:.1f} GB)")
    _log(f"[PLAN] Layout: {layout.mode_label}  |  Disk GUID: {layout.disk_guid}")
    if layout.warning:
        _log(f"[NOTE] {layout.warning}")
    for p in layout.partitions:
        _log(f"       Part {p.index}: {p.name:<16} {p.size_gib:7.1f} GiB  GUID={p.unique_guid}")

    _prog(10, "Clearing disk & initializing pure GPT...")
    _log("[STEP 1/4] Clearing existing partitions and initializing pure GPT (no MSR partition)...")
    ps_init = f"""
$ErrorActionPreference = 'Stop'
Set-Disk -Number {disk.number} -IsOffline $false -ErrorAction SilentlyContinue
Set-Disk -Number {disk.number} -IsReadOnly $false -ErrorAction SilentlyContinue
Clear-Disk -Number {disk.number} -RemoveData -RemoveOEM -Confirm:$false -ErrorAction SilentlyContinue
Initialize-Disk -Number {disk.number} -PartitionStyle GPT
"""
    _run_powershell(ps_init, timeout=120)

    # Create and NTFS-format the 5 partitions in exact order
    for idx, spec in enumerate(layout.partitions, start=1):
        pct = 15 + idx * 12
        _prog(pct, f"Creating & formatting #{idx}: {spec.name}...")
        _log(f"[STEP 2/4] Creating Partition {idx}/5: '{spec.name}' ({spec.size_bytes:,} bytes, NTFS 4096B)...")
        safe_label = spec.name.replace("'", "''")
        ps_part = f"""
$ErrorActionPreference = 'Stop'
$p = New-Partition -DiskNumber {disk.number} -Size {spec.size_bytes} -AssignDriveLetter
Format-Volume -Partition $p -FileSystem NTFS -NewFileSystemLabel '{safe_label}' -AllocationUnitSize 4096 -Confirm:$false | Out-Null
"""
        _run_powershell(ps_part, timeout=180)

    # Take disk offline so Windows releases volume locks cleanly, then patch Primary & Backup GPT GUIDs
    _prog(82, "Patching Xbox One GPT Disk & Partition GUIDs...")
    _log("[STEP 3/4] Setting disk offline briefly to patch Primary & Backup GPT Disk/Partition GUIDs...")
    _run_powershell(f"Set-Disk -Number {disk.number} -IsOffline $true", timeout=60)
    try:
        raw_path = rf"\\.\PhysicalDrive{disk.number}"
        with open(raw_path, "r+b", buffering=0) as fh:
            patch_gpt_on_stream(fh, layout, sector_size=disk.logical_sector_size or 512)
            verify = verify_gpt_on_stream(fh, sector_size=disk.logical_sector_size or 512)
    finally:
        _run_powershell(
            f"Set-Disk -Number {disk.number} -IsOffline $false; Update-HostStorageCache",
            timeout=60,
        )

    _prog(95, "Verifying GPT headers & mounted volumes...")
    _log(f"[STEP 4/4] GPT Verification: {'PASSED 100%' if verify.ok else 'FAILED'}")
    for line in verify.partition_checks:
        _log(line)
    for err in verify.errors:
        _log(f"  [ERROR] {err}")

    if not verify.ok:
        raise RuntimeError("Xbox One GPT verification failed:\n" + "\n".join(verify.errors))

    # Query newly mounted drive letters by label
    mounted = find_mounted_xbox_volumes(disk_number=disk.number)
    _prog(100, "Xbox One drive ready!")
    return layout, verify, mounted


def find_mounted_xbox_volumes(disk_number: int | None = None) -> dict[str, str]:
    """Return mapping of Xbox One partition label -> root path (e.g. {'System Update': 'G:\\'}) via native Win32."""
    if os.name != "nt":
        return {}
    xbox_names = {"Temp Content", "User Content", "System Support", "System Update", "System Update 2"}
    k32 = _get_kernel32()
    invalid = ctypes.c_void_p(-1).value
    buf = ctypes.create_unicode_buffer(512)
    nchars = k32.GetLogicalDriveStringsW(512, buf)
    if not nchars:
        return {}
    roots = [r for r in buf[:nchars].split("\x00") if r]
    out: dict[str, str] = {}
    for root in roots:
        if k32.GetDriveTypeW(root) not in (2, 3):
            continue
        lbl_buf = ctypes.create_unicode_buffer(261)
        fs_buf = ctypes.create_unicode_buffer(64)
        if not k32.GetVolumeInformationW(root, lbl_buf, 261, None, None, None, fs_buf, 64):
            continue
        lbl = lbl_buf.value.strip()
        if lbl not in xbox_names:
            continue
        if disk_number is not None:
            letter = root[0].upper()
            vh = k32.CreateFileW(rf"\\.\{letter}:", 0, _FILE_SHARE_RW, None, _OPEN_EXISTING, 0, None)
            matched = False
            if vh not in (None, 0, invalid):
                try:
                    ext_buf = ctypes.create_string_buffer(256)
                    ret = ctypes.c_uint32(0)
                    if k32.DeviceIoControl(
                        vh, _IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS, None, 0, ext_buf, len(ext_buf), ctypes.byref(ret), None
                    ) and ret.value >= 16:
                        dnum = struct.unpack_from("<I", ext_buf.raw, 8)[0]
                        matched = (dnum == disk_number)
                finally:
                    k32.CloseHandle(vh)
            if not matched:
                continue
        out[lbl] = root
    return out


def get_volume_filesystem(root_path: Path) -> str:
    """Return filesystem type ('NTFS', 'FAT32', 'exFAT', etc.) for a Windows drive letter via native Win32."""
    if os.name != "nt":
        return ""
    drive = root_path.drive.rstrip(":\\")
    if not drive:
        return ""
    k32 = _get_kernel32()
    lbl_buf = ctypes.create_unicode_buffer(261)
    fs_buf = ctypes.create_unicode_buffer(64)
    if k32.GetVolumeInformationW(f"{drive}:\\", lbl_buf, 261, None, None, None, fs_buf, 64):
        return fs_buf.value.strip().upper()
    return ""


# =============================================================================
# OSU1 ($SystemUpdate) COPY & OLD-TO-NEW XBOX DRIVE DATA COPY
# =============================================================================
def copy_osu1_package(
    source_path: Path,
    target_root: Path,
    target_mode: str,  # "usb" or "system_update_partition"
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> int:
    """Copy or extract an OSU1.zip or $SystemUpdate folder to either a USB stick or Xbox System Update partition."""
    def _log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    def _prog(pct: int, lbl: str) -> None:
        if progress_cb:
            progress_cb(pct, lbl)

    if not source_path.exists():
        raise FileNotFoundError(f"OSU1 source not found: {source_path}")
    if not target_root.exists():
        raise FileNotFoundError(f"Target folder/drive not found: {target_root}")

    if target_mode == "usb":
        dest_dir = target_root / "$SystemUpdate"
    else:
        dest_dir = target_root
    dest_dir.mkdir(parents=True, exist_ok=True)

    copied = 0
    updater_xvd_dst: Path | None = None

    if source_path.is_file() and source_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(source_path, "r") as zf:
            members = [m for m in zf.infolist() if not m.is_dir()]
            total = max(1, len(members))
            for idx, m in enumerate(members, start=1):
                if cancel_check and cancel_check():
                    raise InterruptedError("OSU1 copy cancelled by user.")
                # Strip leading $SystemUpdate/ prefix so files land cleanly inside dest_dir
                rel_parts = [p for p in Path(m.filename).parts if p not in ("/", "\\")]
                if rel_parts and rel_parts[0].lower() == "$systemupdate":
                    rel_parts = rel_parts[1:]
                if not rel_parts:
                    continue
                out_file = dest_dir.joinpath(*rel_parts)
                out_file.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(m, "r") as src_f, open(out_file, "wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f, length=1024 * 1024)
                copied += 1
                if out_file.name.lower() == "updater.xvd":
                    updater_xvd_dst = out_file
                _prog(int(idx / total * 95), f"Extracting OSU1 ({idx}/{total}): {out_file.name}")
                _log(f"[OSU1] Extracted {out_file.name} -> {out_file}")
    else:
        # Directory source (either parent containing $SystemUpdate or $SystemUpdate itself)
        src_dir = source_path
        nested = src_dir / "$SystemUpdate"
        if nested.is_dir():
            src_dir = nested
        files = [p for p in src_dir.rglob("*") if p.is_file()]
        if not files:
            raise ValueError(f"No OSU1 files found inside {src_dir}")
        total = len(files)
        for idx, fpath in enumerate(files, start=1):
            if cancel_check and cancel_check():
                raise InterruptedError("OSU1 copy cancelled by user.")
            rel = fpath.relative_to(src_dir)
            out_file = dest_dir / rel
            out_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fpath, out_file)
            copied += 1
            if out_file.name.lower() == "updater.xvd":
                updater_xvd_dst = out_file
            _prog(int(idx / total * 95), f"Copying OSU1 ({idx}/{total}): {out_file.name}")
            _log(f"[OSU1] Copied {out_file.name} -> {out_file}")

    # For direct Xbox 'System Update' partition staging, ensure A/ and B/ directories exist & contain updater.xvd if found
    if target_mode == "system_update_partition":
        for slot in ("A", "B"):
            slot_dir = dest_dir / slot
            slot_dir.mkdir(exist_ok=True)
            if updater_xvd_dst is not None and updater_xvd_dst.exists():
                slot_updater = slot_dir / "updater.xvd"
                if not slot_updater.exists():
                    shutil.copy2(updater_xvd_dst, slot_updater)
                    _log(f"[OSU1] Staged updater.xvd -> {slot_updater}")

    _prog(100, f"OSU1 copy complete ({copied} files)")
    return copied


def copy_directory_resilient(
    src_dir: Path,
    dst_dir: Path,
    label: str,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[int, int, list[str]]:
    """Copy a folder tree (e.g. System Update or User Content) with bad-sector resilience."""
    def _log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    def _prog(pct: int, lbl: str) -> None:
        if progress_cb:
            progress_cb(pct, lbl)

    if not src_dir.is_dir():
        raise FileNotFoundError(f"Source folder not found: {src_dir}")
    dst_dir.mkdir(parents=True, exist_ok=True)

    _log(f"[COPY] Scanning '{label}' files in {src_dir}...")
    all_files: list[Path] = []
    skipped_errors: list[str] = []

    for root, dirs, files in os.walk(src_dir, onerror=lambda e: skipped_errors.append(str(e))):
        # Skip Windows system metadata folders
        dirs[:] = [d for d in dirs if d.lower() not in ("system volume information", "$recycle.bin")]
        for fn in files:
            all_files.append(Path(root) / fn)

    total = len(all_files)
    if total == 0:
        _log(f"[COPY] No files found inside {src_dir}.")
        _prog(100, f"{label}: 0 files")
        return 0, 0, skipped_errors

    copied = 0
    bytes_copied = 0
    for idx, src_file in enumerate(all_files, start=1):
        if cancel_check and cancel_check():
            raise InterruptedError(f"Copy of '{label}' cancelled by user.")
        rel = src_file.relative_to(src_dir)
        dst_file = dst_dir / rel
        try:
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            bytes_copied += src_file.stat().st_size
            copied += 1
        except OSError as exc:
            err_msg = f"{rel}: {exc}"
            skipped_errors.append(err_msg)
            _log(f"[SKIP] Unreadable file (possible bad sector): {err_msg}")
        if idx == total or idx % 5 == 0:
            pct = int(idx / total * 100)
            _prog(pct, f"Copying {label}: {idx:,}/{total:,} files ({bytes_copied / (1024 * 1024):.1f} MB)")

    _log(
        f"[DONE] Copied {copied:,}/{total:,} files ({bytes_copied / (1024 * 1024):.1f} MB) for '{label}' "
        f"({len(skipped_errors)} skipped)."
    )
    return copied, bytes_copied, skipped_errors
