"""Xbox Series X | S Internal NVMe SSD Raw Sector Backup, Clone & Verification Engine."""

from __future__ import annotations

import hashlib
import os
import struct
import subprocess
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Callable

from xbox_one_hdd import (
    GIB,
    GPT_SIGNATURE,
    MIB,
    PhysicalDiskInfo,
    _run_powershell,
    is_admin,
)

SFBX_MAGIC = b"SFBX"  # Xbox Boot File System (XBFS) magic header

CLONE_PRESETS: dict[str, tuple[str, int]] = {
    "raw_1gb": ("First 1 GiB — Mandatory XBFS / Raw Boot Partition (Recommended)", 1 * GIB),
    "raw_2gb": ("First 2 GiB — Extended Boot & Partition Header Safety Margin", 2 * GIB),
    "raw_100mb": ("First 100 MiB — Emergency XBFS Header Only (Severely Failing SSD)", 100 * MIB),
}

DEFAULT_CHUNK_BYTES = 1 * MIB
DEFAULT_SCAN_BYTES = 32 * MIB
CRITICAL_SFBX_REGION_BYTES = 32 * MIB


@dataclass
class SeriesSsdInspection:
    source_label: str
    total_size_bytes: int
    sector_size: int
    sfbx_offsets: list[int] = field(default_factory=list)
    gpt_found: bool = False
    gpt_offset: int = 0
    gpt_disk_guid: str = ""
    gpt_partition_count: int = 0
    read_errors: list[str] = field(default_factory=list)

    @property
    def is_valid_series_ssd(self) -> bool:
        return len(self.sfbx_offsets) > 0

    def summary_text(self) -> str:
        lines = [
            f"Source         : {self.source_label}",
            f"Reported Size  : {self.total_size_bytes / 1e9:.1f} GB ({self.total_size_bytes:,} bytes)  |  Sector: {self.sector_size} B",
        ]
        if self.sfbx_offsets:
            offs = ", ".join(f"0x{o:X}" for o in self.sfbx_offsets[:6])
            extra = f" (+{len(self.sfbx_offsets) - 6} more)" if len(self.sfbx_offsets) > 6 else ""
            lines.append(f"XBFS ('SFBX')  : DETECTED ({len(self.sfbx_offsets)} header hit(s) at {offs}{extra})")
        else:
            lines.append("XBFS ('SFBX')  : NOT FOUND in first 32 MiB — verify this is an Xbox Series X|S SSD!")

        if self.gpt_found:
            lines.append(
                f"GPT Header     : Found at 0x{self.gpt_offset:X}  |  Disk GUID: {self.gpt_disk_guid}  "
                f"|  Partitions: {self.gpt_partition_count}"
            )
        else:
            lines.append("GPT Header     : Not present at LBA 1 (normal for raw-only/uninitialized header or 4K layout)")

        if self.read_errors:
            lines.append(f"Read Warnings  : {len(self.read_errors)} read error(s) encountered during scan!")
            for err in self.read_errors[:4]:
                lines.append(f"  ! {err}")
        return "\n".join(lines)


@dataclass
class SectorCopyResult:
    ok: bool
    bytes_copied: int
    total_bytes: int
    sha256: str
    verified: bool
    verify_sha256: str
    bad_sector_offsets: list[int] = field(default_factory=list)
    sfbx_area_damaged: bool = False
    cancelled: bool = False
    warnings: list[str] = field(default_factory=list)


def check_replacement_ssd_compatibility(friendly_name: str) -> tuple[bool, str]:
    """Check whether a target NVMe drive name matches known Xbox Series X|S OEM drives (e.g., WD CH SN530)."""
    up = (friendly_name or "").upper()
    if "CH SN530" in up or "SN530" in up or "XA1" in up or "WDS100T1X" in up or "SDBPNPZ" in up:
        return True, f"Recognized Xbox Series X|S compatible OEM SSD family ({friendly_name})."
    return (
        False,
        f"'{friendly_name}' does not clearly match a WD CH SN530 / Seagate XA1 OEM Xbox drive. "
        "Note: Standard retail PC NVMe drives will generally NOT boot inside an Xbox Series X|S — "
        "double-check drive compatibility before reassembling the console.",
    )


def _guid_from_le(raw: bytes) -> str:
    return str(uuid.UUID(bytes_le=raw)).upper()


def inspect_series_ssd_stream(
    fh: BinaryIO,
    source_label: str,
    total_size_bytes: int,
    sector_size: int = 512,
    scan_bytes: int = DEFAULT_SCAN_BYTES,
) -> SeriesSsdInspection:
    """Scan the first region of an SSD or .img stream for Xbox Series X|S XBFS ('SFBX') & GPT metadata."""
    res = SeriesSsdInspection(
        source_label=source_label,
        total_size_bytes=total_size_bytes,
        sector_size=sector_size or 512,
    )

    to_scan = min(scan_bytes, total_size_bytes) if total_size_bytes > 0 else scan_bytes
    chunk_sz = 1 * MIB
    offset = 0
    first_64k = b""

    while offset < to_scan:
        want = min(chunk_sz, to_scan - offset)
        try:
            fh.seek(offset)
            data = fh.read(want)
        except OSError as exc:
            res.read_errors.append(f"Read error at 0x{offset:X}: {exc}")
            offset += want
            continue
        if not data:
            break
        if offset == 0:
            first_64k = data[:65536]

        # Scan for 'SFBX' at 512-byte aligned boundaries (fast and avoids random false positives)
        pos = 0
        while True:
            hit = data.find(SFBX_MAGIC, pos)
            if hit < 0:
                break
            abs_off = offset + hit
            if abs_off % 512 == 0:
                res.sfbx_offsets.append(abs_off)
            pos = hit + 4

        offset += len(data)
        if len(data) < want:
            break

    # Check standard GPT header at LBA 1 (512B or 4096B)
    for sec_off in (512, 4096):
        if len(first_64k) >= sec_off + 92 and first_64k[sec_off : sec_off + 8] == GPT_SIGNATURE:
            res.gpt_found = True
            res.gpt_offset = sec_off
            res.gpt_disk_guid = _guid_from_le(first_64k[sec_off + 56 : sec_off + 72])
            try:
                part_lba = struct.unpack_from("<Q", first_64k, sec_off + 72)[0]
                part_cnt = struct.unpack_from("<I", first_64k, sec_off + 80)[0]
                part_sz = struct.unpack_from("<I", first_64k, sec_off + 84)[0]
                table_off = part_lba * sec_off
                active = 0
                if part_sz >= 128 and table_off + part_sz <= len(first_64k):
                    max_check = min(part_cnt, (len(first_64k) - table_off) // part_sz)
                    for i in range(max_check):
                        entry = first_64k[table_off + i * part_sz : table_off + (i + 1) * part_sz]
                        if entry[:16] != b"\x00" * 16:
                            active += 1
                res.gpt_partition_count = active
            except Exception:
                pass
            break

    return res


def inspect_physical_series_ssd(disk: PhysicalDiskInfo) -> SeriesSsdInspection:
    """Read-only inspection of a Windows PhysicalDrive for Xbox Series X|S 'SFBX' boot headers."""
    if not is_admin():
        raise PermissionError("Administrator privileges are required to inspect raw physical SSD sectors.")
    raw_path = rf"\\.\PhysicalDrive{disk.number}"
    with open(raw_path, "rb", buffering=0) as fh:
        return inspect_series_ssd_stream(
            fh,
            source_label=f"Disk {disk.number} — {disk.friendly_name}",
            total_size_bytes=disk.size_bytes,
            sector_size=disk.logical_sector_size or 512,
        )


def inspect_series_image_file(img_path: Path) -> SeriesSsdInspection:
    """Inspect a saved Series X|S raw backup .img file (no Admin required)."""
    sz = img_path.stat().st_size
    with open(img_path, "rb") as fh:
        return inspect_series_ssd_stream(
            fh,
            source_label=img_path.name,
            total_size_bytes=sz,
            sector_size=512,
        )


def _read_resilient_chunk(
    src_fh: BinaryIO,
    offset: int,
    length: int,
    sector_size: int,
    bad_sector_offsets: list[int],
    log_cb: Callable[[str], None] | None = None,
    max_retries: int = 2,
) -> bytes:
    """Read a chunk; on I/O error, drop down to sector-by-sector recovery and zero-fill unreadable sectors."""
    try:
        src_fh.seek(offset)
        buf = src_fh.read(length)
        if len(buf) == length:
            return buf
        if len(buf) == 0:
            raise OSError(f"Unexpected EOF at 0x{offset:X}")
        # Partial read: fall through to sector-by-sector for remaining tail
        out = bytearray(buf)
        cur = offset + len(buf)
        rem = length - len(buf)
    except OSError as exc:
        if log_cb:
            log_cb(f"[RECOVERY] Read error at 0x{offset:X} ({exc}) — dropping to {sector_size}B sector retries...")
        out = bytearray()
        cur = offset
        rem = length

    step = max(512, sector_size)
    while rem > 0:
        want = min(step, rem)
        sector_data: bytes | None = None
        for _attempt in range(max_retries):
            try:
                src_fh.seek(cur)
                piece = src_fh.read(want)
                if len(piece) == want:
                    sector_data = piece
                    break
            except OSError:
                continue
        if sector_data is None:
            bad_sector_offsets.append(cur)
            if log_cb and len(bad_sector_offsets) <= 32:
                log_cb(f"[BAD SECTOR] Unreadable sector at offset 0x{cur:X} (LBA {cur // step}) — zero-filled")
            elif log_cb and len(bad_sector_offsets) == 33:
                log_cb("[BAD SECTOR] More than 32 bad sectors logged — suppressing individual sector lines...")
            out.extend(b"\x00" * want)
        else:
            out.extend(sector_data)
        cur += want
        rem -= want

    return bytes(out)


def verify_raw_sectors_stream(
    fh: BinaryIO,
    total_bytes: int,
    expected_sha256: str,
    chunk_bytes: int = DEFAULT_CHUNK_BYTES,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[bool, str]:
    """Read back total_bytes from stream offset 0 and compare SHA-256 against expected_sha256."""
    h = hashlib.sha256()
    done = 0
    fh.seek(0)
    while done < total_bytes:
        if cancel_event is not None and cancel_event.is_set():
            return False, ""
        want = min(chunk_bytes, total_bytes - done)
        buf = fh.read(want)
        if not buf:
            break
        h.update(buf)
        done += len(buf)
        if progress_cb:
            progress_cb(done, total_bytes, f"Verifying target ({done // MIB} / {total_bytes // MIB} MiB)...")
    actual = h.hexdigest().upper()
    return (done == total_bytes and actual == expected_sha256.upper()), actual


def copy_raw_sectors_stream(
    src_fh: BinaryIO,
    dst_fh: BinaryIO,
    total_bytes: int,
    sector_size: int = 512,
    chunk_bytes: int = DEFAULT_CHUNK_BYTES,
    verify_after: bool = True,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SectorCopyResult:
    """Copy exact raw sector range [0 .. total_bytes) with bad-sector resilience and optional SHA-256 read-back."""
    if total_bytes <= 0 or total_bytes % max(512, sector_size) != 0:
        raise ValueError(f"total_bytes ({total_bytes}) must be a positive multiple of sector_size ({sector_size}).")

    hasher = hashlib.sha256()
    bad_offsets: list[int] = []
    warnings: list[str] = []
    done = 0

    dst_fh.seek(0)
    while done < total_bytes:
        if cancel_event is not None and cancel_event.is_set():
            return SectorCopyResult(
                ok=False,
                bytes_copied=done,
                total_bytes=total_bytes,
                sha256=hasher.hexdigest().upper(),
                verified=False,
                verify_sha256="",
                bad_sector_offsets=bad_offsets,
                sfbx_area_damaged=any(o < CRITICAL_SFBX_REGION_BYTES for o in bad_offsets),
                cancelled=True,
                warnings=["Operation cancelled by user."],
            )
        want = min(chunk_bytes, total_bytes - done)
        data = _read_resilient_chunk(
            src_fh,
            offset=done,
            length=want,
            sector_size=sector_size,
            bad_sector_offsets=bad_offsets,
            log_cb=log_cb,
        )
        dst_fh.write(data)
        hasher.update(data)
        done += len(data)
        if progress_cb:
            progress_cb(done, total_bytes, f"Copying raw sectors ({done // MIB} / {total_bytes // MIB} MiB)...")

    dst_fh.flush()
    try:
        os.fsync(dst_fh.fileno())
    except Exception:
        pass

    src_sha = hasher.hexdigest().upper()
    sfbx_damaged = any(o < CRITICAL_SFBX_REGION_BYTES for o in bad_offsets)
    if bad_offsets:
        warnings.append(
            f"{len(bad_offsets)} unreadable sector(s) were zero-filled during copy."
        )
    if sfbx_damaged:
        warnings.append(
            "CRITICAL: One or more bad sectors occurred inside the first 32 MiB ('SFBX' boot/security area). "
            "The console may fail to boot if security metadata was damaged."
        )

    verified = False
    verify_sha = ""
    if verify_after:
        if log_cb:
            log_cb(f"[VERIFY] Reading back {total_bytes // MIB} MiB from target to verify SHA-256...")
        verified, verify_sha = verify_raw_sectors_stream(
            dst_fh,
            total_bytes=total_bytes,
            expected_sha256=src_sha,
            chunk_bytes=chunk_bytes,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        if not verified:
            warnings.append(f"SHA-256 mismatch! Source={src_sha} vs Target={verify_sha}")

    ok = (done == total_bytes) and (verified if verify_after else True)
    return SectorCopyResult(
        ok=ok,
        bytes_copied=done,
        total_bytes=total_bytes,
        sha256=src_sha,
        verified=verified,
        verify_sha256=verify_sha,
        bad_sector_offsets=bad_offsets,
        sfbx_area_damaged=sfbx_damaged,
        cancelled=False,
        warnings=warnings,
    )


def _run_diskpart(commands: str, timeout: int = 45) -> str:
    proc = subprocess.run(
        ["diskpart"],
        input=commands,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"diskpart exited with code {proc.returncode}").strip()
        raise RuntimeError(err)
    return proc.stdout.strip()


def _prepare_target_disk_for_raw_write(disk_number: int, log_cb: Callable[[str], None] | None = None) -> None:
    """Clear mounted Windows volumes and take target disk offline via diskpart so raw writes succeed cleanly."""
    if log_cb:
        log_cb(f"[LOCK] Taking Disk {disk_number} offline via diskpart to release Windows volume locks...")
    script = (
        f"select disk {disk_number}\n"
        "online disk noerr\n"
        "attributes disk clear readonly noerr\n"
        "clean\n"
        "offline disk\n"
        "exit\n"
    )
    try:
        _run_diskpart(script, timeout=45)
    except Exception:
        # Fallback to PowerShell Set-Disk if diskpart encountered an issue
        ps = f"""
$ErrorActionPreference = 'Stop'
Set-Disk -Number {disk_number} -IsOffline $false -ErrorAction SilentlyContinue
Set-Disk -Number {disk_number} -IsReadOnly $false -ErrorAction SilentlyContinue
Clear-Disk -Number {disk_number} -RemoveData -RemoveOEM -Confirm:$false -ErrorAction SilentlyContinue
Set-Disk -Number {disk_number} -IsOffline $true
"""
        _run_powershell(ps, timeout=60)


def _bring_disk_online_safe(disk_number: int) -> None:
    try:
        _run_diskpart(f"select disk {disk_number}\nonline disk noerr\nexit\n", timeout=30)
    except Exception:
        try:
            _run_powershell(f"Set-Disk -Number {disk_number} -IsOffline $false", timeout=30)
        except Exception:
            pass


def backup_series_ssd_to_image(
    src_disk: PhysicalDiskInfo,
    out_img_path: Path,
    total_bytes: int,
    verify_after: bool = True,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SectorCopyResult:
    """Safely back up the first total_bytes of a source Series X|S SSD to a local .img file (read-only on source)."""
    if not is_admin():
        raise PermissionError("Administrator privileges are required to read raw sectors from a physical SSD.")
    if src_disk.size_bytes and total_bytes > src_disk.size_bytes:
        raise ValueError(
            f"Requested backup size ({total_bytes // MIB} MiB) exceeds source disk size ({src_disk.size_bytes // MIB} MiB)."
        )
    if log_cb:
        log_cb(f"[BACKUP] Reading {total_bytes // MIB} MiB from Disk {src_disk.number} ({src_disk.friendly_name}) -> {out_img_path}")
    raw_src = rf"\\.\PhysicalDrive{src_disk.number}"
    out_img_path.parent.mkdir(parents=True, exist_ok=True)
    with open(raw_src, "rb", buffering=0) as sfh, open(out_img_path, "w+b") as dfh:
        return copy_raw_sectors_stream(
            sfh,
            dfh,
            total_bytes=total_bytes,
            sector_size=src_disk.logical_sector_size or 512,
            verify_after=verify_after,
            log_cb=log_cb,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )


def clone_series_ssd_drive_to_drive(
    src_disk: PhysicalDiskInfo,
    dst_disk: PhysicalDiskInfo,
    total_bytes: int,
    verify_after: bool = True,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SectorCopyResult:
    """Clone raw boot sectors directly from bad Xbox Series X|S SSD to replacement SSD with strict safety locks."""
    if not is_admin():
        raise PermissionError("Administrator privileges are required to clone raw physical SSD sectors.")
    if dst_disk.is_protected_os_disk:
        raise PermissionError(
            f"SAFETY BLOCK: Target Disk {dst_disk.number} ({dst_disk.friendly_name}) is a Windows System/Boot drive!"
        )
    if src_disk.number == dst_disk.number:
        raise ValueError("SAFETY BLOCK: Source and Target drives cannot be the same disk!")
    if src_disk.size_bytes and total_bytes > src_disk.size_bytes:
        raise ValueError("Requested clone size exceeds source drive capacity.")
    if dst_disk.size_bytes and total_bytes > dst_disk.size_bytes:
        raise ValueError("Requested clone size exceeds target drive capacity.")

    if log_cb:
        log_cb(
            f"[CLONE] Source: Disk {src_disk.number} ({src_disk.friendly_name})  ->  "
            f"Target: Disk {dst_disk.number} ({dst_disk.friendly_name})  [{total_bytes // MIB} MiB]"
        )

    _prepare_target_disk_for_raw_write(dst_disk.number, log_cb=log_cb)
    raw_src = rf"\\.\PhysicalDrive{src_disk.number}"
    raw_dst = rf"\\.\PhysicalDrive{dst_disk.number}"
    try:
        with open(raw_src, "rb", buffering=0) as sfh, open(raw_dst, "r+b", buffering=0) as dfh:
            return copy_raw_sectors_stream(
                sfh,
                dfh,
                total_bytes=total_bytes,
                sector_size=max(src_disk.logical_sector_size or 512, dst_disk.logical_sector_size or 512),
                verify_after=verify_after,
                log_cb=log_cb,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )
    finally:
        _bring_disk_online_safe(dst_disk.number)


def restore_image_to_series_ssd(
    img_path: Path,
    dst_disk: PhysicalDiskInfo,
    verify_after: bool = True,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SectorCopyResult:
    """Write a saved Series X|S raw backup .img file to a replacement SSD with safety locks and verification."""
    if not is_admin():
        raise PermissionError("Administrator privileges are required to write raw sectors to a physical SSD.")
    if dst_disk.is_protected_os_disk:
        raise PermissionError(
            f"SAFETY BLOCK: Target Disk {dst_disk.number} ({dst_disk.friendly_name}) is a Windows System/Boot drive!"
        )
    if not img_path.is_file():
        raise FileNotFoundError(f"Backup image not found: {img_path}")
    img_size = img_path.stat().st_size
    sector_size = dst_disk.logical_sector_size or 512
    if img_size <= 0 or img_size % sector_size != 0:
        raise ValueError(f"Image size ({img_size:,} bytes) is not a valid multiple of {sector_size}-byte sectors.")
    if dst_disk.size_bytes and img_size > dst_disk.size_bytes:
        raise ValueError("Image file is larger than the selected target replacement SSD.")

    if log_cb:
        log_cb(
            f"[RESTORE] Image: {img_path.name} ({img_size // MIB} MiB)  ->  "
            f"Target: Disk {dst_disk.number} ({dst_disk.friendly_name})"
        )

    _prepare_target_disk_for_raw_write(dst_disk.number, log_cb=log_cb)
    raw_dst = rf"\\.\PhysicalDrive{dst_disk.number}"
    try:
        with open(img_path, "rb") as sfh, open(raw_dst, "r+b", buffering=0) as dfh:
            return copy_raw_sectors_stream(
                sfh,
                dfh,
                total_bytes=img_size,
                sector_size=sector_size,
                verify_after=verify_after,
                log_cb=log_cb,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )
    finally:
        _bring_disk_online_safe(dst_disk.number)


def create_synthetic_series_ssd_image(path: Path, size_bytes: int = 4 * MIB, include_sfbx: bool = True) -> None:
    """Create a small synthetic Series X|S SSD test image with SFBX + GPT headers (for automated unit tests)."""
    buf = bytearray(size_bytes)
    if include_sfbx and size_bytes >= 0x10000 + 512:
        # Place authentic 'SFBX' magic at LBA 6 (0x6000) and secondary 0x10000
        buf[0x6000 : 0x6004] = SFBX_MAGIC
        buf[0x10000 : 0x10004] = SFBX_MAGIC
        buf[0x6010 : 0x6030] = b"XBOX_SERIES_SYNTHETIC_BOOT_TEST!"
    if size_bytes >= 4096:
        buf[512:520] = GPT_SIGNATURE
        buf[512 + 56 : 512 + 72] = uuid.UUID("11223344-5566-7788-99AA-BBCCDDEEFF00").bytes_le
        struct.pack_into("<QII", buf, 512 + 72, 2, 128, 128)
        # Write 1 dummy partition entry at LBA 2 (offset 1024)
        buf[1024 : 1040] = uuid.UUID("EBD0A0A2-B9E5-4433-87C0-68B6B72699C7").bytes_le
    path.write_bytes(bytes(buf))
