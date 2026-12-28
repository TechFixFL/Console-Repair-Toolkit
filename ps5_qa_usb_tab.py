"""PS5 Sub-Tab 7: PS5 QA USB Drive Creator (bmap-aware 256GB+ Flasher + Companion exFAT usb_root.zip Prep)."""

from __future__ import annotations

import datetime
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

from ps5_nor_core import load_toolkit_settings, save_toolkit_settings
from ps5_qa_usb import (
    QaImageInfo,
    UsbVolumeInfo,
    deploy_usb_root_zip,
    eject_usb_physical_disk,
    eject_usb_volume,
    flash_qa_image_to_disk,
    format_usb_drive_exfat,
    inspect_qa_image,
    inspect_usb_root_zip,
    list_usb_volume_targets,
)
from xbox_one_hdd import (
    PhysicalDiskInfo,
    close_root_after_relaunch,
    is_admin,
    list_physical_disks,
    relaunch_as_admin,
)

QA_INSTRUCTIONS_TEXT = """PS5 QA TWO-DRIVE SETUP & BENCH INSTRUCTIONS
============================================

WHY TWO DRIVES?
  • Drive 1 (256 GB+ USB 3.0 SSD/HDD): Holds the full-disk-encrypted PS5
    Extended Storage QA application image (QA_256GB.zip).
    Sony's PS5 firmware strictly requires >= 250 GB for USB Extended Storage
    and encrypts UFS2 metadata all the way to byte 256,060,514,304 — so
    Drive 1 MUST be >= 256 GB (a 256 GB SATA/NVMe SSD in a USB 3 enclosure,
    or a 500 GB / 1 TB external drive).
  • Drive 2 (Any Size USB Flash Stick — exFAT): Holds the unencrypted
    configuration & startup folder (\\data\\...) from usb_root.zip.

STEP 1 — CREATE THE 256 GB+ QA EXTENDED STORAGE DRIVE:
  1. Connect your 256 GB+ USB 3.0 drive/SSD to this PC (run as Admin).
  2. Browse to QA_256GB.zip (or any PS5 QA .zip / .img image).
     Built-in bmap streaming skips 99.5% of empty zeros and writes +
     SHA-256 verifies only the ~1.15 GiB of mapped blocks (no balenaEtcher
     needed and no 256 GB temp file!).
  3. Select the target 256 GB+ drive (C:/OS drives are permanently blocked),
     click 'Flash QA Drive (Step 1)', and type DISK <N> to confirm.
  4. IMPORTANT: When flashing finishes, if Windows pops up "You need to
     format the disk before you can use it" -> CLICK CANCEL!
     PS5 Extended Storage is encrypted raw; Windows cannot read it.

STEP 2 — PREPARE THE SECOND USB STICK (exFAT + usb_root.zip):
  1. Plug in a second USB flash drive (any size, e.g., 4–64 GB).
  2. Confirm it is formatted exFAT (PS5 cannot read NTFS). Use the built-in
     'Format exFAT...' button if needed.
  3. Browse to usb_root.zip and click 'Copy usb_root.zip to Drive Root'.
     This creates <Drive>:\\data\\application.config.json,
     <Drive>:\\data\\startUp\\..., \\data\\diag_tmp\\tmp\\, and \\data\\.config\\.

STEP 3 — USING ON THE PS5:
  1. Safely eject both USB drives from Windows.
  2. Plug Drive 1 (256 GB+ QA drive) into a REAR SuperSpeed USB 3.0 port
     on the PS5, and plug Drive 2 (exFAT usb_root stick) into another USB port.
  3. Power on the PS5 — wait a few seconds for USB Extended Storage to mount,
     then launch the QA diagnostic app from the home screen / library.
"""


class Ps5QaUsbTab:
    """PS5 Sub-Tab 7: Native bmap-aware QA USB Drive Creator & Companion exFAT USB Root Prep."""

    def __init__(
        self,
        parent: ttk.Frame,
        root: tk.Tk,
        make_help_button,
    ) -> None:
        self.parent = parent
        self.root = root
        self._make_help_button = make_help_button

        self._disks: list[PhysicalDiskInfo] = []
        self._disk_by_label: dict[str, PhysicalDiskInfo] = {}
        self._volumes: list[UsbVolumeInfo] = []
        self._vol_by_label: dict[str, UsbVolumeInfo] = {}
        self._current_image_info: QaImageInfo | None = None

        self._busy = False
        self._cancel_event = threading.Event()

        saved = load_toolkit_settings()
        self.qa_img_path_var = tk.StringVar(value=str(saved.get("ps5_qa_image_path", "")))
        self.usb_root_zip_var = tk.StringVar(value=str(saved.get("ps5_qa_usb_root_path", "")))
        self.target_disk_var = tk.StringVar()
        self.target_vol_var = tk.StringVar()
        self.verify_var = tk.BooleanVar(value=True)
        self.admin_status_var = tk.StringVar()
        self.img_summary_var = tk.StringVar(
            value="Select QA_256GB.zip (or raw .img) and click 'Inspect Image' to view bmap & size requirements."
        )
        self.usb_root_summary_var = tk.StringVar(
            value="Select usb_root.zip to deploy \\data\\... to the root of a second exFAT USB stick."
        )
        self.progress_var = tk.DoubleVar(value=0.0)
        self.status_var = tk.StringVar(value="Ready — Step 1 flashes Drive 1 (256 GB+), Step 2 preps Drive 2 (exFAT).")

        self._build_ui()
        self._update_admin_banner()
        self.refresh_disks()
        self.refresh_volumes()
        if self.qa_img_path_var.get().strip() and Path(self.qa_img_path_var.get().strip()).is_file():
            self.inspect_selected_image(silent=True)
        if self.usb_root_zip_var.get().strip() and Path(self.usb_root_zip_var.get().strip()).is_file():
            self._preview_usb_root_zip(silent=True)

    def _safe_ui(self, fn, *args, **kwargs) -> None:
        try:
            if self.root.winfo_exists():
                self.root.after(0, lambda: fn(*args, **kwargs))
        except (tk.TclError, RuntimeError):
            pass

    def _persist_paths(self) -> None:
        settings = load_toolkit_settings()
        settings["ps5_qa_image_path"] = self.qa_img_path_var.get().strip()
        settings["ps5_qa_usb_root_path"] = self.usb_root_zip_var.get().strip()
        save_toolkit_settings(settings)

    def _log(self, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")

        def _append():
            if not self.log_box.winfo_exists():
                return
            self.log_box.config(state="normal")
            self.log_box.insert(tk.END, f"[{ts}] {msg}\n")
            self.log_box.see(tk.END)
            self.log_box.config(state="disabled")

        self._safe_ui(_append)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        cancel_state = "normal" if busy else "disabled"

        def _apply():
            for w in (
                self.btn_flash,
                self.btn_inspect,
                self.btn_refresh_disks,
                self.btn_eject_disk,
                self.btn_deploy_usb,
                self.btn_format_exfat,
                self.btn_refresh_vols,
                self.btn_eject_vol,
            ):
                if w.winfo_exists():
                    w.config(state=state)
            if self.btn_cancel.winfo_exists():
                self.btn_cancel.config(state=cancel_state)

        self._safe_ui(_apply)

    def _update_admin_banner(self) -> None:
        if is_admin():
            self.admin_status_var.set("Administrator Mode Active — Ready for Step 1 Raw USB Flashing & Step 2 exFAT Prep")
            self.lbl_admin.config(foreground="#15803d")
            self.btn_relaunch.config(state="disabled")
        else:
            self.admin_status_var.set(
                "Standard User — Step 2 (usb_root.zip copy) works now; Step 1 (raw 256 GB+ flash) requires Administrator"
            )
            self.lbl_admin.config(foreground="#b45309")
            self.btn_relaunch.config(state="normal")

    def _relaunch_admin(self) -> None:
        if relaunch_as_admin():
            close_root_after_relaunch(self.root)
        else:
            messagebox.showerror("UAC Cancelled", "Administrator elevation was cancelled or blocked.")

    # =========================================================================
    # UI LAYOUT
    # =========================================================================
    def _build_ui(self) -> None:
        # Top Admin & Help Bar
        top = ttk.Frame(self.parent, padding=(10, 6, 10, 4))
        top.pack(fill="x")
        self.lbl_admin = ttk.Label(top, textvariable=self.admin_status_var, font=("Segoe UI", 9, "bold"))
        self.lbl_admin.pack(side="left")

        self._make_help_button(
            top,
            "ps5_qa_usb",
            "PS5 QA USB Drive Creator Help (256 GB+ bmap Flasher & Companion exFAT usb_root.zip)",
        ).pack(side="right", padx=(6, 0))

        self.btn_relaunch = ttk.Button(top, text="Relaunch as Administrator", command=self._relaunch_admin)
        self.btn_relaunch.pack(side="right")

        # --- STEP 1: FLASH QA EXTENDED STORAGE DRIVE (256 GB+) ---
        s1 = ttk.LabelFrame(
            self.parent,
            text="1. Step 1 — Flash PS5 QA Extended Storage Drive (Requires 256 GB+ USB 3.0 Drive / SSD)",
            padding=8,
        )
        s1.pack(fill="x", padx=10, pady=(0, 6))

        r1 = ttk.Frame(s1)
        r1.pack(fill="x", pady=(0, 4))
        ttk.Label(r1, text="QA Image (.zip / .img):", width=22).pack(side="left")
        ttk.Entry(r1, textvariable=self.qa_img_path_var).pack(side="left", fill="x", expand=True, padx=(4, 6))
        ttk.Button(r1, text="Browse...", command=self._browse_qa_image).pack(side="left", padx=(0, 4))
        self.btn_inspect = ttk.Button(r1, text="Inspect Image", command=self.inspect_selected_image)
        self.btn_inspect.pack(side="left")

        ttk.Label(
            s1,
            textvariable=self.img_summary_var,
            font=("Consolas", 8),
            foreground="#1e3a8a",
            justify="left",
        ).pack(fill="x", pady=(0, 5))

        r2 = ttk.Frame(s1)
        r2.pack(fill="x", pady=(0, 5))
        ttk.Label(r2, text="Target Drive (256 GB+):", width=22).pack(side="left")
        self.disk_cb = ttk.Combobox(r2, textvariable=self.target_disk_var, state="readonly")
        self.disk_cb.pack(side="left", fill="x", expand=True, padx=(4, 6))
        self.btn_refresh_disks = ttk.Button(r2, text="Refresh Drives", command=self.refresh_disks)
        self.btn_refresh_disks.pack(side="left", padx=(0, 4))
        self.btn_eject_disk = ttk.Button(r2, text="Eject Drive", command=self._eject_selected_disk)
        self.btn_eject_disk.pack(side="left")

        r3 = ttk.Frame(s1)
        r3.pack(fill="x")
        ttk.Checkbutton(
            r3,
            text="Verify SHA-256 read-back after writing (Recommended)",
            variable=self.verify_var,
        ).pack(side="left")

        self.btn_cancel = ttk.Button(r3, text="Cancel", command=self._cancel_active_op, state="disabled")
        self.btn_cancel.pack(side="right", padx=(6, 0))
        self.btn_flash = tk.Button(
            r3,
            text="Flash QA Drive (Step 1)",
            font=("Segoe UI", 9, "bold"),
            bg="#0f766e",
            fg="white",
            padx=12,
            command=self._start_flash_qa_drive,
        )
        self.btn_flash.pack(side="right")

        pbar_row = ttk.Frame(s1)
        pbar_row.pack(fill="x", pady=(6, 0))
        self.progress = ttk.Progressbar(pbar_row, variable=self.progress_var, maximum=100.0)
        self.progress.pack(fill="x")
        ttk.Label(pbar_row, textvariable=self.status_var, font=("Consolas", 8), foreground="#334155").pack(
            anchor="w", pady=(2, 0)
        )

        # --- STEP 2: COMPANION exFAT USB STICK (usb_root.zip) ---
        s2 = ttk.LabelFrame(
            self.parent,
            text="2. Step 2 — Prepare Second USB Flash Drive (exFAT + Extract usb_root.zip to Root)",
            padding=8,
        )
        s2.pack(fill="x", padx=10, pady=(0, 6))

        u1 = ttk.Frame(s2)
        u1.pack(fill="x", pady=(0, 4))
        ttk.Label(u1, text="USB Root ZIP:", width=22).pack(side="left")
        ttk.Entry(u1, textvariable=self.usb_root_zip_var).pack(side="left", fill="x", expand=True, padx=(4, 6))
        ttk.Button(u1, text="Browse...", command=self._browse_usb_root_zip).pack(side="left")

        ttk.Label(
            s2,
            textvariable=self.usb_root_summary_var,
            font=("Consolas", 8),
            foreground="#334155",
            justify="left",
        ).pack(fill="x", pady=(0, 5))

        u2 = ttk.Frame(s2)
        u2.pack(fill="x")
        ttk.Label(u2, text="Second USB Drive (exFAT):", width=22).pack(side="left")
        self.vol_cb = ttk.Combobox(u2, textvariable=self.target_vol_var, state="readonly")
        self.vol_cb.pack(side="left", fill="x", expand=True, padx=(4, 6))
        self.btn_refresh_vols = ttk.Button(u2, text="Refresh", command=self.refresh_volumes)
        self.btn_refresh_vols.pack(side="left", padx=(0, 4))
        self.btn_eject_vol = ttk.Button(u2, text="Eject", command=self._eject_selected_volume)
        self.btn_eject_vol.pack(side="left", padx=(0, 6))
        self.btn_format_exfat = ttk.Button(u2, text="Format exFAT...", command=self._format_selected_volume)
        self.btn_format_exfat.pack(side="left", padx=(0, 6))
        self.btn_deploy_usb = tk.Button(
            u2,
            text="Copy usb_root.zip to Root (Step 2)",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            padx=10,
            command=self._start_deploy_usb_root,
        )
        self.btn_deploy_usb.pack(side="left")

        # --- BOTTOM SPLIT: INSTRUCTIONS & LIVE LOG ---
        paned = ttk.PanedWindow(self.parent, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        inst_frame = ttk.LabelFrame(paned, text="3. Step-by-Step PS5 QA Instructions", padding=6)
        paned.add(inst_frame, weight=3)
        self.inst_box = scrolledtext.ScrolledText(
            inst_frame, font=("Consolas", 8), wrap="word", bg="#f8fafc", height=10
        )
        self.inst_box.pack(fill="both", expand=True)
        self.inst_box.insert("1.0", QA_INSTRUCTIONS_TEXT.strip())
        self.inst_box.config(state="disabled")

        log_frame = ttk.LabelFrame(paned, text="4. Live Flash & Verification Log", padding=6)
        paned.add(log_frame, weight=2)
        self.log_box = scrolledtext.ScrolledText(
            log_frame, font=("Consolas", 8), wrap="word", bg="#0f172a", fg="#e2e8f0", state="disabled", height=10
        )
        self.log_box.pack(fill="both", expand=True)

    # =========================================================================
    # DRIVE & FILE ENUMERATION
    # =========================================================================
    def refresh_disks(self) -> None:
        def _worker():
            try:
                disks = list_physical_disks()
            except Exception as exc:
                self._log(f"[ERR] Disk enumeration failed: {exc}")
                return

            def _apply():
                self._disks = disks
                self._disk_by_label.clear()
                labels: list[str] = []
                default_sel = ""
                for d in disks:
                    if d.is_protected_os_disk:
                        continue  # Permanently hide Windows OS / C: drives from target selector!
                    lbl = d.display_label()
                    self._disk_by_label[lbl] = d
                    labels.append(lbl)
                    if not default_sel and d.bus_type.upper() == "USB" and d.size_bytes >= 250_000_000_000:
                        default_sel = lbl
                if not default_sel and labels:
                    default_sel = labels[0]
                self.disk_cb["values"] = labels
                if self.target_disk_var.get() not in self._disk_by_label:
                    self.target_disk_var.set(default_sel)
                if not labels:
                    self.target_disk_var.set("(No non-OS external drives detected — connect a 256 GB+ USB drive)")

            self._safe_ui(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def refresh_volumes(self) -> None:
        def _worker():
            try:
                vols = list_usb_volume_targets()
            except Exception as exc:
                self._log(f"[ERR] USB volume scan failed: {exc}")
                return

            def _apply():
                self._volumes = vols
                self._vol_by_label.clear()
                labels: list[str] = []
                default_sel = ""
                for v in vols:
                    lbl = v.display_label()
                    self._vol_by_label[lbl] = v
                    labels.append(lbl)
                    if not default_sel and v.drive_type == 2:
                        default_sel = lbl
                if not default_sel and labels:
                    default_sel = labels[0]
                self.vol_cb["values"] = labels
                if self.target_vol_var.get() not in self._vol_by_label:
                    self.target_vol_var.set(default_sel)
                if not labels:
                    self.target_vol_var.set("(No second USB drive letter detected — insert exFAT flash drive)")

            self._safe_ui(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _browse_qa_image(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Select PS5 QA Disk Image (QA_256GB.zip or .img)",
            filetypes=[
                ("PS5 QA Images", "*.zip *.img *.bin"),
                ("ZIP Archives", "*.zip"),
                ("Raw Disk Images", "*.img *.bin"),
                ("All Files", "*.*"),
            ],
        )
        if not chosen:
            return
        self.qa_img_path_var.set(chosen)
        self._persist_paths()
        self.inspect_selected_image()

    def inspect_selected_image(self, silent: bool = False) -> QaImageInfo | None:
        raw = self.qa_img_path_var.get().strip()
        if not raw:
            if not silent:
                messagebox.showwarning("No Image Selected", "Choose a QA_256GB.zip or raw .img file first.")
            return None
        try:
            info = inspect_qa_image(Path(raw))
        except Exception as exc:
            self._current_image_info = None
            self.img_summary_var.set(f"Error inspecting image: {exc}")
            if not silent:
                messagebox.showerror("Image Inspection Failed", str(exc))
            return None

        self._current_image_info = info
        self.img_summary_var.set(info.summary_text())
        self._log(f"[INSPECT] {info.source_path.name}: {info.size_gb_decimal:.2f} GB | bmap={info.has_bmap} ({len(info.ranges)} ranges, {info.mapped_bytes / (1024*1024):.1f} MiB)")
        return info

    def _browse_usb_root_zip(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Select Companion USB Root Archive (usb_root.zip)",
            filetypes=[("ZIP Archives", "*.zip"), ("All Files", "*.*")],
        )
        if not chosen:
            return
        self.usb_root_zip_var.set(chosen)
        self._persist_paths()
        self._preview_usb_root_zip()

    def _preview_usb_root_zip(self, silent: bool = False) -> None:
        raw = self.usb_root_zip_var.get().strip()
        if not raw:
            return
        try:
            entries = inspect_usb_root_zip(Path(raw))
            preview = ", ".join(entries[:5]) + (f" (+{len(entries) - 5} more)" if len(entries) > 5 else "")
            self.usb_root_summary_var.set(f"Ready ({len(entries)} entries): {preview}")
        except Exception as exc:
            self.usb_root_summary_var.set(f"Invalid ZIP: {exc}")
            if not silent:
                messagebox.showerror("Invalid usb_root.zip", str(exc))

    # =========================================================================
    # STEP 1: FLASH QA DRIVE
    # =========================================================================
    def _cancel_active_op(self) -> None:
        self._cancel_event.set()
        self._log("[CANCEL] Cancellation requested — stopping cleanly...")

    def _start_flash_qa_drive(self) -> None:
        if self._busy:
            return
        if not is_admin():
            if messagebox.askyesno(
                "Administrator Required",
                "Flashing raw sectors to a physical USB drive requires Administrator privileges.\n\n"
                "Relaunch Console Repair Toolkit as Administrator now?",
            ):
                self._relaunch_admin()
            return

        info = self.inspect_selected_image(silent=False)
        if info is None:
            return

        disk = self._disk_by_label.get(self.target_disk_var.get())
        if disk is None:
            messagebox.showwarning("No Target Drive", "Select a non-OS 256 GB+ target USB drive first.")
            return
        if disk.is_protected_os_disk:
            messagebox.showerror("Safety Block", f"Disk {disk.number} is a protected Windows OS drive and cannot be wiped!")
            return
        if disk.size_bytes and disk.size_bytes < info.image_size_bytes:
            messagebox.showerror(
                "Target Drive Too Small",
                f"Selected Disk {disk.number} ({disk.size_gb_decimal:.2f} GB / {disk.size_bytes:,} bytes) is smaller than "
                f"the required PS5 QA image ({info.size_gb_decimal:.2f} GB / {info.image_size_bytes:,} bytes).\n\n"
                "PS5 Extended Storage requires >= 250 GB and encrypts metadata through the end of the 256 GB image. "
                "Please connect a 256 GB+ USB 3.0 SSD/HDD (e.g., 256 GB SATA/NVMe SSD in an enclosure, 500 GB, or 1 TB).",
            )
            return

        expected_confirm = f"DISK {disk.number}"
        typed = simpledialog.askstring(
            "Confirm Erase & Flash PS5 QA Drive",
            f"WARNING: ALL DATA ON THE SELECTED DRIVE WILL BE PERMANENTLY ERASED!\n\n"
            f"Target : {disk.display_label()}\n"
            f"Image  : {info.source_path.name} ({info.size_gb_decimal:.2f} GB)\n"
            f"Write  : {info.mapped_bytes / (1024*1024):.1f} MiB "
            f"({'bmap sparse + SHA-256 verify' if info.has_bmap else 'full raw write'})\n\n"
            f"Type  {expected_confirm}  to confirm:",
            parent=self.root,
        )
        if not typed or typed.strip().upper() != expected_confirm:
            self._log("[ABORT] Flash cancelled (confirmation did not match).")
            return

        self._persist_paths()
        self._cancel_event.clear()
        self._set_busy(True)
        self.progress_var.set(0.0)
        self.status_var.set("Preparing target disk...")
        verify = bool(self.verify_var.get())

        def _on_prog(done: int, total: int, msg: str) -> None:
            pct = min(100.0, (done / max(1, total)) * 100.0)
            self._safe_ui(lambda: (self.progress_var.set(pct), self.status_var.set(msg)))

        def _worker():
            try:
                res = flash_qa_image_to_disk(
                    info=info,
                    dst_disk=disk,
                    verify_after=verify,
                    log_cb=self._log,
                    progress_cb=_on_prog,
                    cancel_event=self._cancel_event,
                )
                if res.cancelled:
                    self._safe_ui(lambda: self.status_var.set("Cancelled by user."))
                    self._log("[CANCELLED] Flash stopped before completion.")
                else:
                    ver_txt = f"Verified {res.ranges_verified}/{res.ranges_written} ranges" if res.verified else "Unverified"
                    done_msg = f"Done in {res.elapsed_seconds:.1f}s — {ver_txt}! Click Cancel if Windows asks to format."
                    self._safe_ui(lambda: (self.progress_var.set(100.0), self.status_var.set(done_msg)))

                    def _offer_eject_step1():
                        want_eject = messagebox.askyesno(
                            "PS5 QA Drive Ready (Step 1 Complete)",
                            f"Successfully flashed {info.source_path.name} to Disk {disk.number} ({disk.friendly_name})!\n\n"
                            f"• Mapped Data Written : {res.bytes_written / (1024*1024):.1f} MiB ({res.ranges_written} ranges)\n"
                            f"• SHA-256 Read-Back   : {'PASSED (' + str(res.ranges_verified) + ' ranges)' if res.verified else 'Skipped'}\n"
                            f"• Elapsed Time        : {res.elapsed_seconds:.1f} sec\n\n"
                            "IMPORTANT: If Windows prompts to format this drive, click CANCEL — "
                            "PS5 Extended Storage is encrypted raw!\n\n"
                            f"Would you like to safely eject Disk {disk.number} ({disk.friendly_name}) now?",
                        )
                        if want_eject:
                            self._run_eject_physical_disk(disk.number, disk.friendly_name)

                    self._set_busy(False)
                    self._safe_ui(_offer_eject_step1)
            except Exception as exc:
                self._log(f"[ERROR] Flash failed: {exc}")
                self._safe_ui(lambda e=str(exc): (self.status_var.set(f"Error: {e}"), messagebox.showerror("Flash Failed", e)))
            finally:
                self._set_busy(False)
                self.refresh_disks()

        threading.Thread(target=_worker, daemon=True).start()

    # =========================================================================
    # STEP 2: FORMAT exFAT & DEPLOY usb_root.zip TO COMPANION USB DRIVE
    # =========================================================================
    def _format_selected_volume(self) -> None:
        if self._busy:
            return
        vol = self._vol_by_label.get(self.target_vol_var.get())
        if vol is None:
            messagebox.showwarning("No USB Drive Selected", "Select the second USB drive letter first.")
            return
        expected = f"{vol.drive_letter}:"
        typed = simpledialog.askstring(
            "Confirm Format USB Drive as exFAT",
            f"WARNING: Quick-formatting will erase ALL files on {vol.display_label()}!\n\n"
            f"Type  {expected}  to confirm formatting as exFAT (Label: PS5_QA_USB):",
            parent=self.root,
        )
        if not typed or typed.strip().upper() != expected:
            return

        self._set_busy(True)

        def _worker():
            try:
                format_usb_drive_exfat(vol.drive_letter, volume_label="PS5_QA_USB", log_cb=self._log)
                self._safe_ui(
                    lambda: messagebox.showinfo(
                        "Formatted as exFAT",
                        f"{vol.drive_letter}:\\ has been formatted as exFAT.\n\n"
                        "Now click 'Copy usb_root.zip to Root (Step 2)'.",
                    )
                )
            except Exception as exc:
                self._log(f"[ERROR] Format failed: {exc}")
                self._safe_ui(lambda e=str(exc): messagebox.showerror("Format Failed", e))
            finally:
                self._set_busy(False)
                self.refresh_volumes()

        threading.Thread(target=_worker, daemon=True).start()

    def _start_deploy_usb_root(self) -> None:
        if self._busy:
            return
        raw_zip = self.usb_root_zip_var.get().strip()
        if not raw_zip or not Path(raw_zip).is_file():
            messagebox.showwarning("Select usb_root.zip", "Browse to your usb_root.zip file first.")
            return
        vol = self._vol_by_label.get(self.target_vol_var.get())
        if vol is None:
            messagebox.showwarning("Select Second USB Drive", "Select the second exFAT USB drive letter first.")
            return

        if not vol.is_ps5_compatible_fs:
            if not messagebox.askyesno(
                "Filesystem Warning (Not exFAT / FAT32)",
                f"{vol.drive_letter}:\\ is currently formatted as '{vol.filesystem or 'RAW'}'.\n\n"
                "PlayStation 5 CANNOT read NTFS USB drives — use 'Format exFAT...' first.\n\n"
                "Continue copying anyway?",
            ):
                return

        self._persist_paths()
        self._set_busy(True)

        def _worker():
            try:
                res = deploy_usb_root_zip(Path(raw_zip), Path(vol.root_path), log_cb=self._log)
                warn_txt = ("\n\nWARNING:\n" + "\n".join(res.warnings)) if res.warnings else ""

                def _offer_eject_step2():
                    want_eject = messagebox.askyesno(
                        "Companion USB Stick Ready (Step 2 Complete)",
                        f"Extracted {Path(raw_zip).name} to {res.target_root} (FS: {res.filesystem}):\n\n"
                        f"• Folders Created : {res.dirs_created}\n"
                        f"• Files Copied    : {res.files_copied} ({res.bytes_copied:,} bytes)\n"
                        f"• Verified        : All files & folders confirmed on drive{warn_txt}\n\n"
                        f"Would you like to safely eject {vol.drive_letter}:\\ now?",
                    )
                    if want_eject:
                        self._run_eject_volume(vol.drive_letter)

                self._set_busy(False)
                self._safe_ui(_offer_eject_step2)
            except Exception as exc:
                self._log(f"[ERROR] usb_root.zip copy failed: {exc}")
                self._safe_ui(lambda e=str(exc): messagebox.showerror("USB Root Copy Failed", e))
            finally:
                self._set_busy(False)

        threading.Thread(target=_worker, daemon=True).start()

    # =========================================================================
    # SAFE USB EJECT HELPERS (STEP 1 RAW DISK & STEP 2 MOUNTED VOLUME)
    # =========================================================================
    def _eject_selected_disk(self) -> None:
        if self._busy:
            return
        disk = self._disk_by_label.get(self.target_disk_var.get())
        if disk is None:
            messagebox.showwarning("No Drive Selected", "Select a USB target drive first.")
            return
        self._run_eject_physical_disk(disk.number, disk.friendly_name)

    def _run_eject_physical_disk(self, disk_number: int, friendly_name: str = "") -> None:
        if self._busy:
            return
        self._set_busy(True)
        self.status_var.set(f"Safely ejecting Disk {disk_number}...")

        def _worker():
            try:
                ok, msg = eject_usb_physical_disk(disk_number, log_cb=self._log)
                if ok:
                    self._safe_ui(
                        lambda: (
                            self.status_var.set(msg),
                            messagebox.showinfo("Safe to Remove Drive", msg),
                        )
                    )
                else:
                    self._safe_ui(
                        lambda: (
                            self.status_var.set(f"Eject notice: {msg}"),
                            messagebox.showwarning("Safe Eject Notice", msg),
                        )
                    )
            except Exception as exc:
                self._log(f"[ERROR] Eject failed: {exc}")
                self._safe_ui(lambda e=str(exc): messagebox.showerror("Eject Failed", e))
            finally:
                self._set_busy(False)
                self.refresh_disks()
                self.refresh_volumes()

        threading.Thread(target=_worker, daemon=True).start()

    def _eject_selected_volume(self) -> None:
        if self._busy:
            return
        vol = self._vol_by_label.get(self.target_vol_var.get())
        if vol is None:
            messagebox.showwarning("No USB Drive Selected", "Select a USB drive letter first.")
            return
        self._run_eject_volume(vol.drive_letter)

    def _run_eject_volume(self, drive_letter: str) -> None:
        if self._busy:
            return
        self._set_busy(True)
        self.status_var.set(f"Safely ejecting {drive_letter}:\\...")

        def _worker():
            try:
                ok, msg = eject_usb_volume(drive_letter, log_cb=self._log)
                if ok:
                    self._safe_ui(
                        lambda: (
                            self.status_var.set(msg),
                            messagebox.showinfo("Safe to Remove USB Stick", msg),
                        )
                    )
                else:
                    self._safe_ui(
                        lambda: (
                            self.status_var.set(f"Eject notice: {msg}"),
                            messagebox.showwarning("Safe Eject Notice", msg),
                        )
                    )
            except Exception as exc:
                self._log(f"[ERROR] Eject failed: {exc}")
                self._safe_ui(lambda e=str(exc): messagebox.showerror("Eject Failed", e))
            finally:
                self._set_busy(False)
                self.refresh_volumes()
                self.refresh_disks()

        threading.Thread(target=_worker, daemon=True).start()
