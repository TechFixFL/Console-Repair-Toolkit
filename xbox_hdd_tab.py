"""Xbox Sub-Tab 4: Xbox One Replacement HDD/SSD Prep, OSU1 Copy & Old-to-New Data Transfer."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

from xbox_one_hdd import (
    LAYOUT_MODE_LABELS,
    PhysicalDiskInfo,
    close_root_after_relaunch,
    compute_xbox_one_layout,
    copy_directory_resilient,
    copy_osu1_package,
    find_mounted_xbox_volumes,
    get_volume_filesystem,
    is_admin,
    list_physical_disks,
    prepare_xbox_one_drive,
    relaunch_as_admin,
    verify_physical_drive_gpt,
)


class XboxOneHddPrepTab:
    """UI panel for Xbox One replacement HDD/SSD preparation, OSU1 staging, and old-to-new drive copy."""

    def __init__(self, parent: ttk.Frame, root: tk.Tk, make_help_button) -> None:
        self.parent = parent
        self.root = root
        self._make_help_button = make_help_button

        self.disks_map: dict[str, PhysicalDiskInfo] = {}
        self.disk_var = tk.StringVar()
        self.layout_label_to_key = {v: k for k, v in LAYOUT_MODE_LABELS.items()}
        self.layout_var = tk.StringVar(value=LAYOUT_MODE_LABELS["standard_auto"])
        self.layout_preview_var = tk.StringVar(value="Select a target disk to preview Xbox One 5-partition layout.")

        # OSU1 state
        self.osu1_src_var = tk.StringVar()
        self.osu1_dst_var = tk.StringVar()
        self.osu1_mode_var = tk.StringVar(value="usb")

        # Old-to-New copy state
        self.copy_sysupd_var = tk.BooleanVar(value=True)
        self.copy_user_var = tk.BooleanVar(value=True)
        self.old_sysupd_var = tk.StringVar()
        self.new_sysupd_var = tk.StringVar()
        self.old_user_var = tk.StringVar()
        self.new_user_var = tk.StringVar()

        # Worker & progress state
        self.busy = False
        self.cancel_event = threading.Event()
        self.status_var = tk.StringVar(value="Idle")

        self._build_ui()
        self.refresh_disks()

    def _build_ui(self) -> None:
        pad = {"padx": 10, "pady": 4}

        # Top Privilege Banner
        admin_ok = is_admin()
        top_bar = ttk.Frame(self.parent)
        top_bar.pack(fill="x", padx=10, pady=(6, 2))

        priv_txt = (
            "Privileges: Administrator (Ready for Disk Prep & GPT Verification)"
            if admin_ok
            else "Privileges: Standard User — Click 'Relaunch as Admin' before wiping/partitioning a drive"
        )
        ttk.Label(
            top_bar,
            text=priv_txt,
            font=("Segoe UI", 9, "bold"),
            foreground="#0f766e" if admin_ok else "#b45309",
        ).pack(side="left")

        self._make_help_button(
            top_bar,
            "xbox_hdd",
            "Xbox Tab 4 Help: Xbox One Replacement HDD Prep & OSU1",
        ).pack(side="right", padx=(6, 0))

        if not admin_ok:
            ttk.Button(
                top_bar,
                text="Relaunch as Administrator",
                command=self._on_relaunch_admin,
            ).pack(side="right", padx=(6, 0))

        # 1. Target Drive & Partition Layout
        card_prep = ttk.LabelFrame(
            self.parent,
            text="1. Prepare Replacement Xbox One HDD / SSD (5 Pure GPT NTFS Partitions + Official Disk & Partition GUIDs)",
            padding=8,
        )
        card_prep.pack(fill="x", **pad)

        r1 = ttk.Frame(card_prep)
        r1.pack(fill="x", pady=(0, 5))
        ttk.Label(r1, text="Target Disk:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.disk_cb = ttk.Combobox(r1, textvariable=self.disk_var, state="readonly", width=62)
        self.disk_cb.pack(side="left", fill="x", expand=True, padx=(6, 6))
        self.disk_cb.bind("<<ComboboxSelected>>", lambda *_: self._update_layout_preview())
        ttk.Button(r1, text="Refresh Disks", command=self.refresh_disks).pack(side="left", padx=(0, 4))
        self.btn_verify = ttk.Button(r1, text="Verify Xbox GPT", command=self._on_verify_gpt)
        self.btn_verify.pack(side="left")

        r2 = ttk.Frame(card_prep)
        r2.pack(fill="x", pady=(0, 5))
        ttk.Label(r2, text="Layout Mode:").pack(side="left")
        layout_cb = ttk.Combobox(
            r2,
            textvariable=self.layout_var,
            values=list(LAYOUT_MODE_LABELS.values()),
            state="readonly",
            width=48,
        )
        layout_cb.pack(side="left", padx=(6, 10))
        layout_cb.bind("<<ComboboxSelected>>", lambda *_: self._update_layout_preview())

        self.btn_prepare = tk.Button(
            r2,
            text="Wipe & Prepare Xbox One Drive...",
            font=("Segoe UI", 9, "bold"),
            bg="#b91c1c",
            fg="white",
            command=self._on_prepare_drive,
        )
        self.btn_prepare.pack(side="left", padx=(0, 6))
        self.btn_cancel = ttk.Button(r2, text="Cancel", command=self._on_cancel, state="disabled")
        self.btn_cancel.pack(side="right")

        ttk.Label(
            card_prep,
            textvariable=self.layout_preview_var,
            font=("Consolas", 8),
            foreground="#1f2937",
        ).pack(anchor="w")

        # 2. Two-Column Helpers: OSU1 Copy | Old-to-New Drive Data Copy
        mid = ttk.Frame(self.parent)
        mid.pack(fill="x", **pad)
        mid.columnconfigure(0, weight=1)
        mid.columnconfigure(1, weight=1)

        # Left Card: OSU1 Copy
        card_osu = ttk.LabelFrame(mid, text="2A. Copy OSU1 ($SystemUpdate) Package", padding=8)
        card_osu.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        o1 = ttk.Frame(card_osu)
        o1.pack(fill="x", pady=(0, 4))
        ttk.Label(o1, text="OSU1 Source:").pack(side="left")
        ttk.Entry(o1, textvariable=self.osu1_src_var, state="readonly").pack(
            side="left", fill="x", expand=True, padx=4
        )
        ttk.Button(o1, text=".zip...", width=7, command=self._browse_osu1_zip).pack(side="left", padx=(0, 2))
        ttk.Button(o1, text="Folder...", width=8, command=self._browse_osu1_folder).pack(side="left")

        o2 = ttk.Frame(card_osu)
        o2.pack(fill="x", pady=(0, 4))
        ttk.Radiobutton(
            o2, text="NTFS USB Stick (\\$SystemUpdate)", value="usb", variable=self.osu1_mode_var
        ).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(
            o2,
            text="Xbox 'System Update' Partition (+ A/B)",
            value="system_update_partition",
            variable=self.osu1_mode_var,
        ).pack(side="left")

        o3 = ttk.Frame(card_osu)
        o3.pack(fill="x")
        ttk.Label(o3, text="Target Drive:").pack(side="left")
        ttk.Entry(o3, textvariable=self.osu1_dst_var, state="readonly").pack(
            side="left", fill="x", expand=True, padx=4
        )
        ttk.Button(o3, text="Browse...", width=8, command=self._browse_osu1_dst).pack(side="left", padx=(0, 4))
        self.btn_copy_osu = tk.Button(
            o3,
            text="Copy OSU1",
            font=("Segoe UI", 9, "bold"),
            bg="#0f766e",
            fg="white",
            command=self._on_copy_osu1,
        )
        self.btn_copy_osu.pack(side="left")

        # Right Card: Old-to-New Drive Data Copy
        card_copy = ttk.LabelFrame(
            mid,
            text="2B. Old-to-New Drive Data Copy (Bad-Sector Resilient)",
            padding=8,
        )
        card_copy.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        c1 = ttk.Frame(card_copy)
        c1.pack(fill="x", pady=(0, 4))
        ttk.Checkbutton(c1, text="System Update", variable=self.copy_sysupd_var, width=15).pack(side="left")
        ttk.Entry(c1, textvariable=self.old_sysupd_var, width=16).pack(side="left", fill="x", expand=True, padx=2)
        ttk.Button(c1, text="Old...", width=6, command=lambda: self._pick_dir(self.old_sysupd_var, "Select OLD 'System Update'")).pack(side="left", padx=(0, 4))
        ttk.Label(c1, text="->").pack(side="left")
        ttk.Entry(c1, textvariable=self.new_sysupd_var, width=16).pack(side="left", fill="x", expand=True, padx=2)
        ttk.Button(c1, text="New...", width=6, command=lambda: self._pick_dir(self.new_sysupd_var, "Select NEW 'System Update'")).pack(side="left")

        c2 = ttk.Frame(card_copy)
        c2.pack(fill="x", pady=(0, 5))
        ttk.Checkbutton(c2, text="User Content", variable=self.copy_user_var, width=15).pack(side="left")
        ttk.Entry(c2, textvariable=self.old_user_var, width=16).pack(side="left", fill="x", expand=True, padx=2)
        ttk.Button(c2, text="Old...", width=6, command=lambda: self._pick_dir(self.old_user_var, "Select OLD 'User Content'")).pack(side="left", padx=(0, 4))
        ttk.Label(c2, text="->").pack(side="left")
        ttk.Entry(c2, textvariable=self.new_user_var, width=16).pack(side="left", fill="x", expand=True, padx=2)
        ttk.Button(c2, text="New...", width=6, command=lambda: self._pick_dir(self.new_user_var, "Select NEW 'User Content'")).pack(side="left")

        c3 = ttk.Frame(card_copy)
        c3.pack(fill="x")
        ttk.Button(
            c3, text="Auto-Fill Mounted New Volumes", command=self._auto_fill_mounted
        ).pack(side="left", padx=(0, 6))
        self.btn_copy_old = tk.Button(
            c3,
            text="Copy Old -> New",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            command=self._on_copy_old_to_new,
        )
        self.btn_copy_old.pack(side="right")

        # 3. Progress Bar
        prog = ttk.Frame(self.parent)
        prog.pack(fill="x", **pad)
        self.progress = ttk.Progressbar(prog, mode="determinate", maximum=100)
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 10))
        ttk.Label(prog, textvariable=self.status_var, font=("Segoe UI", 9, "bold"), width=40).pack(side="right")

        # 4. Activity Log
        frame_log = ttk.LabelFrame(self.parent, text="3. Xbox One HDD Preparation & Transfer Log", padding=6)
        frame_log.pack(fill="both", expand=True, **pad)

        self.log_box = scrolledtext.ScrolledText(
            frame_log,
            font=("Consolas", 9),
            state="disabled",
            wrap="word",
            bg="#f8f9fa",
        )
        self.log_box.pack(fill="both", expand=True)
        self._log(
            "[INIT] Xbox One Replacement HDD / SSD Prep ready (supports 500 GB / 1 TB / 2 TB Standard + Non-Standard).\n"
            "[SAFETY] Windows OS/Boot drives (C:) are hard-blocked and can never be selected for wiping."
        )

    def _log(self, msg: str) -> None:
        def _append():
            self.log_box.config(state="normal")
            self.log_box.insert(tk.END, msg + "\n")
            self.log_box.see(tk.END)
            self.log_box.config(state="disabled")

        self.root.after(0, _append)

    def _set_progress(self, pct: int, label: str) -> None:
        self.root.after(
            0,
            lambda: (
                self.progress.configure(value=max(0, min(100, pct))),
                self.status_var.set(label),
            ),
        )

    def _set_busy(self, busy: bool, status: str = "") -> None:
        self.busy = busy

        def _apply():
            state = "disabled" if busy else "normal"
            self.btn_prepare.config(state=state)
            self.btn_verify.config(state=state)
            self.btn_copy_osu.config(state=state)
            self.btn_copy_old.config(state=state)
            self.btn_cancel.config(state="normal" if busy else "disabled")
            if status:
                self.status_var.set(status)
            if not busy:
                self.progress["value"] = 0

        self.root.after(0, _apply)

    def _on_cancel(self) -> None:
        if self.busy:
            self.cancel_event.set()
            self._log("[CANCEL] Cancel requested — stopping safely...")

    def _on_relaunch_admin(self) -> None:
        if messagebox.askyesno(
            "Relaunch as Administrator",
            "Windows requires Administrator privileges to partition drives and write Xbox One GPT GUIDs.\n\n"
            "Relaunch Console Repair Toolkit as Administrator now?",
        ):
            if relaunch_as_admin():
                close_root_after_relaunch(self.root)
            else:
                messagebox.showerror("UAC Cancelled", "Administrator elevation was cancelled or blocked.")

    def refresh_disks(self) -> None:
        self.disk_var.set("Scanning physical disks...")

        def _safe_ui(fn):
            try:
                self.root.after(0, fn)
            except (tk.TclError, RuntimeError):
                pass

        def _worker():
            try:
                disks = list_physical_disks()
            except Exception as exc:
                self._log(f"[WARN] Could not enumerate physical disks: {exc}")
                _safe_ui(lambda: (self.disk_cb.configure(values=[]), self.disk_var.set("")))
                return

            disks.sort(key=lambda d: (d.is_protected_os_disk, d.bus_type.upper() != "USB", d.number))

            def _apply():
                try:
                    if not self.disk_cb.winfo_exists():
                        return
                except tk.TclError:
                    return
                self.disks_map.clear()
                labels: list[str] = []
                for d in disks:
                    lbl = d.display_label()
                    self.disks_map[lbl] = d
                    labels.append(lbl)
                self.disk_cb["values"] = labels
                non_os = [lbl for lbl in labels if not self.disks_map[lbl].is_protected_os_disk]
                if non_os:
                    self.disk_var.set(non_os[0])
                elif labels:
                    self.disk_var.set(labels[0])
                else:
                    self.disk_var.set("")
                self._update_layout_preview()

            _safe_ui(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _get_selected_disk(self) -> PhysicalDiskInfo | None:
        return self.disks_map.get(self.disk_var.get())

    def _update_layout_preview(self) -> None:
        disk = self._get_selected_disk()
        if disk is None:
            self.layout_preview_var.set("No disk selected.")
            return
        if disk.is_protected_os_disk:
            self.layout_preview_var.set(
                f"PROTECTED OS DISK (Disk {disk.number}) — Wiping is hard-blocked. Connect target Xbox drive via USB/SATA."
            )
            return
        mode = self.layout_label_to_key.get(self.layout_var.get(), "standard_auto")
        try:
            layout = compute_xbox_one_layout(disk.size_bytes, mode=mode)
            user_gib = layout.partitions[1].size_gib
            note = "  [Non-Standard]" if not layout.is_standard else ""
            self.layout_preview_var.set(
                f"Plan: {layout.mode_label}{note}  |  User Content: {user_gib:.0f} GiB  |  Disk GUID: {layout.disk_guid}"
            )
        except ValueError as exc:
            self.layout_preview_var.set(f"Incompatible: {exc}")

    def _on_verify_gpt(self) -> None:
        if self.busy:
            return
        disk = self._get_selected_disk()
        if disk is None:
            messagebox.showwarning("No Disk Selected", "Select a physical disk first.")
            return
        if not is_admin():
            messagebox.showwarning(
                "Administrator Required",
                "Reading raw GPT headers requires Administrator privileges. Click 'Relaunch as Administrator' above.",
            )
            return
        self._set_busy(True, f"Verifying Disk {disk.number} GPT...")

        def _worker():
            try:
                res = verify_physical_drive_gpt(disk.number, sector_size=disk.logical_sector_size or 512)
                self._log(
                    f"[VERIFY] Disk {disk.number} ({disk.friendly_name}) -> {'VALID XBOX ONE GPT' if res.ok else 'INVALID / NON-XBOX GPT'}\n"
                    f"         Disk GUID : {res.disk_guid} ({res.disk_guid_label})\n"
                    f"         CRCs      : Primary={'OK' if res.primary_crc_ok else 'BAD'} | Backup={'OK' if res.backup_crc_ok else 'BAD'}"
                )
                for line in res.partition_checks:
                    self._log(line)
                for err in res.errors:
                    self._log(f"  [ERR] {err}")
                self.root.after(
                    0,
                    lambda: (
                        messagebox.showinfo(
                            "Xbox One GPT Verified",
                            f"Disk {disk.number} matches Xbox One GPT specs!\n\n"
                            f"Disk GUID: {res.disk_guid} ({res.disk_guid_label})\n"
                            f"Partitions: {res.partition_count}/5 valid\n"
                            f"Primary & Backup CRCs: OK",
                        )
                        if res.ok
                        else messagebox.showwarning(
                            "Not a Valid Xbox One GPT",
                            f"Disk {disk.number} failed Xbox One GPT verification:\n\n" + "\n".join(res.errors[:6]),
                        )
                    ),
                )
            except Exception as exc:
                self._log(f"[ERROR] {exc}")
                self.root.after(0, lambda: messagebox.showerror("Verify Error", str(exc)))
            finally:
                self._set_busy(False, "Idle")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_prepare_drive(self) -> None:
        if self.busy:
            return
        disk = self._get_selected_disk()
        if disk is None:
            messagebox.showwarning("No Disk Selected", "Connect and select your target Xbox One drive first.")
            return
        if disk.is_protected_os_disk:
            messagebox.showerror(
                "Protected OS Disk Blocked",
                f"Disk {disk.number} ({disk.friendly_name}) is a Windows System/Boot drive and CANNOT be wiped.",
            )
            return
        if not is_admin():
            self._on_relaunch_admin()
            return

        mode = self.layout_label_to_key.get(self.layout_var.get(), "standard_auto")
        try:
            layout = compute_xbox_one_layout(disk.size_bytes, mode=mode)
        except ValueError as exc:
            messagebox.showerror("Layout Incompatible", str(exc))
            return

        expected_token = f"DISK {disk.number}"
        confirm = simpledialog.askstring(
            "CONFIRM PERMANENT DRIVE WIPE",
            f"ALL DATA on the following drive will be PERMANENTLY ERASED:\n\n"
            f"  Disk {disk.number}: {disk.friendly_name}\n"
            f"  Size : {disk.size_gb_decimal:.1f} GB ({disk.bus_type})\n"
            f"  Plan : {layout.mode_label}\n"
            f"  GUID : {layout.disk_guid}\n\n"
            f"Type  {expected_token}  below to confirm:",
            parent=self.root,
        )
        if not confirm or confirm.strip().upper() != expected_token:
            self._log("[ABORT] Drive wipe cancelled (confirmation did not match).")
            return

        self.cancel_event.clear()
        self._set_busy(True, f"Preparing Disk {disk.number}...")

        def _worker():
            try:
                built_layout, _ver, mounted = prepare_xbox_one_drive(
                    disk,
                    mode=mode,
                    log_cb=self._log,
                    progress_cb=self._set_progress,
                )

                def _after_ok():
                    self.refresh_disks()
                    if "System Update" in mounted:
                        self.new_sysupd_var.set(mounted["System Update"])
                        if self.osu1_mode_var.get() == "system_update_partition":
                            self.osu1_dst_var.set(mounted["System Update"])
                    if "User Content" in mounted:
                        self.new_user_var.set(mounted["User Content"])
                    mount_summary = "\n".join(f"  {k}: {v}" for k, v in mounted.items()) or "  (Assign letters in Disk Management if hidden)"
                    messagebox.showinfo(
                        "Xbox One Drive Ready",
                        f"Disk {disk.number} prepared & verified as {built_layout.mode_label}!\n\n"
                        f"Disk GUID: {built_layout.disk_guid}\n"
                        f"Mounted Volumes:\n{mount_summary}\n\n"
                        "Next: Copy OSU1 ($SystemUpdate) to an NTFS USB stick (or copy old drive files in 2B).",
                    )

                self.root.after(0, _after_ok)
            except Exception as exc:
                self._log(f"[ERROR] {exc}")
                self.root.after(0, lambda: messagebox.showerror("Drive Preparation Failed", str(exc)))
            finally:
                self._set_busy(False, "Idle")

        threading.Thread(target=_worker, daemon=True).start()

    # =========================================================================
    # OSU1 & OLD-TO-NEW COPY HANDLERS
    # =========================================================================
    def _browse_osu1_zip(self) -> None:
        p = filedialog.askopenfilename(
            title="Select Microsoft OSU1.zip",
            filetypes=[("ZIP Archives", "*.zip"), ("All Files", "*.*")],
        )
        if p:
            self.osu1_src_var.set(p)

    def _browse_osu1_folder(self) -> None:
        p = filedialog.askdirectory(title="Select Extracted $SystemUpdate Folder (or Parent Folder)")
        if p:
            self.osu1_src_var.set(p)

    def _browse_osu1_dst(self) -> None:
        p = filedialog.askdirectory(title="Select Target USB Drive Root or Xbox 'System Update' Drive")
        if p:
            self.osu1_dst_var.set(p)

    def _pick_dir(self, var: tk.StringVar, title: str) -> None:
        p = filedialog.askdirectory(title=title)
        if p:
            var.set(p)

    def _auto_fill_mounted(self) -> None:
        vols = find_mounted_xbox_volumes()
        if not vols:
            messagebox.showinfo(
                "No Xbox Volumes Mounted",
                "No mounted partitions labeled 'System Update' or 'User Content' were found.",
            )
            return
        if "System Update" in vols:
            self.new_sysupd_var.set(vols["System Update"])
            if self.osu1_mode_var.get() == "system_update_partition":
                self.osu1_dst_var.set(vols["System Update"])
        if "User Content" in vols:
            self.new_user_var.set(vols["User Content"])
        self._log("[AUTO] Detected mounted Xbox One volumes: " + ", ".join(f"{k}={v}" for k, v in vols.items()))

    def _on_copy_osu1(self) -> None:
        if self.busy:
            return
        src = self.osu1_src_var.get().strip()
        dst = self.osu1_dst_var.get().strip()
        if not src or not dst:
            messagebox.showwarning("Missing Path", "Select both an OSU1 source (.zip or folder) and a target drive.")
            return
        mode = self.osu1_mode_var.get()
        dst_path = Path(dst)
        if mode == "usb":
            fs = get_volume_filesystem(dst_path)
            if fs and fs != "NTFS":
                if not messagebox.askyesno(
                    "Non-NTFS USB Warning",
                    f"Target drive {dst} is formatted as {fs}.\n\n"
                    "Xbox One Offline System Update REQUIRES an NTFS-formatted USB drive (FAT32/exFAT will fail).\n"
                    "Continue copying anyway?",
                    icon="warning",
                ):
                    return

        self.cancel_event.clear()
        self._set_busy(True, "Copying OSU1 files...")

        def _worker():
            try:
                count = copy_osu1_package(
                    Path(src),
                    dst_path,
                    target_mode=mode,
                    log_cb=self._log,
                    progress_cb=self._set_progress,
                    cancel_check=self.cancel_event.is_set,
                )
                self.root.after(
                    0,
                    lambda: messagebox.showinfo(
                        "OSU1 Copy Complete",
                        f"Successfully staged {count} OSU1 file(s) into:\n{dst}",
                    ),
                )
            except InterruptedError as exc:
                self._log(f"[CANCELLED] {exc}")
            except Exception as exc:
                self._log(f"[ERROR] {exc}")
                self.root.after(0, lambda: messagebox.showerror("OSU1 Copy Error", str(exc)))
            finally:
                self._set_busy(False, "Idle")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_copy_old_to_new(self) -> None:
        if self.busy:
            return
        jobs: list[tuple[str, Path, Path]] = []
        if self.copy_sysupd_var.get():
            o, n = self.old_sysupd_var.get().strip(), self.new_sysupd_var.get().strip()
            if not o or not n:
                messagebox.showwarning("Missing System Update Paths", "Select both Old and New 'System Update' folders (or uncheck System Update).")
                return
            jobs.append(("System Update", Path(o), Path(n)))
        if self.copy_user_var.get():
            o, n = self.old_user_var.get().strip(), self.new_user_var.get().strip()
            if not o or not n:
                messagebox.showwarning("Missing User Content Paths", "Select both Old and New 'User Content' folders (or uncheck User Content).")
                return
            jobs.append(("User Content", Path(o), Path(n)))
        if not jobs:
            messagebox.showwarning("Nothing Selected", "Check at least one partition (System Update or User Content) to copy.")
            return

        self.cancel_event.clear()
        self._set_busy(True, "Copying Old -> New drive...")

        def _worker():
            summary_lines: list[str] = []
            try:
                for label, src_p, dst_p in jobs:
                    copied, nbytes, errs = copy_directory_resilient(
                        src_p,
                        dst_p,
                        label=label,
                        log_cb=self._log,
                        progress_cb=self._set_progress,
                        cancel_check=self.cancel_event.is_set,
                    )
                    summary_lines.append(
                        f"{label}: {copied:,} files ({nbytes / (1024 * 1024):.1f} MB), {len(errs)} skipped"
                    )
                self.root.after(
                    0,
                    lambda: messagebox.showinfo(
                        "Old-to-New Copy Complete",
                        "Data transfer finished:\n\n" + "\n".join(summary_lines),
                    ),
                )
            except InterruptedError as exc:
                self._log(f"[CANCELLED] {exc}")
            except Exception as exc:
                self._log(f"[ERROR] {exc}")
                self.root.after(0, lambda: messagebox.showerror("Copy Error", str(exc)))
            finally:
                self._set_busy(False, "Idle")

        threading.Thread(target=_worker, daemon=True).start()
