"""PS5 QA Extended Storage USB Drive Flasher (bmap-aware ZIP/.img) & Companion exFAT USB Root Prep."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import os
import struct
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Callable

from xbox_one_hdd import (
    GIB,
    MIB,
    PhysicalDiskInfo,
    _get_kernel32,
    get_volume_filesystem,
    is_admin,
    list_physical_disks,
)
from xbox_series_ssd import (
    _bring_disk_online_safe,
    _prepare_target_disk_for_raw_write,
)

DEFAULT_STREAM_CHUNK = 4 * MIB
SKIP_STREAM_CHUNK = 16 * MIB
PS5_EXTENDED_MIN_BYTES = 250 * 1_000_000_000  # Sony PS5 enforces >= 250 GB for USB Extended Storage


@dataclass(frozen=True)
class BmapRange:
    start_block: int
    end_block: int  # inclusive
    checksum: str   # hex digest from bmap (empty if absent)

    @property
    def block_count(self) -> int:
        return self.end_block - self.start_block + 1


@dataclass
class QaImageInfo:
    source_path: Path
    is_zip: bool
    img_member_name: str
    image_size_bytes: int
    compressed_size_bytes: int
    has_bmap: bool
    bmap_source: str = ""
    block_size: int = 4096
    blocks_count: int = 0
    mapped_blocks_count: int = 0
    checksum_type: str = "sha256"
    ranges: list[BmapRange] = field(default_factory=list)

    @property
    def mapped_bytes(self) -> int:
        if self.has_bmap and self.ranges:
            return sum(r.block_count * self.block_size for r in self.ranges)
        return self.image_size_bytes

    @property
    def size_gb_decimal(self) -> float:
        return self.image_size_bytes / 1_000_000_000

    @property
    def size_gib(self) -> float:
        return self.image_size_bytes / GIB

    def summary_text(self) -> str:
        lines = [
            f"Image File     : {self.source_path.name}"
            + (f"  ->  {self.img_member_name}" if self.is_zip else ""),
            f"Required Drive : >= {self.size_gb_decimal:.2f} GB ({self.size_gib:.2f} GiB / {self.image_size_bytes:,} bytes)",
        ]
        if self.has_bmap and self.ranges:
            pct = (self.mapped_bytes / max(1, self.image_size_bytes)) * 100.0
            lines.append(
                f"Block Map      : DETECTED ({self.bmap_source}) — {len(self.ranges)} mapped ranges, "
                f"{self.mapped_bytes / MIB:.1f} MiB written ({pct:.2f}% of disk), {self.checksum_type.upper()} verified"
            )
        else:
            lines.append(
                f"Block Map      : None (full raw write of {self.image_size_bytes / MIB:.1f} MiB + SHA-256 verification)"
            )
        return "\n".join(lines)


@dataclass
class QaFlashResult:
    ok: bool
    bytes_written: int
    total_write_bytes: int
    ranges_written: int
    ranges_verified: int
    verified: bool
    elapsed_seconds: float
    cancelled: bool = False
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class UsbVolumeInfo:
    drive_letter: str
    root_path: str
    label: str
    filesystem: str
    total_bytes: int
    free_bytes: int
    drive_type: int  # 2 = Removable, 3 = Fixed (USB SSD/HDD)

    @property
    def is_exfat(self) -> bool:
        return self.filesystem.upper() == "EXFAT"

    @property
    def is_ps5_compatible_fs(self) -> bool:
        return self.filesystem.upper() in ("EXFAT", "FAT32")

    def display_label(self) -> str:
        kind = "Removable USB" if self.drive_type == 2 else "External Fixed"
        lbl = self.label or "Untitled"
        fs = self.filesystem or "RAW"
        gb = self.total_bytes / 1_000_000_000 if self.total_bytes else 0.0
        return f"{self.drive_letter}:\\ — {lbl} ({gb:.1f} GB, {fs}, {kind})"


@dataclass
class UsbRootDeployResult:
    ok: bool
    target_root: str
    filesystem: str
    dirs_created: int
    files_copied: int
    bytes_copied: int
    entries: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# =============================================================================
# BMAP PARSER & QA IMAGE INSPECTOR
# =============================================================================
def parse_bmap_xml(xml_bytes: bytes) -> tuple[int, int, int, int, str, list[BmapRange]]:
    """Parse a bmap-tools v1.x/v2.0 XML block map.

    Returns (image_size, block_size, blocks_count, mapped_blocks_count, checksum_type, ranges).
    """
    root = ET.fromstring(xml_bytes)

    def _int_tag(name: str, default: int = 0) -> int:
        el = root.find(name)
        if el is None or not (el.text or "").strip():
            return default
        return int(el.text.strip())

    img_size = _int_tag("ImageSize", 0)
    block_size = _int_tag("BlockSize", 4096)
    blocks_count = _int_tag("BlocksCount", 0)
    mapped_count = _int_tag("MappedBlocksCount", 0)
    csum_el = root.find("ChecksumType")
    csum_type = (csum_el.text.strip().lower() if (csum_el is not None and csum_el.text) else "sha256")

    ranges: list[BmapRange] = []
    bm = root.find("BlockMap")
    if bm is not None:
        for rel in bm.findall("Range"):
            raw = (rel.text or "").strip()
            if not raw:
                continue
            if "-" in raw:
                a_s, b_s = raw.split("-", 1)
                start_b, end_b = int(a_s.strip()), int(b_s.strip())
            else:
                start_b = end_b = int(raw)
            if end_b < start_b:
                raise ValueError(f"Invalid bmap range: {raw}")
            chksum = (rel.attrib.get("chksum") or rel.attrib.get("sha1") or "").strip().lower()
            ranges.append(BmapRange(start_block=start_b, end_block=end_b, checksum=chksum))

    ranges.sort(key=lambda r: r.start_block)
    if mapped_count <= 0:
        mapped_count = sum(r.block_count for r in ranges)
    return img_size, block_size, blocks_count, mapped_count, csum_type, ranges


def inspect_qa_image(path: Path) -> QaImageInfo:
    """Inspect a PS5 QA .zip (with optional .meta/image.bmap) or raw .img file without extracting it."""
    if not path.is_file():
        raise FileNotFoundError(f"QA image file not found: {path}")

    low = path.name.lower()
    if low.endswith(".zip") or zipfile.is_zipfile(path):
        with zipfile.ZipFile(path, "r") as zf:
            file_infos = [i for i in zf.infolist() if not i.is_dir()]
            if not file_infos:
                raise ValueError(f"{path.name} is an empty ZIP archive.")

            bmap_info = None
            for i in file_infos:
                if i.filename.lower().endswith(".bmap"):
                    bmap_info = i
                    break

            # Largest non-bmap file is the raw disk image
            img_candidates = [i for i in file_infos if i is not bmap_info]
            if not img_candidates:
                raise ValueError(f"No disk image found inside {path.name}.")
            img_info = max(img_candidates, key=lambda i: i.file_size)

            if bmap_info is not None:
                b_size, blk_sz, blk_cnt, map_cnt, csum_t, ranges = parse_bmap_xml(zf.read(bmap_info))
                final_size = b_size if b_size > 0 else img_info.file_size
                return QaImageInfo(
                    source_path=path,
                    is_zip=True,
                    img_member_name=img_info.filename,
                    image_size_bytes=final_size,
                    compressed_size_bytes=img_info.compress_size,
                    has_bmap=True,
                    bmap_source=bmap_info.filename,
                    block_size=blk_sz,
                    blocks_count=blk_cnt,
                    mapped_blocks_count=map_cnt,
                    checksum_type=csum_t,
                    ranges=ranges,
                )

            return QaImageInfo(
                source_path=path,
                is_zip=True,
                img_member_name=img_info.filename,
                image_size_bytes=img_info.file_size,
                compressed_size_bytes=img_info.compress_size,
                has_bmap=False,
            )

    # Raw .img / .bin file (check for optional sidecar .bmap)
    img_size = path.stat().st_size
    sidecar_candidates = [
        path.with_suffix(path.suffix + ".bmap"),
        path.with_suffix(".bmap"),
    ]
    for sc in sidecar_candidates:
        if sc.is_file():
            b_size, blk_sz, blk_cnt, map_cnt, csum_t, ranges = parse_bmap_xml(sc.read_bytes())
            return QaImageInfo(
                source_path=path,
                is_zip=False,
                img_member_name=path.name,
                image_size_bytes=b_size if b_size > 0 else img_size,
                compressed_size_bytes=img_size,
                has_bmap=True,
                bmap_source=sc.name,
                block_size=blk_sz,
                blocks_count=blk_cnt,
                mapped_blocks_count=map_cnt,
                checksum_type=csum_t,
                ranges=ranges,
            )

    return QaImageInfo(
        source_path=path,
        is_zip=False,
        img_member_name=path.name,
        image_size_bytes=img_size,
        compressed_size_bytes=img_size,
        has_bmap=False,
    )


# =============================================================================
# BMAP-AWARE STREAMING FLASHER & PER-RANGE SHA-256 VERIFIER
# =============================================================================
def _read_exact(fh: BinaryIO, n: int) -> bytes:
    """Read exactly n bytes from a stream (handling short reads from ZipExtFile cleanly)."""
    if n <= 0:
        return b""
    buf = bytearray()
    rem = n
    while rem > 0:
        chunk = fh.read(rem)
        if not chunk:
            break
        buf.extend(chunk)
        rem -= len(chunk)
    return bytes(buf)


def _skip_forward(
    src_fh: BinaryIO,
    n_bytes: int,
    can_seek: bool,
    cancel_event: threading.Event | None = None,
    tick_cb: Callable[[int], None] | None = None,
) -> int:
    """Advance src_fh forward by n_bytes (fast seek on raw files, 16 MiB drain on ZIP streams)."""
    if n_bytes <= 0:
        return 0
    if can_seek:
        src_fh.seek(n_bytes, os.SEEK_CUR)
        if tick_cb:
            tick_cb(n_bytes)
        return n_bytes

    skipped = 0
    while skipped < n_bytes:
        if cancel_event and cancel_event.is_set():
            return skipped
        want = min(SKIP_STREAM_CHUNK, n_bytes - skipped)
        chunk = src_fh.read(want)
        if not chunk:
            break
        got = len(chunk)
        skipped += got
        if tick_cb:
            tick_cb(got)
    return skipped


def _make_hasher(checksum_type: str):
    ctype = (checksum_type or "sha256").lower().replace("-", "")
    if ctype == "sha1":
        return hashlib.sha1()
    if ctype == "sha512":
        return hashlib.sha512()
    return hashlib.sha256()


def flash_qa_image_to_stream(
    info: QaImageInfo,
    dst_fh: BinaryIO,
    verify_after: bool = True,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> QaFlashResult:
    """Flash a PS5 QA .zip or .img to a writable seekable target stream (disk or test file) with SHA-256 verification."""
    t0 = time.monotonic()
    warnings: list[str] = []

    def _run_with_source(src_fh: BinaryIO, src_seekable: bool) -> QaFlashResult:
        if info.has_bmap and info.ranges:
            total_mapped = info.mapped_bytes
            total_img = max(1, info.image_size_bytes)
            blk_sz = info.block_size
            ranges = info.ranges
            total_ranges = len(ranges)

            src_pos = 0
            written_total = 0
            recorded_hashes: list[tuple[BmapRange, str]] = []

            if log_cb:
                log_cb(
                    f"[WRITE] Bmap mode: {total_ranges} mapped ranges ({total_mapped / MIB:.1f} MiB of "
                    f"{info.image_size_bytes / GIB:.2f} GiB) — streaming directly with zero temp files..."
                )

            for idx, rng in enumerate(ranges, start=1):
                if cancel_event and cancel_event.is_set():
                    return QaFlashResult(False, written_total, total_mapped, idx - 1, 0, False, time.monotonic() - t0, cancelled=True)

                start_off = rng.start_block * blk_sz
                length = rng.block_count * blk_sz
                if start_off < src_pos:
                    raise ValueError(f"Overlapping bmap range at block {rng.start_block}")

                gap = start_off - src_pos
                if gap > 0:
                    def _on_skip(delta: int) -> None:
                        nonlocal src_pos
                        src_pos += delta
                        if progress_cb:
                            # Combine scan & write progress cleanly (scan reaches 100% across full 256 GB stream)
                            pct_str = (
                                f"Scanning & Writing Range {idx}/{total_ranges}  |  "
                                f"{written_total / MIB:.1f}/{total_mapped / MIB:.1f} MiB written  "
                                f"({src_pos / GIB:.1f}/{total_img / GIB:.1f} GiB scanned)"
                            )
                            progress_cb(src_pos, total_img, pct_str)

                    skipped = _skip_forward(src_fh, gap, can_seek=src_seekable, cancel_event=cancel_event, tick_cb=_on_skip)
                    if cancel_event and cancel_event.is_set():
                        return QaFlashResult(False, written_total, total_mapped, idx - 1, 0, False, time.monotonic() - t0, cancelled=True)
                    if skipped != gap:
                        raise EOFError(f"Unexpected EOF while skipping to offset 0x{start_off:X} (got {skipped:,}/{gap:,} B).")

                dst_fh.seek(start_off)
                h = _make_hasher(info.checksum_type)
                rem = length
                while rem > 0:
                    if cancel_event and cancel_event.is_set():
                        return QaFlashResult(False, written_total, total_mapped, idx - 1, 0, False, time.monotonic() - t0, cancelled=True)
                    want = min(DEFAULT_STREAM_CHUNK, rem)
                    chunk = _read_exact(src_fh, want)
                    if len(chunk) != want:
                        raise EOFError(
                            f"Unexpected EOF in range {idx}/{total_ranges} at offset 0x{src_pos:X} "
                            f"(expected {want:,} B, got {len(chunk):,} B)."
                        )
                    h.update(chunk)
                    dst_fh.write(chunk)
                    src_pos += len(chunk)
                    written_total += len(chunk)
                    rem -= len(chunk)
                    if progress_cb:
                        progress_cb(
                            src_pos,
                            total_img,
                            f"Writing Range {idx}/{total_ranges}  |  "
                            f"{written_total / MIB:.1f}/{total_mapped / MIB:.1f} MiB written  "
                            f"({src_pos / GIB:.1f}/{total_img / GIB:.1f} GiB scanned)",
                        )

                digest = h.hexdigest().lower()
                if rng.checksum and digest != rng.checksum:
                    raise RuntimeError(
                        f"Source checksum mismatch in bmap range {idx} (blocks {rng.start_block}-{rng.end_block}): "
                        f"expected {rng.checksum[:16]}..., got {digest[:16]}... — source .zip may be corrupt!"
                    )
                recorded_hashes.append((rng, rng.checksum or digest))

            dst_fh.flush()
            try:
                os.fsync(dst_fh.fileno())
            except OSError:
                pass

            if log_cb:
                log_cb(f"[WRITE] Finished writing all {total_ranges} mapped ranges ({written_total / MIB:.1f} MiB).")

            if not verify_after:
                return QaFlashResult(
                    ok=True,
                    bytes_written=written_total,
                    total_write_bytes=total_mapped,
                    ranges_written=total_ranges,
                    ranges_verified=0,
                    verified=False,
                    elapsed_seconds=time.monotonic() - t0,
                    warnings=warnings,
                )

            # Fast random-seek read-back SHA-256 verification of EVERY mapped range!
            if log_cb:
                log_cb(f"[VERIFY] Reading back & verifying {info.checksum_type.upper()} on all {total_ranges} ranges...")
            ver_done = 0
            ranges_ok = 0
            for idx, (rng, expected_hash) in enumerate(recorded_hashes, start=1):
                if cancel_event and cancel_event.is_set():
                    return QaFlashResult(False, written_total, total_mapped, total_ranges, ranges_ok, False, time.monotonic() - t0, cancelled=True)
                start_off = rng.start_block * blk_sz
                length = rng.block_count * blk_sz
                dst_fh.seek(start_off)
                vh = _make_hasher(info.checksum_type)
                rem = length
                while rem > 0:
                    want = min(DEFAULT_STREAM_CHUNK, rem)
                    chunk = _read_exact(dst_fh, want)
                    if len(chunk) != want:
                        raise RuntimeError(
                            f"Verification read failed in range {idx}/{total_ranges} at offset 0x{start_off:X}."
                        )
                    vh.update(chunk)
                    ver_done += len(chunk)
                    rem -= len(chunk)
                    if progress_cb:
                        progress_cb(
                            ver_done,
                            total_mapped,
                            f"Verifying Range {idx}/{total_ranges} ({ver_done / MIB:.1f}/{total_mapped / MIB:.1f} MiB)...",
                        )
                got_hash = vh.hexdigest().lower()
                if got_hash != expected_hash:
                    raise RuntimeError(
                        f"READ-BACK VERIFICATION FAILED on range {idx} (blocks {rng.start_block}-{rng.end_block}): "
                        f"expected {expected_hash[:16]}..., read {got_hash[:16]}... — target USB drive may have bad sectors!"
                    )
                ranges_ok += 1

            elapsed = time.monotonic() - t0
            if log_cb:
                log_cb(f"[VERIFY] ALL {ranges_ok}/{total_ranges} RANGES PASSED {info.checksum_type.upper()} VERIFICATION ({elapsed:.1f}s)!")
            return QaFlashResult(
                ok=True,
                bytes_written=written_total,
                total_write_bytes=total_mapped,
                ranges_written=total_ranges,
                ranges_verified=ranges_ok,
                verified=True,
                elapsed_seconds=elapsed,
                warnings=warnings,
            )

        # Fallback: non-bmap full linear write + SHA-256 verification
        total_bytes = info.image_size_bytes
        if log_cb:
            log_cb(f"[WRITE] Linear raw write mode ({total_bytes / MIB:.1f} MiB)...")
        dst_fh.seek(0)
        h_src = hashlib.sha256()
        done = 0
        while done < total_bytes:
            if cancel_event and cancel_event.is_set():
                return QaFlashResult(False, done, total_bytes, 0, 0, False, time.monotonic() - t0, cancelled=True)
            want = min(DEFAULT_STREAM_CHUNK, total_bytes - done)
            chunk = _read_exact(src_fh, want)
            if not chunk:
                break
            h_src.update(chunk)
            dst_fh.write(chunk)
            done += len(chunk)
            if progress_cb:
                progress_cb(done, total_bytes, f"Writing raw image ({done / MIB:.1f}/{total_bytes / MIB:.1f} MiB)...")
        dst_fh.flush()
        try:
            os.fsync(dst_fh.fileno())
        except OSError:
            pass
        if done != total_bytes:
            raise EOFError(f"Short read on raw image: wrote {done:,}/{total_bytes:,} bytes.")

        verified = False
        if verify_after:
            if log_cb:
                log_cb("[VERIFY] Verifying full SHA-256 read-back...")
            dst_fh.seek(0)
            h_dst = hashlib.sha256()
            vdone = 0
            while vdone < total_bytes:
                if cancel_event and cancel_event.is_set():
                    return QaFlashResult(False, done, total_bytes, 1, 0, False, time.monotonic() - t0, cancelled=True)
                want = min(DEFAULT_STREAM_CHUNK, total_bytes - vdone)
                chunk = _read_exact(dst_fh, want)
                if len(chunk) != want:
                    raise RuntimeError("Read-back verification hit premature EOF.")
                h_dst.update(chunk)
                vdone += len(chunk)
                if progress_cb:
                    progress_cb(vdone, total_bytes, f"Verifying SHA-256 ({vdone / MIB:.1f}/{total_bytes / MIB:.1f} MiB)...")
            if h_dst.hexdigest() != h_src.hexdigest():
                raise RuntimeError("Full SHA-256 read-back mismatch — target USB drive may be faulty!")
            verified = True
            if log_cb:
                log_cb(f"[VERIFY] SHA-256 MATCH: {h_dst.hexdigest().upper()}")

        return QaFlashResult(
            ok=True,
            bytes_written=done,
            total_write_bytes=total_bytes,
            ranges_written=1,
            ranges_verified=1 if verified else 0,
            verified=verified,
            elapsed_seconds=time.monotonic() - t0,
            warnings=warnings,
        )

    if info.is_zip:
        with zipfile.ZipFile(info.source_path, "r") as zf:
            with zf.open(info.img_member_name, "r") as zfh:
                return _run_with_source(zfh, src_seekable=False)
    else:
        with open(info.source_path, "rb") as sfh:
            return _run_with_source(sfh, src_seekable=True)


def flash_qa_image_to_disk(
    info: QaImageInfo,
    dst_disk: PhysicalDiskInfo,
    verify_after: bool = True,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> QaFlashResult:
    """Safely flash a PS5 QA .zip/.img directly to a physical USB drive/SSD with strict safety locks."""
    if not is_admin():
        raise PermissionError("Administrator privileges are required to write raw sectors to a physical USB drive.")
    if dst_disk.is_protected_os_disk:
        raise PermissionError(
            f"SAFETY BLOCK: Target Disk {dst_disk.number} ({dst_disk.friendly_name}) is a Windows System/Boot drive!"
        )
    if dst_disk.size_bytes and dst_disk.size_bytes < info.image_size_bytes:
        raise ValueError(
            f"Target Disk {dst_disk.number} ({dst_disk.size_gb_decimal:.2f} GB / {dst_disk.size_bytes:,} bytes) is smaller "
            f"than the required PS5 QA image ({info.size_gb_decimal:.2f} GB / {info.image_size_bytes:,} bytes).\n\n"
            "Because PS5 Extended Storage requires >= 250 GB and encrypts filesystem metadata through the end of the image, "
            "use a 256 GB+ USB 3.0 SSD/HDD (e.g., 256 GB SATA/NVMe SSD in a USB enclosure, 500 GB, or 1 TB drive)."
        )

    if log_cb:
        log_cb(
            f"[FLASH] Source: {info.source_path.name} ({info.size_gb_decimal:.2f} GB)  ->  "
            f"Target: Disk {dst_disk.number} ({dst_disk.friendly_name}, {dst_disk.size_gb_decimal:.1f} GB)"
        )

    _prepare_target_disk_for_raw_write(dst_disk.number, log_cb=log_cb)
    raw_dst = rf"\\.\PhysicalDrive{dst_disk.number}"
    try:
        with open(raw_dst, "r+b", buffering=0) as dfh:
            return flash_qa_image_to_stream(
                info=info,
                dst_fh=dfh,
                verify_after=verify_after,
                log_cb=log_cb,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )
    finally:
        _bring_disk_online_safe(dst_disk.number)


# =============================================================================
# STEP 2: COMPANION exFAT USB DRIVE ENUMERATION, FORMATTING & usb_root.zip DEPLOY
# =============================================================================
def list_usb_volume_targets() -> list[UsbVolumeInfo]:
    """Enumerate mounted non-OS removable & external fixed USB drive letters via native Win32 APIs."""
    k32 = _get_kernel32()
    sys_drive = (os.environ.get("SystemDrive") or "C:").strip().upper()[:1]

    buf = ctypes.create_unicode_buffer(512)
    nchars = k32.GetLogicalDriveStringsW(512, buf)
    if not nchars:
        return []
    roots = [r for r in buf[:nchars].split("\x00") if r]

    k32.GetDiskFreeSpaceExW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.POINTER(ctypes.c_uint64),
        ctypes.POINTER(ctypes.c_uint64),
        ctypes.POINTER(ctypes.c_uint64),
    ]
    k32.GetDiskFreeSpaceExW.restype = ctypes.c_int

    out: list[UsbVolumeInfo] = []
    for root in roots:
        letter = root[0].upper()
        if letter == sys_drive or letter == "C":
            continue
        dtype = int(k32.GetDriveTypeW(root))
        if dtype not in (2, 3):  # DRIVE_REMOVABLE (2), DRIVE_FIXED (3)
            continue

        lbl_buf = ctypes.create_unicode_buffer(261)
        fs_buf = ctypes.create_unicode_buffer(64)
        label = ""
        fs = ""
        if k32.GetVolumeInformationW(root, lbl_buf, 261, None, None, None, fs_buf, 64):
            label = lbl_buf.value.strip()
            fs = fs_buf.value.strip()

        avail_b = ctypes.c_uint64(0)
        total_b = ctypes.c_uint64(0)
        free_b = ctypes.c_uint64(0)
        k32.GetDiskFreeSpaceExW(root, ctypes.byref(avail_b), ctypes.byref(total_b), ctypes.byref(free_b))

        out.append(
            UsbVolumeInfo(
                drive_letter=letter,
                root_path=root,
                label=label,
                filesystem=fs,
                total_bytes=int(total_b.value),
                free_bytes=int(free_b.value),
                drive_type=dtype,
            )
        )

    # Put Removable USB sticks first, then External Fixed drives
    out.sort(key=lambda v: (0 if v.drive_type == 2 else 1, v.drive_letter))
    return out


def inspect_usb_root_zip(zip_path: Path) -> list[str]:
    """Validate and return the list of entries inside usb_root.zip."""
    if not zip_path.is_file():
        raise FileNotFoundError(f"USB root archive not found: {zip_path}")
    if not zipfile.is_zipfile(zip_path):
        raise ValueError(f"{zip_path.name} is not a valid ZIP archive.")
    with zipfile.ZipFile(zip_path, "r") as zf:
        return [info.filename for info in zf.infolist()]


def format_usb_drive_exfat(
    drive_letter: str,
    volume_label: str = "PS5_QA_USB",
    log_cb: Callable[[str], None] | None = None,
) -> None:
    """Quick-format a non-OS USB drive volume to exFAT for PS5 QA companion use."""
    letter = drive_letter.strip().upper().rstrip(":\\")
    sys_drive = (os.environ.get("SystemDrive") or "C:").strip().upper()[:1]
    if len(letter) != 1 or not letter.isalpha() or letter in ("C", sys_drive):
        raise PermissionError(f"SAFETY BLOCK: Refusing to format protected/invalid drive '{drive_letter}'.")

    clean_label = "".join(ch for ch in volume_label if ch.isalnum() or ch in ("_", "-"))[:11] or "PS5_QA_USB"
    if log_cb:
        log_cb(f"[FORMAT] Quick-formatting {letter}:\\ as exFAT (Label: {clean_label})...")

    proc = subprocess.run(
        ["cmd", "/c", f"format {letter}: /FS:exFAT /Q /V:{clean_label} /Y"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=90,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"format exited with code {proc.returncode}").strip()
        raise RuntimeError(f"exFAT format failed on {letter}:\\ — {err}")
    if log_cb:
        log_cb(f"[FORMAT] {letter}:\\ formatted as exFAT successfully.")


def deploy_usb_root_zip(
    zip_path: Path,
    target_root: Path,
    log_cb: Callable[[str], None] | None = None,
) -> UsbRootDeployResult:
    """Extract usb_root.zip directly to the root of the companion exFAT USB drive (preserving empty dirs & 0B files)."""
    if not zip_path.is_file():
        raise FileNotFoundError(f"USB root ZIP not found: {zip_path}")
    if not target_root.exists():
        raise FileNotFoundError(f"Target USB drive root not found: {target_root}")

    # Permanent safety check against writing to C:\ root
    resolved_root = target_root.resolve()
    sys_drive = (os.environ.get("SystemDrive") or "C:").strip().upper()
    if str(resolved_root).upper().startswith((f"{sys_drive}\\", "C:\\")) and len(resolved_root.parts) <= 1:
        raise PermissionError(f"SAFETY BLOCK: Refusing to extract directly to Windows system root ({resolved_root})!")

    fs = get_volume_filesystem(target_root) or "Unknown"
    warnings: list[str] = []
    if fs.upper() == "NTFS":
        warnings.append(
            f"Target drive is formatted {fs} — PlayStation 5 CANNOT read NTFS USB drives! "
            "Format the second USB stick as exFAT (recommended) or FAT32 first."
        )

    dirs_created = 0
    files_copied = 0
    bytes_copied = 0
    copied_entries: list[str] = []

    if log_cb:
        log_cb(f"[USB ROOT] Extracting {zip_path.name} -> {target_root} (FS: {fs})...")

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            rel = member.filename.replace("\\", "/").lstrip("/")
            if not rel:
                continue
            parts = [p for p in rel.split("/") if p not in ("", ".")]
            if any(p == ".." for p in parts):
                raise ValueError(f"Unsafe path traversal entry in ZIP: {member.filename!r}")
            dest = resolved_root.joinpath(*parts)
            # Confirm destination stays inside target_root
            dest.resolve().relative_to(resolved_root)

            if member.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
                dirs_created += 1
                copied_entries.append(rel)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                raw = zf.read(member)
                dest.write_bytes(raw)
                files_copied += 1
                bytes_copied += len(raw)
                copied_entries.append(rel)
                if log_cb:
                    log_cb(f"  + {rel} ({len(raw):,} B)")

    # Verify every extracted file and directory exists
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            rel = member.filename.replace("\\", "/").lstrip("/")
            if not rel:
                continue
            parts = [p for p in rel.split("/") if p not in ("", ".")]
            dest = resolved_root.joinpath(*parts)
            if not dest.exists():
                raise RuntimeError(f"Post-copy verification failed: missing {dest}")

    if log_cb:
        log_cb(
            f"[USB ROOT] Complete & verified: {dirs_created} folder(s), {files_copied} file(s) "
            f"({bytes_copied:,} bytes) copied to {target_root}."
        )

    return UsbRootDeployResult(
        ok=True,
        target_root=str(target_root),
        filesystem=fs,
        dirs_created=dirs_created,
        files_copied=files_copied,
        bytes_copied=bytes_copied,
        entries=copied_entries,
        warnings=warnings,
    )


# =============================================================================
# NATIVE WIN32 SAFE USB EJECT (WORKS FOR BOTH RAW LETTERLESS DISKS & VOLUMES)
# =============================================================================
class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", _GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


class _SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("ClassGuid", _GUID),
        ("DevInst", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


class _STORAGE_DEVICE_NUMBER(ctypes.Structure):
    _fields_ = [
        ("DeviceType", wintypes.DWORD),
        ("DeviceNumber", wintypes.DWORD),
        ("PartitionNumber", wintypes.DWORD),
    ]


_GUID_DEVINTERFACE_DISK = _GUID(
    0x53F56307,
    0xB6BF,
    0x11D0,
    (ctypes.c_ubyte * 8)(0x94, 0xF2, 0x00, 0xA0, 0xC9, 0x1E, 0xFB, 0x8B),
)
_DIGCF_PRESENT = 0x02
_DIGCF_DEVICEINTERFACE = 0x10
_IOCTL_STORAGE_GET_DEVICE_NUMBER = 0x002D1080
_IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS = 0x00560000
_FSCTL_LOCK_VOLUME = 0x00090018
_FSCTL_DISMOUNT_VOLUME = 0x00090020
_IOCTL_STORAGE_MEDIA_REMOVAL = 0x002D4804
_IOCTL_STORAGE_EJECT_MEDIA = 0x002D4808


def _find_disk_devinst(disk_number: int) -> tuple[int | None, str]:
    """Locate the Win32 PnP DevInst handle and Device Instance ID for PhysicalDrive<disk_number>."""
    setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    cfgmgr32 = ctypes.WinDLL("cfgmgr32", use_last_error=True)
    k32 = _get_kernel32()

    setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(_GUID), ctypes.c_wchar_p, wintypes.HWND, wintypes.DWORD]
    setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(_GUID),
        wintypes.DWORD,
        ctypes.POINTER(_SP_DEVICE_INTERFACE_DATA),
    ]
    setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
    setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_SP_DEVICE_INTERFACE_DATA),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(_SP_DEVINFO_DATA),
    ]
    setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL
    cfgmgr32.CM_Get_Device_IDW.argtypes = [wintypes.DWORD, ctypes.c_wchar_p, wintypes.ULONG, wintypes.ULONG]
    cfgmgr32.CM_Get_Device_IDW.restype = wintypes.DWORD

    invalid = ctypes.c_void_p(-1).value
    hdev = setupapi.SetupDiGetClassDevsW(
        ctypes.byref(_GUID_DEVINTERFACE_DISK), None, None, _DIGCF_PRESENT | _DIGCF_DEVICEINTERFACE
    )
    if not hdev or hdev == invalid:
        return None, ""

    try:
        cb_detail = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
        idx = 0
        while True:
            ifdata = _SP_DEVICE_INTERFACE_DATA()
            ifdata.cbSize = ctypes.sizeof(_SP_DEVICE_INTERFACE_DATA)
            if not setupapi.SetupDiEnumDeviceInterfaces(
                hdev, None, ctypes.byref(_GUID_DEVINTERFACE_DISK), idx, ctypes.byref(ifdata)
            ):
                break
            idx += 1
            req_sz = wintypes.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifdata), None, 0, ctypes.byref(req_sz), None)
            if req_sz.value == 0:
                continue
            buf = ctypes.create_string_buffer(req_sz.value)
            ctypes.memmove(buf, ctypes.byref(wintypes.DWORD(cb_detail)), 4)
            devinfo = _SP_DEVINFO_DATA()
            devinfo.cbSize = ctypes.sizeof(_SP_DEVINFO_DATA)
            if not setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, ctypes.byref(ifdata), buf, req_sz.value, None, ctypes.byref(devinfo)
            ):
                continue
            dev_path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            fh = k32.CreateFileW(dev_path, 0, 3, None, 3, 0, None)
            if fh in (None, 0, invalid):
                continue
            try:
                sdn = _STORAGE_DEVICE_NUMBER()
                ret = wintypes.DWORD(0)
                if k32.DeviceIoControl(
                    fh,
                    _IOCTL_STORAGE_GET_DEVICE_NUMBER,
                    None,
                    0,
                    ctypes.byref(sdn),
                    ctypes.sizeof(sdn),
                    ctypes.byref(ret),
                    None,
                ):
                    if int(sdn.DeviceNumber) == disk_number:
                        id_buf = ctypes.create_unicode_buffer(260)
                        cfgmgr32.CM_Get_Device_IDW(devinfo.DevInst, id_buf, 260, 0)
                        return int(devinfo.DevInst), id_buf.value
            finally:
                k32.CloseHandle(fh)
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)
    return None, ""


def _resolve_drive_letter_to_disk_number(drive_letter: str) -> int | None:
    """Resolve a Windows drive letter (e.g. 'E') to its PhysicalDrive number via Win32 IOCTL."""
    letter = drive_letter.strip().upper().rstrip(":\\")
    if len(letter) != 1 or not letter.isalpha():
        return None
    k32 = _get_kernel32()
    invalid = ctypes.c_void_p(-1).value
    vh = k32.CreateFileW(rf"\\.\{letter}:", 0, 3, None, 3, 0, None)
    if vh in (None, 0, invalid):
        return None
    try:
        out_buf = ctypes.create_string_buffer(256)
        ret = wintypes.DWORD(0)
        if k32.DeviceIoControl(
            vh, _IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS, None, 0, out_buf, 256, ctypes.byref(ret), None
        ) and ret.value >= 16:
            count = struct.unpack_from("<I", out_buf.raw, 0)[0]
            if count >= 1:
                return int(struct.unpack_from("<I", out_buf.raw, 8)[0])
    finally:
        k32.CloseHandle(vh)
    return None


def eject_usb_physical_disk(
    disk_number: int,
    log_cb: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    """Safely eject a USB physical disk (including raw letterless PS5 QA drives) via Windows CM_Request_Device_EjectW."""
    # Permanent OS / System disk protection
    for d in list_physical_disks():
        if d.number == disk_number:
            if d.is_protected_os_disk:
                raise PermissionError(
                    f"SAFETY BLOCK: Refusing to eject protected Windows System/Boot Disk {disk_number} ({d.friendly_name})!"
                )
            if d.bus_type.upper() not in ("USB", "SD", "MMC", "UNKNOWN"):
                return (
                    False,
                    f"Disk {disk_number} ({d.friendly_name}) is connected over {d.bus_type}, not removable USB — "
                    "not ejectable via USB Safe Remove.",
                )
            break

    devinst, dev_id = _find_disk_devinst(disk_number)
    if devinst is None:
        return False, f"Disk {disk_number} was not found (it may already be ejected or disconnected)."

    cfgmgr32 = ctypes.WinDLL("cfgmgr32", use_last_error=True)
    cfgmgr32.CM_Get_Parent.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, wintypes.ULONG]
    cfgmgr32.CM_Get_Parent.restype = wintypes.DWORD
    cfgmgr32.CM_Get_Device_IDW.argtypes = [wintypes.DWORD, ctypes.c_wchar_p, wintypes.ULONG, wintypes.ULONG]
    cfgmgr32.CM_Get_Device_IDW.restype = wintypes.DWORD
    cfgmgr32.CM_Request_Device_EjectW.argtypes = [
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_wchar_p,
        wintypes.ULONG,
        wintypes.ULONG,
    ]
    cfgmgr32.CM_Request_Device_EjectW.restype = wintypes.DWORD

    # Walk up from Disk node (USBSTOR\DISK or SCSI\DISK for UASP) to the removable USB device node (USB\VID_...)
    target_inst = devinst
    target_id = dev_id
    cur_inst = devinst
    for _ in range(3):
        parent = wintypes.DWORD(0)
        if cfgmgr32.CM_Get_Parent(ctypes.byref(parent), cur_inst, 0) != 0:
            break
        pbuf = ctypes.create_unicode_buffer(260)
        if cfgmgr32.CM_Get_Device_IDW(parent.value, pbuf, 260, 0) != 0:
            break
        pid = pbuf.value.upper()
        # Never walk up to PCI controllers, ACPI, or USB Root Hubs!
        if pid.startswith(("PCI\\", "ACPI\\", "HTREE\\", "USB\\ROOT_HUB")):
            break
        target_inst = int(parent.value)
        target_id = pbuf.value
        cur_inst = target_inst
        if pid.startswith("USB\\VID_"):
            break

    if not target_id.upper().startswith(("USB\\", "USBSTOR\\")):
        return (
            False,
            f"Disk {disk_number} does not appear to be on an ejectable USB parent node ({target_id or dev_id}).",
        )

    if log_cb:
        log_cb(f"[EJECT] Requesting Windows Safe Eject on Disk {disk_number} ({target_id})...")

    veto_type = wintypes.DWORD(0)
    veto_name = ctypes.create_unicode_buffer(260)
    last_err = ""
    for attempt in range(3):
        cr = cfgmgr32.CM_Request_Device_EjectW(target_inst, ctypes.byref(veto_type), veto_name, 260, 0)
        if cr == 0 and veto_type.value == 0:
            msg = f"Disk {disk_number} safely ejected — you can unplug the USB drive now."
            if log_cb:
                log_cb(f"[EJECT] {msg}")
            return True, msg
        vtxt = veto_name.value.strip()
        last_err = f"Windows vetoed eject (code={cr}, veto={veto_type.value}" + (f": {vtxt}" if vtxt else "") + ")"
        time.sleep(0.6)

    if log_cb:
        log_cb(f"[EJECT] Could not eject Disk {disk_number}: {last_err}")
    return (
        False,
        f"Could not safely eject Disk {disk_number} ({last_err}). "
        "Close any File Explorer windows or programs using the drive and try again, or use the Windows taskbar tray.",
    )


def eject_usb_volume(
    drive_letter: str,
    log_cb: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    """Flush, lock, dismount, and safely eject a non-OS USB drive letter (e.g. 'E') via native Win32 APIs."""
    letter = drive_letter.strip().upper().rstrip(":\\")
    sys_drive = (os.environ.get("SystemDrive") or "C:").strip().upper()[:1]
    if len(letter) != 1 or not letter.isalpha() or letter in ("C", sys_drive):
        raise PermissionError(f"SAFETY BLOCK: Refusing to eject protected Windows system drive '{drive_letter}'!")

    disk_num = _resolve_drive_letter_to_disk_number(letter)
    if disk_num is not None:
        for d in list_physical_disks():
            if d.number == disk_num and d.is_protected_os_disk:
                raise PermissionError(
                    f"SAFETY BLOCK: Drive {letter}:\\ resides on protected Windows System Disk {disk_num}!"
                )

    if log_cb:
        log_cb(f"[EJECT] Flushing & dismounting volume {letter}:\\...")

    # Flush, lock, dismount & send media eject on \\.\<X>:
    k32 = _get_kernel32()
    k32.FlushFileBuffers.argtypes = [ctypes.c_void_p]
    k32.FlushFileBuffers.restype = wintypes.BOOL
    invalid = ctypes.c_void_p(-1).value
    generic_rw = 0x80000000 | 0x40000000
    vh = k32.CreateFileW(rf"\\.\{letter}:", generic_rw, 3, None, 3, 0, None)
    vol_ejected = False
    if vh not in (None, 0, invalid):
        try:
            k32.FlushFileBuffers(vh)
            ret = wintypes.DWORD(0)
            k32.DeviceIoControl(vh, _FSCTL_LOCK_VOLUME, None, 0, None, 0, ctypes.byref(ret), None)
            k32.DeviceIoControl(vh, _FSCTL_DISMOUNT_VOLUME, None, 0, None, 0, ctypes.byref(ret), None)
            # Clear prevent-media-removal flag (1 byte = 0) before ejecting media
            prevent_buf = ctypes.c_byte(0)
            k32.DeviceIoControl(vh, _IOCTL_STORAGE_MEDIA_REMOVAL, ctypes.byref(prevent_buf), 1, None, 0, ctypes.byref(ret), None)
            if k32.DeviceIoControl(vh, _IOCTL_STORAGE_EJECT_MEDIA, None, 0, None, 0, ctypes.byref(ret), None):
                vol_ejected = True
        finally:
            k32.CloseHandle(vh)

    # Also invoke Windows PnP Safe Eject on the parent USB device so external USB SSDs/enclosures spin down cleanly!
    if disk_num is not None:
        ok, msg = eject_usb_physical_disk(disk_num, log_cb=log_cb)
        if ok:
            return True, f"{letter}:\\ (Disk {disk_num}) safely ejected — you can unplug the USB drive now."
        if vol_ejected:
            done_msg = f"{letter}:\\ flushed, dismounted, and ejected — you can unplug the USB drive now."
            if log_cb:
                log_cb(f"[EJECT] {done_msg}")
            return True, done_msg
        return False, msg

    if vol_ejected:
        done_msg = f"{letter}:\\ flushed, dismounted, and ejected — you can unplug the USB drive now."
        if log_cb:
            log_cb(f"[EJECT] {done_msg}")
        return True, done_msg
    return (
        False,
        f"Could not safely eject {letter}:\\. Close any open Explorer windows using {letter}:\\ and try again.",
    )


# =============================================================================
# SYNTHETIC TEST HELPERS (ZERO REAL DRIVES TOUCHED IN AUTOMATED TESTS)
# =============================================================================
def create_synthetic_bmap_zip(zip_path: Path, total_blocks: int = 256, block_size: int = 4096) -> bytes:
    """Create a small valid bmap v2.0 .zip containing an encrypted-like sparse .img + .meta/image.bmap."""
    total_bytes = total_blocks * block_size
    buf = bytearray(total_bytes)

    # Populate 3 sparse non-contiguous ranges (start, middle, very end — just like QA_256GB.zip!)
    ranges_spec = [
        (0, 3),                              # 4 blocks at start
        (total_blocks // 2, total_blocks // 2 + 2),  # 3 blocks in middle
        (total_blocks - 2, total_blocks - 1),        # 2 blocks at very end
    ]
    range_xml_lines: list[str] = []
    mapped = 0
    for idx, (a, b) in enumerate(ranges_spec):
        off_s = a * block_size
        off_e = (b + 1) * block_size
        pattern = bytes([(i * 37 + idx * 71 + 19) & 0xFF for i in range(off_e - off_s)])
        buf[off_s:off_e] = pattern
        csum = hashlib.sha256(pattern).hexdigest()
        range_xml_lines.append(f'        <Range chksum="{csum}"> {a}-{b} </Range>')
        mapped += (b - a + 1)

    bmap_xml = (
        '<?xml version="1.0" ?>\n'
        '<bmap version="2.0">\n'
        f"    <ImageSize> {total_bytes} </ImageSize>\n"
        f"    <BlockSize> {block_size} </BlockSize>\n"
        f"    <BlocksCount> {total_blocks} </BlocksCount>\n"
        f"    <MappedBlocksCount> {mapped} </MappedBlocksCount>\n"
        "    <ChecksumType> sha256 </ChecksumType>\n"
        "    <BlockMap>\n"
        + "\n".join(range_xml_lines)
        + "\n    </BlockMap>\n"
        "</bmap>\n"
    ).encode("utf-8")

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(".meta/image.bmap", bmap_xml)
        zf.writestr("QA_TEST.img", bytes(buf))
    return bytes(buf)


def create_synthetic_usb_root_zip(zip_path: Path) -> None:
    """Create a synthetic usb_root.zip mirroring PS5 QA structure (files + empty dirs + 0-byte marker)."""
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("data/", b"")
        zf.writestr("data/application.config.json", b'{"qa_mode": true}\n')
        zf.writestr("data/diag_tmp/", b"")
        zf.writestr("data/diag_tmp/tmp/", b"")
        zf.writestr("data/startUp/", b"")
        zf.writestr("data/startUp/qa_inspection-2.57.0-42389", b"")
        zf.writestr("data/.config/", b"")
