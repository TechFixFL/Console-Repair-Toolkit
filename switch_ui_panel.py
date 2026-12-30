"""Nintendo Switch & Switch 2 Main Tab Panel (3 Sub-Tabs: Fault Wizard, Tegra APX/USB Detector, Error Codes)."""

from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from urllib.parse import quote_plus

from switch_diag_core import (
    SWITCH_ERROR_CODES,
    SWITCH_FAULT_SCENARIOS,
    SWITCH_MODELS,
    SwitchErrorCode,
    SwitchFaultScenario,
    SwitchUsbStatus,
    detect_switch_apx_devices,
    format_switch_checklist_report,
    get_scenarios_for_model,
)


class SwitchSuitePanel:
    """Encapsulates the 3 Nintendo Switch diagnostic sub-tabs."""

    def __init__(
        self,
        parent: ttk.Frame,
        root: tk.Tk,
        ask_save_path,
        make_help_button,
        get_job_prefix,
        on_open_dmm_chart,
        on_popout_ic,
    ) -> None:
        self.parent = parent
        self.root = root
        self._ask_save_path = ask_save_path
        self._make_help_button = make_help_button
        self._get_job_prefix = get_job_prefix
        self._on_open_dmm_chart = on_open_dmm_chart
        self._on_popout_ic = on_popout_ic

        # Sub-tab 1: Fault Wizard state
        self.model_var = tk.StringVar(value=SWITCH_MODELS[0])
        self.scenario_map: dict[str, SwitchFaultScenario] = {s.title: s for s in SWITCH_FAULT_SCENARIOS}
        self.scenario_var = tk.StringVar(value=SWITCH_FAULT_SCENARIOS[0].title)
        self.current_scenario: SwitchFaultScenario = SWITCH_FAULT_SCENARIOS[0]

        # Sub-tab 2: APX / RCM & Switch 2 USB Detector state
        self.apx_monitoring = False
        self._apx_after_id: str | None = None
        self._apx_scanning = False
        self.apx_badge_var = tk.StringVar(value="IDLE — Click 'Scan USB Now' or 'Start Live Monitor'")
        self.apx_detail_var = tk.StringVar(
            value="Connect a Switch 1 or Switch 2 (BEE-001) via USB-C to test for NVIDIA Tegra APX/RCM (VID_0955) "
            "or Nintendo Horizon OS USB (VID_057E). On Switch 2, test BOTH Top and Bottom USB-C ports."
        )

        # Sub-tab 3: Error Code Lookup state
        self.err_query_var = tk.StringVar()
        self.err_gen_var = tk.StringVar(value="All")
        self.displayed_errors: list[SwitchErrorCode] = []

        self._build_ui()
        self._on_model_changed()
        self._refresh_error_table()

    def stop_monitors(self) -> None:
        self.apx_monitoring = False
        if self._apx_after_id is not None:
            try:
                self.root.after_cancel(self._apx_after_id)
            except Exception:
                pass
            self._apx_after_id = None

    def get_active_help_section(self) -> str:
        sel = self.notebook.select()
        if sel == str(self.tab_apx):
            return "switch_apx"
        return "switch_diag"

    def _build_ui(self) -> None:
        self.notebook = ttk.Notebook(self.parent)
        self.notebook.pack(fill="both", expand=True, padx=4, pady=4)

        self.tab_wizard = ttk.Frame(self.notebook)
        self.tab_apx = ttk.Frame(self.notebook)
        self.tab_errors = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_wizard, text="  1. Fault & Current-Draw Wizard  ")
        self.notebook.add(self.tab_apx, text="  2. Tegra APX / Switch 2 USB Detector  ")
        self.notebook.add(self.tab_errors, text="  3. Switch / Switch 2 Error Codes  ")

        self._build_wizard_tab()
        self._build_apx_tab()
        self._build_errors_tab()

    # =========================================================================
    # SUB-TAB 1: USB-C CURRENT-DRAW & SYMPTOM DIAGNOSTIC WIZARD
    # =========================================================================
    def _build_wizard_tab(self) -> None:
        pad = {"padx": 10, "pady": 4}

        top = ttk.LabelFrame(
            self.tab_wizard,
            text="1. Select Switch Model & USB-C Ammeter Current Draw / Screen Symptom",
            padding=8,
        )
        top.pack(fill="x", **pad)

        r1 = ttk.Frame(top)
        r1.pack(fill="x", pady=(0, 6))
        ttk.Label(r1, text="Console Model:", font=("Segoe UI", 9, "bold")).pack(side="left")
        m_cb = ttk.Combobox(r1, textvariable=self.model_var, values=SWITCH_MODELS, state="readonly", width=26)
        m_cb.pack(side="left", padx=(6, 14))
        m_cb.bind("<<ComboboxSelected>>", lambda *_: self._on_model_changed())

        ttk.Label(r1, text="Symptom / Draw:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.scenario_cb = ttk.Combobox(
            r1,
            textvariable=self.scenario_var,
            values=list(self.scenario_map.keys()),
            state="readonly",
            width=54,
        )
        self.scenario_cb.pack(side="left", fill="x", expand=True, padx=(6, 8))
        self.scenario_cb.bind("<<ComboboxSelected>>", lambda *_: self._on_scenario_changed())

        self._make_help_button(
            r1,
            "switch_diag",
            "Nintendo Switch & Switch 2 Help: Current-Draw Wizard, Diode Charts & Error Codes",
        ).pack(side="right")

        # Two-column body: Bench Checklist | Quick DMM & IC Launchers
        body = ttk.Frame(self.tab_wizard)
        body.pack(fill="both", expand=True, **pad)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = ttk.LabelFrame(body, text="2. Ranked Suspects & Step-by-Step Bench Checks", padding=8)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.wizard_box = scrolledtext.ScrolledText(
            left, font=("Consolas", 9), state="disabled", wrap="word", bg="#f8f9fa"
        )
        self.wizard_box.pack(fill="both", expand=True)

        right = ttk.LabelFrame(body, text="3. One-Click Bench Actions", padding=8)
        right.grid(row=0, column=1, sticky="nsew")

        ttk.Label(right, text="Open Chart in DMM Tab:", font=("Segoe UI", 9, "bold")).pack(
            anchor="w", pady=(0, 4)
        )
        self.btn_open_rec_dmm = tk.Button(
            right,
            text="Open Recommended DMM Chart ->",
            font=("Segoe UI", 9, "bold"),
            bg="#0f766e",
            fg="white",
            command=self._open_recommended_dmm,
        )
        self.btn_open_rec_dmm.pack(fill="x", pady=(0, 6))

        self.dmm_btn_frame = ttk.Frame(right)
        self.dmm_btn_frame.pack(fill="x", pady=(0, 12))

        ttk.Label(right, text="Pop Out Suspect IC Pinout:", font=("Segoe UI", 9, "bold")).pack(
            anchor="w", pady=(0, 4)
        )
        self.ic_btn_frame = ttk.Frame(right)
        self.ic_btn_frame.pack(fill="x", pady=(0, 12))

        ttk.Separator(right, orient="horizontal").pack(fill="x", pady=(0, 10))
        ttk.Button(right, text="Export Bench Checklist (.txt)", command=self._export_wizard_txt).pack(fill="x")

    def _on_model_changed(self) -> None:
        model = self.model_var.get()
        matching = get_scenarios_for_model(model)
        titles = [s.title for s in matching]
        self.scenario_cb.configure(values=titles)
        if self.scenario_var.get() not in titles and titles:
            self.scenario_var.set(titles[0])
        self._rebuild_dmm_quick_buttons(model)
        self._on_scenario_changed()

    def _rebuild_dmm_quick_buttons(self, model: str) -> None:
        for w in self.dmm_btn_frame.winfo_children():
            w.destroy()
        if "Switch 2" in model:
            buttons = [
                ("Switch 2 USB-C 24-Pin Breakout ->", "switch2_usbc24_diode"),
                ("Switch 2 Power / Charging Rails ->", "switch2_power_ic_diode"),
                ("Switch 1 USB-C 24-Pin (Ref) ->", "switch_usbc24_diode"),
            ]
        else:
            buttons = [
                ("USB-C 24-Pin Diode Chart ->", "switch_usbc24_diode"),
                ("M92T36 / BQ / P13USB Rails ->", "switch_power_ic_diode"),
                ("OLED eMMC (DAT0/CMD/CLK/RST) ->", "switch_oled_emmc_diode"),
            ]
        for lbl, tid in buttons:
            ttk.Button(
                self.dmm_btn_frame,
                text=lbl,
                command=lambda t=tid: self._on_open_dmm_chart(t),
            ).pack(fill="x", pady=2)
        if "Switch 2" in model:
            ttk.Button(
                self.dmm_btn_frame,
                text="MAX77801 (+7780) Photo & Pins ->",
                command=lambda: self._on_popout_ic("switch2_max77801"),
            ).pack(fill="x", pady=2)

    def _on_scenario_changed(self) -> None:
        sc = self.scenario_map.get(self.scenario_var.get())
        if sc is None:
            return
        self.current_scenario = sc
        model = self.model_var.get()

        lines = [
            f"MODEL   : {model}",
            f"SYMPTOM : {sc.title}",
            "=" * 72,
            "RANKED SUSPECT COMPONENTS:",
        ]
        for idx, s in enumerate(sc.suspects, start=1):
            lines.append(f"  {idx}. {s}")
        lines.append("")
        lines.append("RECOMMENDED BENCH STEPS:")
        for chk in sc.checks:
            lines.append(f"  {chk}")
        if "OLED" in model and sc.oled_note:
            lines.append(f"\n[OLED NOTE] {sc.oled_note}")
        if "Lite" in model and sc.lite_note:
            lines.append(f"\n[LITE NOTE] {sc.lite_note}")
        if "Switch 2" in model and sc.switch2_note:
            lines.append(f"\n[SWITCH 2 NOTE] {sc.switch2_note}")

        self.wizard_box.config(state="normal")
        self.wizard_box.delete("1.0", tk.END)
        self.wizard_box.insert("1.0", "\n".join(lines))
        self.wizard_box.config(state="disabled")

        # Populate suspect IC pop-out buttons dynamically
        for w in self.ic_btn_frame.winfo_children():
            w.destroy()
        ic_names = {
            "switch_m92t36": "Pop Out M92T36 (USB-C PD)",
            "switch_bq24193": "Pop Out BQ24193 (Charger)",
            "switch_p13usb": "Pop Out P13USB (Video/USB)",
            "switch_max77620": "Pop Out MAX77620 (PMIC)",
            "switch_max17050": "Pop Out MAX17050 (Fuel Gauge)",
            "switch_cyw4356": "Pop Out CYW4356 (Wi-Fi/BT)",
            "switch2_cp10359at": "Pop Out CP10359AT (Switch 2 PD)",
            "switch2_max77986": "Pop Out MAX77986 (Switch 2 Chg)",
            "switch2_max77851": "Pop Out MAX77851SAWJ (Main PMIC)",
            "switch2_da9092": "Pop Out DA9092 (Sec. PMIC)",
            "switch2_max77801": "Pop Out MAX77801 (+7780 Photo)",
            "switch2_mt3681": "Pop Out MT3681 (Switch 2 Wi-Fi 6)",
        }
        for ic_id in sc.ic_ids:
            if "Lite" in model and ic_id == "switch_p13usb":
                continue
            lbl = ic_names.get(ic_id, f"Pop Out {ic_id}")
            ttk.Button(
                self.ic_btn_frame,
                text=lbl,
                command=lambda cid=ic_id: self._on_popout_ic(cid),
            ).pack(fill="x", pady=2)

    def _open_recommended_dmm(self) -> None:
        self._on_open_dmm_chart(self.current_scenario.dmm_template_id)

    def _export_wizard_txt(self) -> None:
        out_path = self._ask_save_path(
            title="Save Nintendo Switch Bench Checklist (TXT)",
            suffix="Switch_Diag_Checklist",
            ext=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            fallback_stem="Switch",
        )
        if not out_path:
            return
        rep = format_switch_checklist_report(
            self.model_var.get(),
            self.current_scenario,
            customer_prefix=self._get_job_prefix(),
        )
        Path(out_path).write_text(rep, encoding="utf-8")
        messagebox.showinfo("Export Complete", f"Saved Switch checklist to:\n{out_path}")

    # =========================================================================
    # SUB-TAB 2: LIVE TEGRA APX / RCM USB DETECTOR
    # =========================================================================
    def _build_apx_tab(self) -> None:
        pad = {"padx": 10, "pady": 6}

        ctrl = ttk.LabelFrame(
            self.tab_apx,
            text="1. Tegra APX / RCM & Switch 2 USB Detection (Standard USB-C Cable — No Extra Hardware Required)",
            padding=10,
        )
        ctrl.pack(fill="x", **pad)

        row = ttk.Frame(ctrl)
        row.pack(fill="x")
        tk.Button(
            row,
            text="Scan USB Now",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            command=self.scan_apx_once,
        ).pack(side="left", padx=(0, 8))

        self.btn_apx_live = tk.Button(
            row,
            text="Start Live Monitor (2s)",
            font=("Segoe UI", 9, "bold"),
            bg="#0f766e",
            fg="white",
            command=self._toggle_apx_monitor,
        )
        self.btn_apx_live.pack(side="left", padx=(0, 12))

        ttk.Button(
            row,
            text="OLED eMMC Chart ->",
            command=lambda: self._on_open_dmm_chart("switch_oled_emmc_diode"),
        ).pack(side="left", padx=(0, 6))

        ttk.Button(
            row,
            text="Switch 2 Power Rails ->",
            command=lambda: self._on_open_dmm_chart("switch2_power_ic_diode"),
        ).pack(side="left")

        self._make_help_button(
            row,
            "switch_apx",
            "Tegra APX / RCM & Switch 2 USB Detector Help",
        ).pack(side="right")

        # Big colored status indicator
        self.apx_badge = tk.Label(
            self.tab_apx,
            textvariable=self.apx_badge_var,
            font=("Consolas", 13, "bold"),
            bg="#1e293b",
            fg="#e2e8f0",
            pady=14,
            relief="sunken",
            borderwidth=2,
        )
        self.apx_badge.pack(fill="x", padx=10, pady=(4, 6))

        info_box = ttk.LabelFrame(self.tab_apx, text="2. Bench Interpretation & Detected USB Devices", padding=10)
        info_box.pack(fill="both", expand=True, **pad)

        ttk.Label(
            info_box,
            textvariable=self.apx_detail_var,
            font=("Segoe UI", 10, "bold"),
            wraplength=1040,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        self.apx_log = scrolledtext.ScrolledText(
            info_box, height=10, font=("Consolas", 9), state="disabled", wrap="word", bg="#f8f9fa"
        )
        self.apx_log.pack(fill="both", expand=True)
        self._append_apx_log(
            "[WHY THIS TEST MATTERS FOR SWITCH 1 & SWITCH 2 REPAIRS]\n"
            "• SWITCH 1 (HAC/HDH/HEG): A black-screen Switch stuck at ~0.42A that enumerates as NVIDIA APX\n"
            "  (VID_0955 PID_7321) proves the Tegra APU, MAX77620 PMIC, DRAM, and USB-C D+/D- lines are ALIVE!\n"
            "  Stop chasing M92T36/BQ24193 and inspect eMMC NAND or OLED CMD/DAT0 lines.\n"
            "• SWITCH 2 (BEE-001 / GMLX30-A1): Test BOTH Top and Bottom USB-C ports independently! If VID_057E\n"
            "  enumerates on one port and not the other, you immediately isolate a damaged USB-C port or trace.\n"
            "• NORMAL OS USB (VID_057E): Console booted into Horizon OS — if screen is black, check LCD/backlight\n"
            "  FPC, display rails, or TV dock output (Bottom port only on Switch 2)."
        )

    def _append_apx_log(self, msg: str) -> None:
        self.apx_log.config(state="normal")
        self.apx_log.insert(tk.END, msg + "\n")
        self.apx_log.see(tk.END)
        self.apx_log.config(state="disabled")

    def _toggle_apx_monitor(self) -> None:
        if self.apx_monitoring:
            self.stop_monitors()
            self.btn_apx_live.config(text="Start Live Monitor (2s)", bg="#0f766e")
            self._append_apx_log("[INFO] Live USB monitor stopped.")
        else:
            self.apx_monitoring = True
            self.btn_apx_live.config(text="Stop Live Monitor", bg="#b91c1c")
            self._append_apx_log("[INFO] Live USB monitor started (polling every 2s)...")
            self._apx_poll_tick()

    def _apx_poll_tick(self) -> None:
        if not self.apx_monitoring:
            return
        self.scan_apx_once()
        self._apx_after_id = self.root.after(2000, self._apx_poll_tick)

    def scan_apx_once(self) -> None:
        if self._apx_scanning:
            return
        self._apx_scanning = True

        def _worker():
            try:
                res = detect_switch_apx_devices()
                try:
                    if self.root.winfo_exists():
                        self.root.after(0, lambda r=res: self._apply_apx_result(r))
                except tk.TclError:
                    pass
            finally:
                self._apx_scanning = False

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_apx_result(self, res: SwitchUsbStatus) -> None:
        self.apx_badge_var.set(res.headline)
        self.apx_detail_var.set(res.detail)
        if res.state == "APX_RCM":
            self.apx_badge.config(bg="#065f46", fg="#ecfdf5")
            for d in res.devices:
                self._append_apx_log(f"[APX] {d}")
        elif res.state == "NORMAL_SWITCH":
            self.apx_badge.config(bg="#1d4ed8", fg="#eff6ff")
            for d in res.devices:
                self._append_apx_log(f"[OS ] {d}")
        elif res.state == "ERROR":
            self.apx_badge.config(bg="#991b1b", fg="#fef2f2")
        else:
            self.apx_badge.config(bg="#1e293b", fg="#cbd5e1")

    # =========================================================================
    # SUB-TAB 3: SWITCH ERROR CODES & SOLID SCREEN LOOKUP
    # =========================================================================
    def _build_errors_tab(self) -> None:
        pad = {"padx": 10, "pady": 4}

        top = ttk.LabelFrame(self.tab_errors, text="1. Search Nintendo Switch & Switch 2 Error Codes / Screens", padding=8)
        top.pack(fill="x", **pad)
        ttk.Label(top, text="Filter (Code or Symptom):").pack(side="left")
        ttk.Entry(top, textvariable=self.err_query_var, width=28).pack(side="left", padx=(6, 12))
        self.err_query_var.trace_add("write", lambda *_: self._refresh_error_table())
        ttk.Label(top, text="Console:").pack(side="left")
        for g in ("All", "Switch 1", "Switch 2"):
            ttk.Radiobutton(
                top,
                text=g,
                value=g,
                variable=self.err_gen_var,
                command=self._refresh_error_table,
            ).pack(side="left", padx=4)
        ttk.Label(top, text="Right-click any row to Copy, Search, or Pop Out IC", font=("Segoe UI", 8), foreground="#4b5563").pack(side="right")

        tbl_frame = ttk.LabelFrame(self.tab_errors, text="2. Switch & Switch 2 Hardware Error Code Reference", padding=6)
        tbl_frame.pack(fill="both", expand=True, **pad)
        tw = ttk.Frame(tbl_frame)
        tw.pack(fill="both", expand=True)

        cols = ("code", "gen", "subsys", "summary", "checks")
        self.err_tree = ttk.Treeview(tw, columns=cols, show="headings", selectmode="browse")
        for col, title, width, anchor in [
            ("code", "Error / Symptom", 125, "center"),
            ("gen", "Console", 80, "center"),
            ("subsys", "Subsystem", 130, "center"),
            ("summary", "Meaning", 270, "w"),
            ("checks", "Bench Repair Checks", 400, "w"),
        ]:
            self.err_tree.heading(col, text=title)
            self.err_tree.column(col, width=width, minwidth=55, anchor=anchor, stretch=(col == "checks"))

        self.err_tree.tag_configure("fatal", background="#fde8e8")
        self.err_tree.tag_configure("storage", background="#fef3c7")
        self.err_tree.tag_configure("wireless", background="#ffedd5")
        self.err_tree.tag_configure("hardware", background="#e0e7ff")
        self.err_tree.tag_configure("screen", background="#f3e8ff")

        vsb = ttk.Scrollbar(tw, orient="vertical", command=self.err_tree.yview)
        self.err_tree.configure(yscrollcommand=vsb.set)
        self.err_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.err_tree.bind("<Button-3>", self._on_err_right_click)

    def _refresh_error_table(self) -> None:
        for item in self.err_tree.get_children():
            self.err_tree.delete(item)
        q = self.err_query_var.get().strip().lower()
        gen = self.err_gen_var.get()
        items = [
            e
            for e in SWITCH_ERROR_CODES
            if (gen == "All" or e.generation == "Both" or e.generation == gen)
            and (
                not q
                or q in e.code.lower()
                or q in e.generation.lower()
                or q in e.subsystem.lower()
                or q in e.summary.lower()
                or q in e.checks.lower()
            )
        ]
        self.displayed_errors = items
        for idx, e in enumerate(items):
            self.err_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(e.code, e.generation, e.subsystem, e.summary, e.checks),
                tags=(e.severity,),
            )

    def _on_err_right_click(self, event) -> None:
        row_id = self.err_tree.identify_row(event.y)
        if not row_id:
            return
        self.err_tree.selection_set(row_id)
        idx = int(row_id)
        if not (0 <= idx < len(self.displayed_errors)):
            return
        e = self.displayed_errors[idx]
        menu = tk.Menu(self.err_tree, tearoff=0)
        menu.add_command(
            label=f"Copy Code ({e.code})",
            command=lambda c=e.code: (self.root.clipboard_clear(), self.root.clipboard_append(c)),
        )
        search_prefix = "Nintendo Switch 2 error " if e.generation == "Switch 2" else "Nintendo Switch error "
        menu.add_command(
            label=f'Google Search: "{search_prefix}{e.code}"',
            command=lambda c=e.code, sp=search_prefix: webbrowser.open(
                f"https://www.google.com/search?q={quote_plus(sp + c)}"
            ),
        )
        if e.ic_ids:
            menu.add_separator()
            for ic_id in e.ic_ids:
                short_ic = ic_id.replace("switch2_", "").replace("switch_", "").upper()
                menu.add_command(
                    label=f"Pop Out IC Reference ({short_ic})",
                    command=lambda cid=ic_id: self._on_popout_ic(cid),
                )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
