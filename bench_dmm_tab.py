"""Main Tab 3: Bench Diagnostics (OWON XDM1041 SCPI Multimeter + Manual Diode/Voltage Charts)."""

from __future__ import annotations

import csv
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

try:
    import winsound
except ImportError:
    winsound = None  # type: ignore[assignment]

from bench_dmm_core import (
    MODE_LABELS,
    XDM1041_DEFAULT_BAUD,
    DiagnosticChartTemplate,
    DmmReading,
    OwonXdm1041Client,
    PointEvaluation,
    StableReadingTracker,
    create_calibrated_template,
    evaluate_chart_readings,
    format_dmm_diagnostic_report,
    get_builtin_templates,
    list_dmm_serial_ports,
    load_custom_templates,
    parse_reading_input,
    save_custom_template,
)

CAPTURE_MODES = [
    "Auto-Capture on Stable",
    "Space / Foot-Pedal",
    "Manual Entry Only",
]


class BenchDiagnosticsPanel:
    """Interactive diode/voltage bench chart with OWON XDM1041 SCPI & fast manual entry."""

    def __init__(
        self,
        parent: ttk.Frame,
        root: tk.Tk,
        ask_save_path,
        make_help_button,
        get_job_prefix,
        is_panel_active,
    ) -> None:
        self.parent = parent
        self.root = root
        self._ask_save_path = ask_save_path
        self._make_help_button = make_help_button
        self._get_job_prefix = get_job_prefix
        self._is_panel_active = is_panel_active

        # Meter connection & live stream state
        self.meter = OwonXdm1041Client()
        self.port_map: dict[str, str] = {}
        self.port_var = tk.StringVar()
        self.conn_status_var = tk.StringVar(value="Manual Mode (No meter connected)")
        self.live_lcd_var = tk.StringVar(value="MANUAL MODE")
        self.capture_mode_var = tk.StringVar(value=CAPTURE_MODES[0])
        self.skip_gnd_var = tk.BooleanVar(value=False)
        self.beep_var = tk.BooleanVar(value=True)
        self.latest_reading: DmmReading | None = None
        self.stability_tracker = StableReadingTracker(tolerance=0.008, hold_seconds=0.55)

        # Diagnostic chart state
        self.templates: dict[str, DiagnosticChartTemplate] = {}
        self.template_var = tk.StringVar()
        self.current_template: DiagnosticChartTemplate | None = None
        self.readings: dict[str, DmmReading] = {}
        self.evals: dict[str, PointEvaluation] = {}
        self.active_pin_idx: int = 0

        self.probe_hint_var = tk.StringVar(value="")
        self.summary_var = tk.StringVar(value="PASS: 0  |  WARN: 0  |  FAIL: 0  |  PENDING: 0")
        self.active_pin_var = tk.StringVar(value="Active Pin: -")
        self.manual_input_var = tk.StringVar()

        # Visual HDMI pin canvas hit-targets
        self._hdmi_pin_rects: dict[str, tuple[int, int, int, int]] = {}

        self._build_ui()
        self.refresh_ports()
        self.reload_templates()

        # Spacebar / USB foot-pedal shortcut for live meter capture (ignored when typing in Entry)
        self.root.bind("<space>", self._on_space_capture, add="+")

    def disconnect(self) -> None:
        self.meter.disconnect()

    def _build_ui(self) -> None:
        pad = {"padx": 10, "pady": 4}

        # 1. Multimeter Connection & Capture Bar
        frame_meter = ttk.LabelFrame(
            self.parent,
            text="1. Multimeter Interface (OWON XDM1041 SCPI @ 115200) & Capture Mode",
            padding=8,
        )
        frame_meter.pack(fill="x", **pad)

        m1 = ttk.Frame(frame_meter)
        m1.pack(fill="x", pady=(0, 6))
        ttk.Label(m1, text="COM Port:").pack(side="left")
        self.port_cb = ttk.Combobox(m1, textvariable=self.port_var, state="readonly", width=34)
        self.port_cb.pack(side="left", padx=(6, 4))
        ttk.Button(m1, text="Refresh", command=self.refresh_ports).pack(side="left", padx=(0, 6))

        self.btn_connect = tk.Button(
            m1,
            text="Connect XDM1041",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            command=self._toggle_meter_connection,
        )
        self.btn_connect.pack(side="left", padx=(0, 6))

        self.btn_sync_mode = ttk.Button(
            m1,
            text="Auto-Set Meter Mode",
            command=self._sync_meter_mode_to_chart,
            state="disabled",
        )
        self.btn_sync_mode.pack(side="left", padx=(0, 10))

        ttk.Label(m1, textvariable=self.conn_status_var, font=("Segoe UI", 9, "bold")).pack(side="left")

        self._make_help_button(
            m1,
            "dmm_diag",
            "Bench Diagnostics Help: OWON XDM1041 & Diode/Voltage Charts",
        ).pack(side="right", padx=(6, 0))

        m2 = ttk.Frame(frame_meter)
        m2.pack(fill="x")

        self.lcd_label = tk.Label(
            m2,
            textvariable=self.live_lcd_var,
            font=("Consolas", 14, "bold"),
            bg="#0f172a",
            fg="#22c55e",
            width=22,
            anchor="center",
            padx=8,
            pady=4,
            relief="sunken",
            borderwidth=2,
        )
        self.lcd_label.pack(side="left", padx=(0, 14))

        ttk.Label(m2, text="Capture Mode:").pack(side="left")
        cap_cb = ttk.Combobox(
            m2,
            textvariable=self.capture_mode_var,
            values=CAPTURE_MODES,
            state="readonly",
            width=22,
        )
        cap_cb.pack(side="left", padx=(6, 12))
        cap_cb.bind("<<ComboboxSelected>>", lambda *_: self.stability_tracker.reset(armed=True))

        ttk.Checkbutton(
            m2,
            text="Skip GND Pins on Auto-Advance",
            variable=self.skip_gnd_var,
        ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            m2,
            text="Audio Chime (Pass/Fail)",
            variable=self.beep_var,
        ).pack(side="left")

        # 2. Chart Selector & Interactive 19-Pin HDMI Visual Strip
        frame_chart = ttk.LabelFrame(self.parent, text="2. Diagnostic Chart & Visual Pin Map", padding=8)
        frame_chart.pack(fill="x", **pad)

        c1 = ttk.Frame(frame_chart)
        c1.pack(fill="x", pady=(0, 4))
        ttk.Label(c1, text="Test Chart:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.tpl_cb = ttk.Combobox(c1, textvariable=self.template_var, state="readonly", width=44)
        self.tpl_cb.pack(side="left", padx=(6, 10))
        self.tpl_cb.bind("<<ComboboxSelected>>", lambda *_: self._on_template_selected())

        ttk.Label(
            c1,
            textvariable=self.summary_var,
            font=("Consolas", 9, "bold"),
            foreground="#1f2937",
        ).pack(side="left", fill="x", expand=True)

        ttk.Button(c1, text="Save as Custom Ref...", command=self._save_as_custom_reference).pack(
            side="right", padx=(6, 0)
        )
        ttk.Button(c1, text="Reset Chart", command=self._reset_chart).pack(side="right")

        ttk.Label(
            frame_chart,
            textvariable=self.probe_hint_var,
            font=("Segoe UI", 8, "bold"),
            foreground="#0f766e",
        ).pack(anchor="w", pady=(0, 4))

        # Visual 19-pin HDMI receptacle strip (auto-shown for hdmi19 templates)
        self.hdmi_canvas = tk.Canvas(
            frame_chart,
            height=92,
            bg="#f8fafc",
            highlightthickness=1,
            highlightbackground="#cbd5e1",
        )
        self.hdmi_canvas.pack(fill="x")
        self.hdmi_canvas.bind("<Button-1>", self._on_hdmi_canvas_click)
        self.hdmi_canvas.bind("<Configure>", lambda _e: self._redraw_hdmi_visual())

        # 3. Manual Entry Strip & Interactive Pin Table
        frame_tbl = ttk.LabelFrame(
            self.parent,
            text="3. Recorded Readings (Type value + Enter for manual entry, or probe live with XDM1041)",
            padding=8,
        )
        frame_tbl.pack(fill="both", expand=True, **pad)

        entry_bar = ttk.Frame(frame_tbl)
        entry_bar.pack(fill="x", pady=(0, 6))

        ttk.Label(
            entry_bar,
            textvariable=self.active_pin_var,
            font=("Segoe UI", 9, "bold"),
            foreground="#1d4ed8",
            width=30,
        ).pack(side="left")

        ttk.Label(entry_bar, text="Reading:").pack(side="left", padx=(4, 4))
        self.manual_entry = ttk.Entry(entry_bar, textvariable=self.manual_input_var, font=("Consolas", 10), width=13)
        self.manual_entry.pack(side="left", padx=(0, 4))
        self.manual_entry.bind("<Return>", lambda _e: self._commit_manual_entry())

        ttk.Button(entry_bar, text="Set & Next", command=self._commit_manual_entry).pack(side="left", padx=(0, 4))
        ttk.Button(entry_bar, text="OL", width=4, command=lambda: self._record_quick_manual("OL")).pack(
            side="left", padx=(0, 3)
        )
        ttk.Button(entry_bar, text="0.000", width=6, command=lambda: self._record_quick_manual("0.000")).pack(
            side="left", padx=(0, 6)
        )
        self.btn_capture_live = ttk.Button(
            entry_bar,
            text="Capture Live (Space)",
            command=self._capture_live_now,
            state="disabled",
        )
        self.btn_capture_live.pack(side="left", padx=(0, 6))
        ttk.Button(entry_bar, text="Clear Pin", command=self._clear_active_pin).pack(side="left")

        ttk.Button(entry_bar, text="Export CSV", command=self._export_csv).pack(side="right", padx=(4, 0))
        tk.Button(
            entry_bar,
            text="Export Report (.txt)",
            font=("Segoe UI", 9, "bold"),
            bg="#0f766e",
            fg="white",
            command=self._export_txt,
        ).pack(side="right", padx=(4, 0))

        # Treeview
        tw = ttk.Frame(frame_tbl)
        tw.pack(fill="both", expand=True)

        cols = ("pin", "signal", "mode", "expected", "measured", "delta", "status", "notes")
        self.tree = ttk.Treeview(tw, columns=cols, show="headings", selectmode="browse")
        for col, title, width, anchor in [
            ("pin", "Pin", 64, "center"),
            ("signal", "Signal / Rail", 195, "w"),
            ("mode", "Mode", 84, "center"),
            ("expected", "Expected", 132, "center"),
            ("measured", "Measured", 96, "center"),
            ("delta", "Pair Δ", 74, "center"),
            ("status", "Status", 76, "center"),
            ("notes", "Evaluation / Suspect Fault Hint", 360, "w"),
        ]:
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, minwidth=46, anchor=anchor, stretch=(col == "notes"))

        self.tree.tag_configure("PASS", background="#dcfce7", foreground="#14532d")
        self.tree.tag_configure("WARN", background="#fef3c7", foreground="#78350f")
        self.tree.tag_configure("FAIL", background="#fde8e8", foreground="#991b1b")
        self.tree.tag_configure("PENDING", background="#ffffff", foreground="#374151")

        vsb = ttk.Scrollbar(tw, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(tw, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tw.rowconfigure(0, weight=1)
        tw.columnconfigure(0, weight=1)

        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", self._on_tree_double_click)
        self.tree.bind("<Button-3>", self._on_tree_right_click)

    # =========================================================================
    # METER CONNECTION & LIVE POLLING
    # =========================================================================
    def refresh_ports(self) -> None:
        ports = list_dmm_serial_ports()
        self.port_map.clear()
        labels: list[str] = []
        for dev, lbl in ports:
            self.port_map[lbl] = dev
            labels.append(lbl)
        self.port_cb["values"] = labels
        if labels:
            if self.port_var.get() not in labels:
                self.port_var.set(labels[0])
        else:
            self.port_var.set("")

    def _toggle_meter_connection(self) -> None:
        if self.meter.is_connected:
            self.meter.disconnect()
            self._set_meter_connected_ui(False, "Manual Mode (Disconnected)")
            return

        dev = self.port_map.get(self.port_var.get())
        if not dev:
            messagebox.showwarning(
                "No COM Port Selected",
                "Plug in your OWON XDM1041 via USB, click Refresh, and select its COM port.\n\n"
                "(You can also type readings manually below without a meter connected.)",
            )
            return

        init_mode = self.current_template.default_mode if self.current_template else "DIOD"
        try:
            idn = self.meter.connect(
                port=dev,
                baudrate=XDM1041_DEFAULT_BAUD,
                initial_mode=init_mode,
                on_reading=lambda r: self.root.after(0, lambda rd=r: self._on_live_reading(rd)),
                on_disconnect=lambda msg: self.root.after(0, lambda m=msg: self._on_meter_lost(m)),
            )
        except Exception as exc:
            messagebox.showerror("Multimeter Connection Error", str(exc))
            return

        self.stability_tracker.reset(armed=True)
        self._set_meter_connected_ui(True, f"Connected: {idn[:46]}")

    def _set_meter_connected_ui(self, connected: bool, status_text: str) -> None:
        self.conn_status_var.set(status_text)
        if connected:
            self.btn_connect.config(text="Disconnect", bg="#b91c1c")
            self.btn_sync_mode.config(state="normal")
            self.btn_capture_live.config(state="normal")
            self.lcd_label.config(fg="#22c55e")
        else:
            self.btn_connect.config(text="Connect XDM1041", bg="#1a73e8")
            self.btn_sync_mode.config(state="disabled")
            self.btn_capture_live.config(state="disabled")
            self.latest_reading = None
            self.live_lcd_var.set("MANUAL MODE")
            self.lcd_label.config(fg="#94a3b8")

    def _on_meter_lost(self, reason: str) -> None:
        self._set_meter_connected_ui(False, f"Disconnected ({reason[:32]})")

    def _sync_meter_mode_to_chart(self) -> None:
        if not self.meter.is_connected or not self.current_template:
            return
        pt = self._get_active_point()
        target_mode = pt.mode if pt else self.current_template.default_mode
        try:
            self.meter.set_mode(target_mode)
            self.stability_tracker.reset(armed=True)
        except Exception as exc:
            messagebox.showerror("SCPI Mode Error", str(exc))

    def _on_live_reading(self, reading: DmmReading) -> None:
        self.latest_reading = reading
        disp = f"{reading.format_short()}  [{reading.mode}]"
        self.live_lcd_var.set(disp)
        self.lcd_label.config(fg="#facc15" if reading.is_ol else "#22c55e")

        if self.capture_mode_var.get() == "Auto-Capture on Stable" and self._is_panel_active():
            locked = self.stability_tracker.feed(reading)
            if locked is not None:
                self._apply_reading_to_active_pin(locked, advance=True)

    def _on_space_capture(self, event=None) -> str | None:
        if not self._is_panel_active():
            return None
        # Do not hijack Spacebar when user is typing in any Entry/Text box
        if event is not None and isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Text)):
            return None
        if self.meter.is_connected and self.latest_reading is not None:
            self._capture_live_now()
            return "break"
        return None

    def _capture_live_now(self) -> None:
        if not self.meter.is_connected or self.latest_reading is None:
            messagebox.showinfo("No Live Reading", "Connect the OWON XDM1041 first, or type a manual reading.")
            return
        self._apply_reading_to_active_pin(self.latest_reading, advance=True)

    # =========================================================================
    # TEMPLATE LOADING, TABLE RENDERING & INTERACTIVE HDMI CANVAS
    # =========================================================================
    def reload_templates(self, select_name: str | None = None) -> None:
        self.templates.clear()
        all_tpls = get_builtin_templates() + load_custom_templates()
        names: list[str] = []
        for t in all_tpls:
            self.templates[t.name] = t
            names.append(t.name)
        self.tpl_cb["values"] = names
        if select_name and select_name in self.templates:
            self.template_var.set(select_name)
        elif names and self.template_var.get() not in self.templates:
            self.template_var.set(names[0])
        self._on_template_selected()

    def load_ad_hoc_template(self, tpl: DiagnosticChartTemplate) -> None:
        """Load a dynamically generated IC pinout chart from the IC Reference tab."""
        self.templates[tpl.name] = tpl
        names = list(self.templates.keys())
        self.tpl_cb["values"] = names
        self.template_var.set(tpl.name)
        self._on_template_selected()

    def select_template_by_id(self, template_id: str) -> bool:
        """Select a built-in or custom chart by its stable template_id (e.g. 'switch_usbc24_diode')."""
        for name, tpl in self.templates.items():
            if tpl.template_id == template_id:
                self.template_var.set(name)
                self._on_template_selected()
                return True
        return False

    def _on_template_selected(self) -> None:
        tpl = self.templates.get(self.template_var.get())
        if tpl is None:
            return
        self.current_template = tpl
        self.readings.clear()
        self.active_pin_idx = 0
        self.probe_hint_var.set(f"Probe Setup: {tpl.probe_instructions}")
        self.stability_tracker.reset(armed=True)

        if tpl.visual_type == "hdmi19":
            if not self.hdmi_canvas.winfo_ismapped():
                self.hdmi_canvas.pack(fill="x")
        else:
            if self.hdmi_canvas.winfo_ismapped():
                self.hdmi_canvas.pack_forget()

        if self.meter.is_connected:
            try:
                self.meter.set_mode(tpl.default_mode)
            except Exception:
                pass

        self._refresh_table_and_visual()
        self._select_pin_index(0)

    def _get_active_point(self):
        if not self.current_template or not self.current_template.points:
            return None
        idx = max(0, min(self.active_pin_idx, len(self.current_template.points) - 1))
        return self.current_template.points[idx]

    def _select_pin_index(self, idx: int) -> None:
        if not self.current_template or not self.current_template.points:
            return
        idx = max(0, min(idx, len(self.current_template.points) - 1))
        self.active_pin_idx = idx
        pt = self.current_template.points[idx]
        self.active_pin_var.set(f"Active Pin {pt.pin_id}: {pt.signal}")
        r = self.readings.get(pt.pin_id)
        self.manual_input_var.set(r.format_short() if r else "")
        iid = str(idx)
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.tree.see(iid)
        self._redraw_hdmi_visual()

    def _refresh_table_and_visual(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        if not self.current_template:
            return

        self.evals = evaluate_chart_readings(self.current_template, self.readings)
        n_pass = n_warn = n_fail = n_pend = 0
        for idx, pt in enumerate(self.current_template.points):
            r = self.readings.get(pt.pin_id)
            ev = self.evals[pt.pin_id]
            if ev.status == "PASS":
                n_pass += 1
            elif ev.status == "WARN":
                n_warn += 1
            elif ev.status == "FAIL":
                n_fail += 1
            else:
                n_pend += 1

            meas_txt = r.format_short() if r else "-"
            dv_txt = f"{ev.pair_delta:.3f} V" if ev.pair_delta is not None else "-"
            note_txt = ev.hint if ev.status in ("FAIL", "WARN") else ev.reason
            self.tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    pt.pin_id,
                    pt.signal,
                    MODE_LABELS.get(pt.mode, pt.mode),
                    pt.format_expected(),
                    meas_txt,
                    dv_txt,
                    ev.status,
                    note_txt,
                ),
                tags=(ev.status,),
            )

        self.summary_var.set(f"PASS: {n_pass}  |  WARN: {n_warn}  |  FAIL: {n_fail}  |  PENDING: {n_pend}")
        if self.tree.exists(str(self.active_pin_idx)):
            self.tree.selection_set(str(self.active_pin_idx))
        self._redraw_hdmi_visual()

    def _redraw_hdmi_visual(self) -> None:
        if not self.current_template or self.current_template.visual_type != "hdmi19":
            return
        c = self.hdmi_canvas
        c.delete("all")
        self._hdmi_pin_rects.clear()

        w = max(720, c.winfo_width())
        margin_x = 24
        span = w - 2 * margin_x
        step = span / 19.0
        pin_w = max(24, min(46, step - 5))

        c.create_text(
            margin_x,
            12,
            anchor="w",
            text="HDMI 19-Pin Rear Legs / Breakout Board View (Pin 1 Left  ----->  Pin 19 Right) — Click any pin to select",
            font=("Segoe UI", 8, "bold"),
            fill="#334155",
        )

        # Subtle connector housing bar above the straight row of 19 rear pins
        c.create_rectangle(
            margin_x - 4,
            24,
            w - margin_x + 4,
            32,
            fill="#475569",
            outline="#334155",
            width=1,
        )

        status_colors = {
            "PASS": ("#22c55e", "#ffffff"),
            "WARN": ("#f59e0b", "#111827"),
            "FAIL": ("#ef4444", "#ffffff"),
            "PENDING": ("#e2e8f0", "#0f172a"),
        }
        short_labels = [
            "D2+", "GND", "D2-", "D1+", "GND", "D1-", "D0+", "GND", "D0-",
            "CK+", "GND", "CK-", "CEC", "UTL", "SCL", "SDA", "GND", "5V", "HPD",
        ]

        active_pt = self._get_active_point()
        active_id = active_pt.pin_id if active_pt else ""

        # Draw Pin 1 on the left -> Pin 19 on the right in one clean horizontal row
        for pos in range(19):
            pin_num = pos + 1
            pid = str(pin_num)
            cx = margin_x + (pos + 0.5) * step
            x0, y0, x1, y1 = int(cx - pin_w / 2), 34, int(cx + pin_w / 2), 66

            ev = self.evals.get(pid, PointEvaluation("PENDING"))
            fill, fg = status_colors.get(ev.status, ("#e2e8f0", "#0f172a"))
            is_active = (pid == active_id)
            outline = "#1d4ed8" if is_active else "#64748b"
            width = 3 if is_active else 1

            c.create_rectangle(x0, y0, x1, y1, fill=fill, outline=outline, width=width)
            c.create_text(cx, 50, text=pid, font=("Consolas", 9, "bold"), fill=fg)
            sig_lbl = short_labels[pos]
            sig_color = "#1d4ed8" if is_active else ("#64748b" if sig_lbl == "GND" else "#334155")
            c.create_text(cx, 79, text=sig_lbl, font=("Consolas", 7, "bold"), fill=sig_color)
            self._hdmi_pin_rects[pid] = (x0, y0, x1, 86)

    def _on_hdmi_canvas_click(self, event) -> None:
        if not self.current_template:
            return
        for pid, (x0, y0, x1, y1) in self._hdmi_pin_rects.items():
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                for idx, pt in enumerate(self.current_template.points):
                    if pt.pin_id == pid:
                        self._select_pin_index(idx)
                        self.manual_entry.focus_set()
                        self.manual_entry.select_range(0, tk.END)
                        return

    # =========================================================================
    # RECORDING READINGS (MANUAL & LIVE) + AUDIO BEEP + ADVANCE
    # =========================================================================
    def _play_chime(self, status: str) -> None:
        if not self.beep_var.get() or winsound is None:
            return

        def _beep():
            try:
                if status == "PASS":
                    winsound.Beep(1200, 90)
                elif status == "WARN":
                    winsound.Beep(750, 140)
                elif status == "FAIL":
                    winsound.Beep(360, 220)
            except Exception:
                pass

        threading.Thread(target=_beep, daemon=True).start()

    def _apply_reading_to_active_pin(self, reading: DmmReading, advance: bool = True) -> None:
        pt = self._get_active_point()
        if pt is None or not self.current_template:
            return
        # Ensure reading carries the point's expected mode/unit
        stored = DmmReading(
            value=reading.value,
            is_ol=reading.is_ol,
            mode=pt.mode,
            unit=reading.unit,
            raw=reading.raw,
            source=reading.source,
        )
        self.readings[pt.pin_id] = stored
        self._refresh_table_and_visual()
        ev = self.evals.get(pt.pin_id)
        if ev is not None:
            self._play_chime(ev.status)

        if advance:
            next_idx = self._find_next_pin_index(self.active_pin_idx)
            self._select_pin_index(next_idx)
        else:
            self._select_pin_index(self.active_pin_idx)

    def _find_next_pin_index(self, current_idx: int) -> int:
        if not self.current_template:
            return current_idx
        pts = self.current_template.points
        skip_gnd = self.skip_gnd_var.get()
        for idx in range(current_idx + 1, len(pts)):
            if skip_gnd and pts[idx].expected_type == "gnd":
                continue
            return idx
        return current_idx

    def _commit_manual_entry(self) -> None:
        pt = self._get_active_point()
        if pt is None:
            return
        raw = self.manual_input_var.get().strip()
        if not raw:
            self._clear_active_pin()
            return
        parsed = parse_reading_input(raw, mode=pt.mode, source="manual")
        if parsed is None:
            messagebox.showwarning(
                "Invalid Reading",
                f"Could not parse '{raw}'.\nEnter a number (e.g. 0.782, 0.000, 3.31) or 'OL'.",
            )
            return
        self._apply_reading_to_active_pin(parsed, advance=True)
        self.manual_entry.focus_set()
        self.manual_entry.select_range(0, tk.END)

    def _record_quick_manual(self, token: str) -> None:
        pt = self._get_active_point()
        if pt is None:
            return
        parsed = parse_reading_input(token, mode=pt.mode, source="manual")
        if parsed is not None:
            self._apply_reading_to_active_pin(parsed, advance=True)

    def _clear_active_pin(self) -> None:
        pt = self._get_active_point()
        if pt is None:
            return
        self.readings.pop(pt.pin_id, None)
        self._refresh_table_and_visual()
        self._select_pin_index(self.active_pin_idx)

    def _reset_chart(self) -> None:
        if self.readings and not messagebox.askyesno("Reset Chart", "Clear all recorded readings on this chart?"):
            return
        self.readings.clear()
        self.stability_tracker.reset(armed=True)
        self._refresh_table_and_visual()
        self._select_pin_index(0)

    def _on_tree_select(self, _event=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if idx != self.active_pin_idx:
            self._select_pin_index(idx)

    def _on_tree_double_click(self, _event=None) -> None:
        self.manual_entry.focus_set()
        self.manual_entry.select_range(0, tk.END)

    def _on_tree_right_click(self, event) -> None:
        row_id = self.tree.identify_row(event.y)
        if not row_id:
            return
        self._select_pin_index(int(row_id))
        pt = self._get_active_point()
        if pt is None:
            return
        menu = tk.Menu(self.tree, tearoff=0)
        menu.add_command(label=f"Mark Pin {pt.pin_id} as OL", command=lambda: self._record_quick_manual("OL"))
        menu.add_command(label=f"Mark Pin {pt.pin_id} as 0.000 (Short/GND)", command=lambda: self._record_quick_manual("0.000"))
        menu.add_command(label=f"Clear Pin {pt.pin_id}", command=self._clear_active_pin)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    # =========================================================================
    # CUSTOM REFERENCE CALIBRATION & EXPORTS
    # =========================================================================
    def _save_as_custom_reference(self) -> None:
        if not self.current_template or not self.readings:
            messagebox.showwarning(
                "No Readings Yet",
                "Measure a known-good board first, then save it as a custom reference template calibrated to your meter.",
            )
            return
        name = simpledialog.askstring(
            "Save Custom Reference Template",
            "Name for this calibrated reference chart\n(e.g., 'PS5 EDM-030 HDMI — My XDM1041 Ref'):",
            initialvalue=f"{self.current_template.name} (My Ref)",
            parent=self.root,
        )
        if not name or not name.strip():
            return
        new_tpl = create_calibrated_template(self.current_template, self.readings, name.strip(), tolerance_pct=12.0)
        path = save_custom_template(new_tpl)
        self.reload_templates(select_name=new_tpl.name)
        messagebox.showinfo(
            "Reference Template Saved",
            f"Saved custom reference chart '{new_tpl.name}' (±12% window) to:\n{path}",
        )

    def _chart_suffix_slug(self) -> str:
        if not self.current_template:
            return "DMM_Report"
        slug = re.sub(r"[^A-Za-z0-9]+", "_", self.current_template.name).strip("_")
        return f"{slug}_Report"

    def _export_txt(self) -> None:
        if not self.current_template:
            return
        out_path = self._ask_save_path(
            title="Save Bench Multimeter Diagnostic Report (TXT)",
            suffix=self._chart_suffix_slug(),
            ext=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            fallback_stem=self.current_template.platform,
        )
        if not out_path:
            return
        meter_lbl = self.meter.idn if self.meter.is_connected else "Manual Entry"
        report = format_dmm_diagnostic_report(
            self.current_template,
            self.readings,
            self.evals,
            customer_prefix=self._get_job_prefix(),
            meter_idn=meter_lbl,
        )
        Path(out_path).write_text(report, encoding="utf-8")
        messagebox.showinfo("Export Complete", f"Saved diagnostic report to:\n{out_path}")

    def _export_csv(self) -> None:
        if not self.current_template:
            return
        out_path = self._ask_save_path(
            title="Save Bench Multimeter Diagnostic Report (CSV)",
            suffix=self._chart_suffix_slug(),
            ext=".csv",
            filetypes=[("CSV Files", "*.csv"), ("All Files", "*.*")],
            fallback_stem=self.current_template.platform,
        )
        if not out_path:
            return
        with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["Pin", "Signal", "Mode", "Expected", "Measured", "Pair_Delta_V", "Status", "Reason", "Fault_Hint"])
            for pt in self.current_template.points:
                r = self.readings.get(pt.pin_id)
                ev = self.evals.get(pt.pin_id)
                writer.writerow(
                    [
                        pt.pin_id,
                        pt.signal,
                        pt.mode,
                        pt.format_expected(),
                        r.format_short() if r else "",
                        "" if (ev is None or ev.pair_delta is None) else f"{ev.pair_delta:.4f}",
                        ev.status if ev else "PENDING",
                        ev.reason if ev else "",
                        ev.hint if ev else "",
                    ]
                )
        messagebox.showinfo("Export Complete", f"Saved diagnostic CSV to:\n{out_path}")
