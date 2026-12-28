"""Xbox Sub-Tab 5: Xbox Series X | S Internal NVMe SSD Raw Sector Backup & Cloner."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

from xbox_one_hdd import (
    MIB,
    PhysicalDiskInfo,
    close_root_after_relaunch,
    is_admin,
    list_physical_disks,
    relaunch_as_admin,
)
from xbox_series_ssd import (
    CLONE_PRESETS,
    backup_series_ssd_to_image,
    check_replacement_ssd_compatibility,
    clone_series_ssd_drive_to_drive,
    inspect_physical_series_ssd,
    inspect_series_image_file,
    restore_image_to_series_ssd,
)


class XboxSeriesSsdClonerTab:
    """GUI for Xbox Series X|S Raw Boot Sector ('SFBX' / 1 GiB) Backup, Cloning & Verification."""

    def __init__(
        self,
        parent: ttk.Frame,
        root: tk.Tk,
        ask_save_path,
        make_help_button,
        on_jump_to_osu1=None,
    ) -> None:
        self.parent = parent
        self.root = root
        self._ask_save_path = ask_save_path
        self._make_help_button = make_help_button
        self._on_jump_to_osu1 = on_jump_to_osu1

        self.disks: list[PhysicalDiskInfo] = []
        self.disk_map: dict[str, PhysicalDiskInfo] = {}
        self.busy = False
        self.cancel_event = threading.Event()

        self.admin_var = tk.StringVar()
        self.src_mode_var = tk.StringVar(value="disk")  # "disk" or "image"
        self.src_disk_var = tk.StringVar()
        self.src_img_var = tk.StringVar()
        self.dst_disk_var = tk.StringVar()
        self.compat_hint_var = tk.StringVar(
            value="Select a replacement NVMe SSD (e.g., WD CH SN530 / Seagate XA1 OEM drive) to check compatibility."
        )

        self.preset_label_to_key: dict[str, str] = {lbl: k for k, (lbl, _sz) in CLONE_PRESETS.items()}
        self.preset_var = tk.StringVar(value=CLONE_PRESETS["raw_1gb"][0])
        self.verify_after_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Idle — Connect original & replacement NVMe SSDs via USB-NVMe adapters.")

        self._build_ui()
        self._refresh_admin_banner()
        self.refresh_disks()

    def _build_ui(self) -> None:
        # Top Status / Admin Bar
        top = ttk.Frame(self.parent, padding=(10, 8, 10, 4))
        top.pack(fill="x")

        self.lbl_admin = ttk.Label(top, textvariable=self.admin_var, font=("Segoe UI", 9, "bold"))
        self.lbl_admin.pack(side="left")

        self._make_help_button(
            top,
            "xbox_series_ssd",
            "Xbox Series X|S Raw SSD Cloner Help (1 GiB SFBX Partition, SN530 & OSU1)",
        ).pack(side="right", padx=(6, 0))

        ttk.Button(top, text="Refresh Disks", command=self.refresh_disks).pack(side="right", padx=(6, 0))
        if self._on_jump_to_osu1 is not None:
            ttk.Button(top, text="Open OSU1 USB Prep ->", command=self._on_jump_to_osu1).pack(
                side="right", padx=(6, 0)
            )
        self.btn_relaunch = ttk.Button(top, text="Relaunch as Administrator", command=self._relaunch_admin)
        self.btn_relaunch.pack(side="right")

        warn_lbl = ttk.Label(
            self.parent,
            text=(
                "Xbox Series X|S married security keys live in the first ~1 GiB RAW ('SFBX') partition of the internal NVMe SSD. "
                "Always back up to a .img file first! Requires a compatible replacement SSD (e.g. WD CH SN530) + OSU1 USB after cloning."
            ),
            foreground="#b45309",
            font=("Segoe UI", 8, "bold"),
            wraplength=1120,
            padding=(10, 0, 10, 4),
        )
        warn_lbl.pack(fill="x")

        # Section 1: Source (Original SSD or Saved Backup .img)
        src_box = ttk.LabelFrame(
            self.parent,
            text="1. Source — Original / Failing Xbox Series X|S SSD (or Saved Raw Backup .img)",
            padding=8,
        )
        src_box.pack(fill="x", padx=10, pady=(2, 6))

        r_mode = ttk.Frame(src_box)
        r_mode.pack(fill="x", pady=(0, 5))
        ttk.Radiobutton(
            r_mode,
            text="Original Series X|S SSD (Physical Disk)",
            value="disk",
            variable=self.src_mode_var,
            command=self._update_source_mode_ui,
        ).pack(side="left")
        ttk.Radiobutton(
            r_mode,
            text="Saved Raw Backup File (.img / .bin)",
            value="image",
            variable=self.src_mode_var,
            command=self._update_source_mode_ui,
        ).pack(side="left", padx=(16, 0))

        self.row_src_disk = ttk.Frame(src_box)
        self.row_src_disk.pack(fill="x", pady=(0, 5))
        ttk.Label(self.row_src_disk, text="Source SSD:", width=12).pack(side="left")
        self.src_disk_cb = ttk.Combobox(self.row_src_disk, textvariable=self.src_disk_var, state="readonly")
        self.src_disk_cb.pack(side="left", fill="x", expand=True, padx=(4, 8))
        ttk.Button(
            self.row_src_disk,
            text="Inspect Source ('SFBX' Check)",
            command=self._inspect_source,
        ).pack(side="left")

        self.row_src_img = ttk.Frame(src_box)
        ttk.Label(self.row_src_img, text="Backup Image:", width=12).pack(side="left")
        ttk.Entry(self.row_src_img, textvariable=self.src_img_var).pack(side="left", fill="x", expand=True, padx=(4, 6))
        ttk.Button(self.row_src_img, text="Browse...", command=self._browse_source_img).pack(side="left", padx=(0, 6))
        ttk.Button(self.row_src_img, text="Inspect Image", command=self._inspect_source).pack(side="left")

        r_pre = ttk.Frame(src_box)
        r_pre.pack(fill="x")
        ttk.Label(r_pre, text="Sector Range:", width=12).pack(side="left")
        self.preset_cb = ttk.Combobox(
            r_pre,
            textvariable=self.preset_var,
            state="readonly",
            values=list(self.preset_label_to_key.keys()),
            width=58,
        )
        self.preset_cb.pack(side="left", padx=(4, 10))
        self.btn_backup = tk.Button(
            r_pre,
            text="Step A: Backup Source Sectors to .img File...",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            command=self._start_backup_to_image,
        )
        self.btn_backup.pack(side="right")

        # Section 2: Target Replacement SSD & Clone Action
        dst_box = ttk.LabelFrame(
            self.parent,
            text="2. Target — Replacement Xbox Series X|S NVMe SSD (Windows OS/C: Drives Hard-Blocked)",
            padding=8,
        )
        dst_box.pack(fill="x", padx=10, pady=(0, 6))

        r_dst = ttk.Frame(dst_box)
        r_dst.pack(fill="x", pady=(0, 5))
        ttk.Label(r_dst, text="Target SSD:", width=12).pack(side="left")
        self.dst_disk_cb = ttk.Combobox(r_dst, textvariable=self.dst_disk_var, state="readonly")
        self.dst_disk_cb.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.dst_disk_cb.bind("<<ComboboxSelected>>", lambda _e: self._update_compat_hint())

        self.lbl_compat = ttk.Label(
            dst_box,
            textvariable=self.compat_hint_var,
            font=("Consolas", 8),
            foreground="#334155",
            wraplength=1100,
        )
        self.lbl_compat.pack(anchor="w", pady=(0, 6))

        r_act = ttk.Frame(dst_box)
        r_act.pack(fill="x")
        ttk.Checkbutton(
            r_act,
            text="Verify SHA-256 Read-Back After Write (Recommended)",
            variable=self.verify_after_var,
        ).pack(side="left")

        self.btn_cancel = ttk.Button(r_act, text="Cancel", command=self._cancel_operation, state="disabled")
        self.btn_cancel.pack(side="right", padx=(8, 0))

        self.btn_clone = tk.Button(
            r_act,
            text="Step B: Clone / Write Raw Sectors to Replacement SSD",
            font=("Segoe UI", 9, "bold"),
            bg="#b91c1c",
            fg="white",
            command=self._start_clone_to_target,
        )
        self.btn_clone.pack(side="right")

        # Section 3: Progress & Log
        log_box = ttk.LabelFrame(self.parent, text="3. Live Progress, Bad-Sector Recovery & SHA-256 Verification Log", padding=8)
        log_box.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        pbar_row = ttk.Frame(log_box)
        pbar_row.pack(fill="x", pady=(0, 6))
        self.progress = ttk.Progressbar(pbar_row, mode="determinate", maximum=100)
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 10))
        ttk.Label(pbar_row, textvariable=self.status_var, font=("Consolas", 8), width=56, anchor="e").pack(side="right")

        self.log_text = scrolledtext.ScrolledText(log_box, height=11, font=("Consolas", 9), bg="#0f172a", fg="#e2e8f0")
        self.log_text.pack(fill="both", expand=True)

        self._update_source_mode_ui()

    # =========================================================================
    # UI HELPERS & ASYNC DISK DISCOVERY
    # =========================================================================
    def _refresh_admin_banner(self) -> None:
        if is_admin():
            self.admin_var.set("Privilege Status: Administrator (Raw PhysicalDrive Read/Write Enabled)")
            self.lbl_admin.config(foreground="#15803d")
            self.btn_relaunch.config(state="disabled")
        else:
            self.admin_var.set("Privilege Status: Standard User — Click 'Relaunch as Administrator' to read/write raw SSDs")
            self.lbl_admin.config(foreground="#b45309")
            self.btn_relaunch.config(state="normal")

    def _relaunch_admin(self) -> None:
        if messagebox.askyesno(
            "Relaunch as Administrator",
            "Windows requires Administrator privileges for raw sector access (\\\\.\\PhysicalDriveN).\n\n"
            "Relaunch Console Repair Toolkit with Administrator elevation now?",
        ):
            if relaunch_as_admin():
                close_root_after_relaunch(self.root)
            else:
                messagebox.showerror("UAC Cancelled", "Administrator elevation was cancelled or blocked.")

    def _update_source_mode_ui(self) -> None:
        mode = self.src_mode_var.get()
        if mode == "disk":
            self.row_src_img.pack_forget()
            if self.row_src_disk.winfo_manager() != "pack":
                self.row_src_disk.pack(fill="x", pady=(0, 5))
            self.preset_cb.config(state="readonly")
            self.btn_backup.config(state="normal" if not self.busy else "disabled")
        else:
            self.row_src_disk.pack_forget()
            if self.row_src_img.winfo_manager() != "pack":
                self.row_src_img.pack(fill="x", pady=(0, 5))
            self.preset_cb.config(state="disabled")
            self.btn_backup.config(state="disabled")

    def _browse_source_img(self) -> None:
        p = filedialog.askopenfilename(
            title="Select Saved Xbox Series X|S Raw Backup Image",
            filetypes=[("Raw Disk Image", "*.img *.bin"), ("All Files", "*.*")],
        )
        if p:
            self.src_img_var.set(p)

    def _log(self, msg: str) -> None:
        def _append():
            try:
                if not self.log_text.winfo_exists():
                    return
                self.log_text.insert(tk.END, msg + "\n")
                self.log_text.see(tk.END)
            except tk.TclError:
                pass

        self.root.after(0, _append)

    def _set_progress(self, done: int, total: int, label: str) -> None:
        pct = int(min(100, (done / total) * 100)) if total > 0 else 0

        def _upd():
            try:
                if not self.progress.winfo_exists():
                    return
                self.progress["value"] = pct
                self.status_var.set(label)
            except tk.TclError:
                pass

        self.root.after(0, _upd)

    def _set_busy(self, state: bool) -> None:
        self.busy = state

        def _upd():
            try:
                if not self.btn_clone.winfo_exists():
                    return
                st = "disabled" if state else "normal"
                self.btn_clone.config(state=st)
                self.btn_backup.config(state=st if self.src_mode_var.get() == "disk" else "disabled")
                self.btn_cancel.config(state="normal" if state else "disabled")
            except tk.TclError:
                pass

        self.root.after(0, _upd)

    def _cancel_operation(self) -> None:
        self.cancel_event.set()
        self._log("[CANCEL] Cancellation requested — stopping after current chunk...")

    def refresh_disks(self) -> None:
        self.status_var.set("Scanning physical drives...")

        def _worker():
            try:
                disks = list_physical_disks()
            except Exception as exc:
                self._log(f"[ERROR] Failed to enumerate disks: {exc}")
                return

            def _apply():
                try:
                    if not self.src_disk_cb.winfo_exists():
                        return
                    self.disks = disks
                    self.disk_map = {d.display_label(): d for d in disks}
                    labels = list(self.disk_map.keys())
                    self.src_disk_cb["values"] = labels
                    self.dst_disk_cb["values"] = labels
                    non_os = [d.display_label() for d in disks if not d.is_protected_os_disk]
                    if self.src_disk_var.get() not in self.disk_map and non_os:
                        self.src_disk_var.set(non_os[0])
                    if self.dst_disk_var.get() not in self.disk_map and len(non_os) >= 2:
                        self.dst_disk_var.set(non_os[1])
                    elif self.dst_disk_var.get() not in self.disk_map and non_os:
                        self.dst_disk_var.set(non_os[0])
                    self._update_compat_hint()
                    self.status_var.set(f"Found {len(disks)} physical disk(s) ({len(non_os)} non-OS).")
                except tk.TclError:
                    pass

            try:
                self.root.after(0, _apply)
            except (tk.TclError, RuntimeError):
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _update_compat_hint(self) -> None:
        dst = self.disk_map.get(self.dst_disk_var.get())
        if dst is None:
            self.compat_hint_var.set("Select a target replacement SSD (e.g., WD CH SN530).")
            self.lbl_compat.config(foreground="#334155")
            return
        if dst.is_protected_os_disk:
            self.compat_hint_var.set(
                f"BLOCKED: Disk {dst.number} ({dst.friendly_name}) is a Windows OS/Boot drive and cannot be targeted!"
            )
            self.lbl_compat.config(foreground="#b91c1c")
            return
        ok, msg = check_replacement_ssd_compatibility(dst.friendly_name)
        self.compat_hint_var.set(msg)
        self.lbl_compat.config(foreground="#15803d" if ok else "#b45309")

    def _selected_preset_bytes(self) -> tuple[str, int]:
        key = self.preset_label_to_key.get(self.preset_var.get(), "raw_1gb")
        _lbl, nbytes = CLONE_PRESETS[key]
        return key, nbytes

    # =========================================================================
    # ACTIONS: INSPECT / BACKUP TO .IMG / CLONE TO TARGET SSD
    # =========================================================================
    def _inspect_source(self) -> None:
        if self.busy:
            return
        mode = self.src_mode_var.get()
        if mode == "image":
            img_str = self.src_img_var.get().strip()
            if not img_str or not Path(img_str).is_file():
                messagebox.showwarning("Missing Image", "Select a valid saved .img / .bin backup file first.")
                return
            try:
                info = inspect_series_image_file(Path(img_str))
            except Exception as exc:
                messagebox.showerror("Inspect Failed", str(exc))
                return
            self._log("=" * 78)
            self._log(info.summary_text())
            if info.is_valid_series_ssd:
                messagebox.showinfo("Valid Series X|S Image", info.summary_text())
            else:
                messagebox.showwarning("No 'SFBX' Header Found", info.summary_text())
            return

        src = self.disk_map.get(self.src_disk_var.get())
        if src is None:
            messagebox.showwarning("Select Source SSD", "Select the original Xbox Series X|S SSD first.")
            return
        if not is_admin():
            messagebox.showwarning(
                "Administrator Required",
                "Click 'Relaunch as Administrator' to inspect raw sectors on a physical SSD.",
            )
            return

        self._set_busy(True)
        self._log("=" * 78)
        self._log(f"[INSPECT] Scanning first 32 MiB of Disk {src.number} ({src.friendly_name}) for 'SFBX' header...")

        def _worker():
            try:
                info = inspect_physical_series_ssd(src)
                self._log(info.summary_text())
                if info.is_valid_series_ssd:
                    self.root.after(0, lambda: messagebox.showinfo("Xbox Series X|S SSD Detected", info.summary_text()))
                else:
                    self.root.after(0, lambda: messagebox.showwarning("No 'SFBX' Boot Header Found", info.summary_text()))
            except Exception as exc:
                self._log(f"[ERROR] Inspection failed: {exc}")
                self.root.after(0, lambda e=str(exc): messagebox.showerror("Inspection Error", e))
            finally:
                self._set_busy(False)

        threading.Thread(target=_worker, daemon=True).start()

    def _start_backup_to_image(self) -> None:
        if self.busy:
            return
        src = self.disk_map.get(self.src_disk_var.get())
        if src is None:
            messagebox.showwarning("Select Source SSD", "Select the original Xbox Series X|S SSD first.")
            return
        if not is_admin():
            messagebox.showwarning("Administrator Required", "Click 'Relaunch as Administrator' first.")
            return

        preset_key, total_bytes = self._selected_preset_bytes()
        tag = {"raw_1gb": "SeriesXS_Raw1GB", "raw_2gb": "SeriesXS_Raw2GB", "raw_100mb": "SeriesXS_Raw100MB"}.get(
            preset_key, "SeriesXS_Raw"
        )
        out_path = self._ask_save_path(
            title="Save Xbox Series X|S Raw Boot Partition Backup",
            suffix=tag,
            ext=".img",
            filetypes=[("Raw Disk Image", "*.img"), ("Binary File", "*.bin"), ("All Files", "*.*")],
            fallback_stem="Xbox",
        )
        if not out_path:
            return

        self.cancel_event.clear()
        self._set_busy(True)
        self._set_progress(0, total_bytes, "Starting backup...")
        self._log("=" * 78)

        def _worker():
            try:
                res = backup_series_ssd_to_image(
                    src_disk=src,
                    out_img_path=Path(out_path),
                    total_bytes=total_bytes,
                    verify_after=bool(self.verify_after_var.get()),
                    log_cb=self._log,
                    progress_cb=self._set_progress,
                    cancel_event=self.cancel_event,
                )
                self._report_copy_result("Backup to Image", res, saved_path=out_path)
            except Exception as exc:
                self._log(f"[ERROR] Backup failed: {exc}")
                self.root.after(0, lambda e=str(exc): messagebox.showerror("Backup Error", e))
            finally:
                self._set_busy(False)

        threading.Thread(target=_worker, daemon=True).start()

    def _start_clone_to_target(self) -> None:
        if self.busy:
            return
        if not is_admin():
            messagebox.showwarning("Administrator Required", "Click 'Relaunch as Administrator' first.")
            return

        dst = self.disk_map.get(self.dst_disk_var.get())
        if dst is None:
            messagebox.showwarning("Select Target SSD", "Select the replacement Xbox Series X|S SSD first.")
            return
        if dst.is_protected_os_disk:
            messagebox.showerror(
                "SAFETY BLOCK — OS Drive Protected",
                f"Disk {dst.number} ({dst.friendly_name}) is a Windows System/Boot drive and is permanently blocked.",
            )
            return

        mode = self.src_mode_var.get()
        src_disk: PhysicalDiskInfo | None = None
        src_img: Path | None = None
        if mode == "disk":
            src_disk = self.disk_map.get(self.src_disk_var.get())
            if src_disk is None:
                messagebox.showwarning("Select Source SSD", "Select the original Xbox Series X|S SSD first.")
                return
            if src_disk.number == dst.number:
                messagebox.showerror("Same Disk Selected", "Source and Target cannot be the same physical disk!")
                return
            _key, total_bytes = self._selected_preset_bytes()
            src_desc = f"Disk {src_disk.number} — {src_disk.friendly_name} ({total_bytes // MIB} MiB)"
        else:
            img_str = self.src_img_var.get().strip()
            if not img_str or not Path(img_str).is_file():
                messagebox.showwarning("Select Backup Image", "Browse to a valid saved .img backup file first.")
                return
            src_img = Path(img_str)
            total_bytes = src_img.stat().st_size
            src_desc = f"{src_img.name} ({total_bytes // MIB} MiB)"

        confirm_token = f"DISK {dst.number}"
        typed = simpledialog.askstring(
            "Confirm Raw Sector Write (Destructive)",
            f"THIS WILL OVERWRITE THE START OF:\n"
            f"  Target: Disk {dst.number} — {dst.friendly_name} ({dst.size_gb_decimal:.1f} GB)\n\n"
            f"  Source: {src_desc}\n\n"
            f"Type '{confirm_token}' exactly to proceed:",
            parent=self.root,
        )
        if not typed or typed.strip().upper() != confirm_token:
            self._log("[ABORTED] Confirmation did not match — target disk untouched.")
            return

        self.cancel_event.clear()
        self._set_busy(True)
        self._set_progress(0, total_bytes, "Preparing target SSD...")
        self._log("=" * 78)

        def _worker():
            try:
                if mode == "disk" and src_disk is not None:
                    res = clone_series_ssd_drive_to_drive(
                        src_disk=src_disk,
                        dst_disk=dst,
                        total_bytes=total_bytes,
                        verify_after=bool(self.verify_after_var.get()),
                        log_cb=self._log,
                        progress_cb=self._set_progress,
                        cancel_event=self.cancel_event,
                    )
                elif src_img is not None:
                    res = restore_image_to_series_ssd(
                        img_path=src_img,
                        dst_disk=dst,
                        verify_after=bool(self.verify_after_var.get()),
                        log_cb=self._log,
                        progress_cb=self._set_progress,
                        cancel_event=self.cancel_event,
                    )
                else:
                    return
                self._report_copy_result("Clone to Replacement SSD", res)
            except Exception as exc:
                self._log(f"[ERROR] Clone failed: {exc}")
                self.root.after(0, lambda e=str(exc): messagebox.showerror("Clone Error", e))
            finally:
                self._set_busy(False)

        threading.Thread(target=_worker, daemon=True).start()

    def _report_copy_result(self, op_name: str, res, saved_path: str = "") -> None:
        if res.cancelled:
            self._log(f"[CANCELLED] {op_name} stopped at {res.bytes_copied // MIB} / {res.total_bytes // MIB} MiB.")
            self._set_progress(0, 100, "Cancelled")
            return

        self._log(f"[DONE] {op_name}: {res.bytes_copied // MIB} MiB copied.")
        self._log(f"       Source SHA-256 : {res.sha256}")
        if res.verify_sha256:
            self._log(f"       Target SHA-256 : {res.verify_sha256}  ({'MATCH' if res.verified else 'MISMATCH!'})")
        if res.bad_sector_offsets:
            self._log(f"       Bad Sectors    : {len(res.bad_sector_offsets)} unreadable sector(s) zero-filled")
        for w in res.warnings:
            self._log(f"       [WARN] {w}")

        if res.ok and not res.sfbx_area_damaged:
            self._set_progress(100, 100, f"{op_name} Complete (Verified)")
            if saved_path:
                self.root.after(0, lambda p=saved_path: self.src_img_var.set(p))
                msg = (
                    f"Backup saved & verified!\n\nFile: {saved_path}\nSHA-256: {res.sha256}\n\n"
                    "You can now switch Source to 'Saved Raw Backup File' and write it to the replacement SSD."
                )
            else:
                msg = (
                    f"{op_name} completed and verified!\n\n"
                    f"SHA-256: {res.sha256}\n"
                    f"Bad sectors encountered: {len(res.bad_sector_offsets)}\n\n"
                    "Next Step: Install the replacement SSD into the Xbox Series X|S, boot to Troubleshooter, "
                    "and run an Official Offline System Update (OSU1) from an NTFS USB drive."
                )
            self.root.after(0, lambda m=msg: messagebox.showinfo(f"{op_name} Complete", m))
        else:
            self._set_progress(100, 100, f"{op_name} Completed with Warnings")
            warn_str = "\n".join(res.warnings) or "Verification did not pass."
            self.root.after(
                0,
                lambda m=warn_str: messagebox.showwarning(f"{op_name} — Review Warnings", m),
            )
