"""Main Tab 4: Bench Diagnostics (Universal SCPI Multimeter + Manual Charts + Live Board Photo Map)."""

from __future__ import annotations

import csv
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

try:
    import winsound
except ImportError:
    winsound = None  # type: ignore[assignment]

try:
    from PIL import Image, ImageDraw, ImageTk  # type: ignore

    PIL_AVAILABLE = True
except Exception:
    Image = None
    ImageDraw = None
    ImageTk = None
    PIL_AVAILABLE = False

from bench_dmm_core import (
    MODE_LABELS,
    SCPI_BAUDRATES,
    SCPI_DEFAULT_BAUD,
    DiagnosticChartTemplate,
    DmmReading,
    PointEvaluation,
    ScpiMultimeterClient,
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
from ps5_board_map_tab import MAX_ZOOM, MIN_ZOOM, render_pil_viewport

CAPTURE_MODES = [
    "Auto-Capture on Stable",
    "Space / Foot-Pedal",
    "Manual Entry Only",
]

LIVE_STATUS_COLORS = {
    "PASS": ("#22c55e", "#ffffff"),
    "WARN": ("#f59e0b", "#111827"),
    "FAIL": ("#ef4444", "#ffffff"),
    "PENDING": ("#3b82f6", "#ffffff"),
}


class BenchDiagnosticsPanel:
    """Interactive diode/voltage bench chart with universal SCPI Meter (USB-Serial/LAN), Manual Mode & Live Board Map."""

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

        # SCPI Meter connection & live stream state
        self.meter = ScpiMultimeterClient()
        self.port_map: dict[str, str] = {}
        self.port_var = tk.StringVar()
        self.baud_var = tk.StringVar(value=str(SCPI_DEFAULT_BAUD))
        self.conn_status_var = tk.StringVar(value="Manual Mode (No SCPI meter connected)")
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

        # Live Board Photo Map state (docked split pane + optional Always-on-Top pop-out)
        self.show_board_map_var = tk.BooleanVar(value=False)
        self.auto_center_pin_var = tk.BooleanVar(value=True)
        self.board_pin_size_var = tk.IntVar(value=6)
        self.board_zoom_var = tk.StringVar(value="100%")
        self._board_pil_img = None
        self._board_tk_img = None
        self._board_img_path: str = ""
        self._board_zoom: float = 1.0
        self._board_pan_x: float = 0.0
        self._board_pan_y: float = 0.0
        self._board_img_box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self._board_pin_hits: dict[str, tuple[float, float, float, float]] = {}
        self._board_drag_last: tuple[int, int] | None = None
        self._board_left_press: tuple[int, int] | None = None
        self._board_left_dragged: bool = False
        self._board_pane_visible: bool = False
        self._board_popout_win: tk.Toplevel | None = None
        self._board_popout_redraw_cb = None

        self._build_ui()
        self.refresh_ports()
        self.reload_templates()

        # Spacebar / USB foot-pedal shortcut for live meter capture (ignored when typing in Entry)
        self.root.bind("<space>", self._on_space_capture, add="+")

    def disconnect(self) -> None:
        self.meter.disconnect()

    def _build_ui(self) -> None:
        pad = {"padx": 10, "pady": 4}

        # 1. Universal SCPI Meter Connection & Capture Bar
        frame_meter = ttk.LabelFrame(
            self.parent,
            text="1. SCPI Meter Interface (USB-Serial COM or LAN IP:5025) & Capture Mode",
            padding=8,
        )
        frame_meter.pack(fill="x", **pad)

        m1 = ttk.Frame(frame_meter)
        m1.pack(fill="x", pady=(0, 6))
        ttk.Label(m1, text="Port / LAN:").pack(side="left")
        # Editable combobox so users can pick any COM port OR type '192.168.1.50:5025' for LAN SCPI meters
        self.port_cb = ttk.Combobox(m1, textvariable=self.port_var, width=28)
        self.port_cb.pack(side="left", padx=(6, 4))
        ttk.Button(m1, text="Refresh", command=self.refresh_ports).pack(side="left", padx=(0, 6))

        ttk.Label(m1, text="Baud:").pack(side="left")
        baud_cb = ttk.Combobox(
            m1,
            textvariable=self.baud_var,
            values=[str(b) for b in SCPI_BAUDRATES],
            state="readonly",
            width=8,
        )
        baud_cb.pack(side="left", padx=(4, 6))

        self.btn_connect = tk.Button(
            m1,
            text="Connect SCPI Meter",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            command=self._toggle_meter_connection,
        )
        self.btn_connect.pack(side="left", padx=(0, 6))

        self.btn_sync_mode = ttk.Button(
            m1,
            text="Auto-Set Mode",
            command=self._sync_meter_mode_to_chart,
            state="disabled",
        )
        self.btn_sync_mode.pack(side="left", padx=(0, 8))

        ttk.Label(m1, textvariable=self.conn_status_var, font=("Segoe UI", 9, "bold")).pack(side="left")

        self._make_help_button(
            m1,
            "dmm_diag",
            "Bench Diagnostics Help: SCPI Meter, Live Board Map & Diode/Voltage Charts",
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

        # 2. Chart Selector, Board Map Controls & Interactive 19-Pin HDMI Visual Strip
        frame_chart = ttk.LabelFrame(self.parent, text="2. Diagnostic Chart & Visual Pin Map", padding=8)
        frame_chart.pack(fill="x", **pad)

        c1 = ttk.Frame(frame_chart)
        c1.pack(fill="x", pady=(0, 4))
        ttk.Label(c1, text="Test Chart:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.tpl_cb = ttk.Combobox(c1, textvariable=self.template_var, state="readonly", width=40)
        self.tpl_cb.pack(side="left", padx=(6, 10))
        self.tpl_cb.bind("<<ComboboxSelected>>", lambda *_: self._on_template_selected())

        ttk.Label(
            c1,
            textvariable=self.summary_var,
            font=("Consolas", 9, "bold"),
            foreground="#1f2937",
        ).pack(side="left", fill="x", expand=True)

        ttk.Button(c1, text="Save Custom Ref...", command=self._save_as_custom_reference).pack(side="right", padx=(4, 0))
        ttk.Button(c1, text="Reset Chart", command=self._reset_chart).pack(side="right", padx=(4, 0))
        self.btn_popout_board = ttk.Button(
            c1,
            text="Pop Out Board Map",
            command=self.open_live_board_popout,
            state="disabled",
        )
        self.btn_popout_board.pack(side="right", padx=(4, 0))
        self.chk_show_board = ttk.Checkbutton(
            c1,
            text="Show Board Map",
            variable=self.show_board_map_var,
            command=self._sync_board_pane_visibility,
        )
        self.chk_show_board.pack(side="right", padx=(6, 4))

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

        # 3. Manual Entry Strip + Split Paned Area (Readings Table | Optional Live Board Photo Map)
        frame_tbl = ttk.LabelFrame(
            self.parent,
            text="3. Recorded Readings (Type value + Enter for manual entry, or probe live with SCPI Meter)",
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
            width=28,
        ).pack(side="left")

        ttk.Label(entry_bar, text="Reading:").pack(side="left", padx=(4, 4))
        self.manual_entry = ttk.Entry(entry_bar, textvariable=self.manual_input_var, font=("Consolas", 10), width=12)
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

        # Horizontal PanedWindow: Left = Readings Table, Right = Live Board Photo Map (auto-docked when available)
        self.work_paned = ttk.PanedWindow(frame_tbl, orient="horizontal")
        self.work_paned.pack(fill="both", expand=True)

        tw = ttk.Frame(self.work_paned)
        self.work_paned.add(tw, weight=3)

        cols = ("pin", "signal", "mode", "expected", "measured", "delta", "status", "notes")
        self.tree = ttk.Treeview(tw, columns=cols, show="headings", selectmode="browse")
        for col, title, width, anchor in [
            ("pin", "Pin", 76, "center"),
            ("signal", "Signal / Rail", 185, "w"),
            ("mode", "Mode", 78, "center"),
            ("expected", "Expected", 126, "center"),
            ("measured", "Measured", 92, "center"),
            ("delta", "Pair Δ", 68, "center"),
            ("status", "Status", 72, "center"),
            ("notes", "Evaluation / Suspect Fault Hint", 300, "w"),
        ]:
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, minwidth=44, anchor=anchor, stretch=(col == "notes"))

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

        # Docked Live Board Map Frame (added/removed dynamically via Show Board Map)
        self.board_frame = ttk.LabelFrame(
            self.work_paned,
            text="Live Board Map (Click Pin to Select • Values Update Live)",
            padding=4,
        )
        bm_top = ttk.Frame(self.board_frame)
        bm_top.pack(fill="x", pady=(0, 4))
        ttk.Button(bm_top, text="Attach Photo...", command=self._attach_dmm_board_photo).pack(side="left", padx=(0, 4))
        self.btn_export_png = ttk.Button(
            bm_top,
            text="Export Board PNG",
            command=self._export_annotated_board_png,
            state="disabled",
        )
        self.btn_export_png.pack(side="left", padx=(0, 6))
        ttk.Checkbutton(
            bm_top,
            text="Auto-Center",
            variable=self.auto_center_pin_var,
        ).pack(side="left", padx=(0, 6))
        ttk.Label(bm_top, text="Pin:").pack(side="left")
        ttk.Spinbox(
            bm_top,
            from_=2,
            to=14,
            width=3,
            textvariable=self.board_pin_size_var,
            command=self._redraw_board_map,
        ).pack(side="left", padx=(2, 6))
        self.board_pin_size_var.trace_add("write", lambda *_: self._redraw_board_map())

        ttk.Button(bm_top, text="Fit", width=3, command=self._reset_board_zoom).pack(side="right")
        ttk.Button(bm_top, text="+", width=2, command=lambda: self._adjust_board_zoom(1.3)).pack(side="right", padx=1)
        ttk.Label(bm_top, textvariable=self.board_zoom_var, font=("Consolas", 8), width=5, anchor="center").pack(side="right")
        ttk.Button(bm_top, text="-", width=2, command=lambda: self._adjust_board_zoom(1.0 / 1.3)).pack(side="right", padx=1)

        self.board_canvas = tk.Canvas(
            self.board_frame,
            bg="#0f172a",
            width=420,
            highlightthickness=1,
            highlightbackground="#475569",
            cursor="fleur",
        )
        self.board_canvas.pack(fill="both", expand=True)
        self.board_canvas.bind("<Configure>", lambda _e: self._redraw_board_map())
        self.board_canvas.bind("<MouseWheel>", self._on_board_wheel)
        self.board_canvas.bind("<ButtonPress-1>", self._on_board_left_press)
        self.board_canvas.bind("<B1-Motion>", self._on_board_left_drag)
        self.board_canvas.bind("<ButtonRelease-1>", self._on_board_left_release)
        for btn in ("2", "3"):
            self.board_canvas.bind(f"<ButtonPress-{btn}>", self._on_board_pan_start)
            self.board_canvas.bind(f"<B{btn}-Motion>", self._on_board_pan_move)
            self.board_canvas.bind(f"<ButtonRelease-{btn}>", self._on_board_pan_end)

    # =========================================================================
    # METER CONNECTION & LIVE POLLING (UNIVERSAL SCPI USB-SERIAL / LAN)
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
        elif not self.port_var.get().strip():
            self.port_var.set("")

    def _toggle_meter_connection(self) -> None:
        if self.meter.is_connected:
            self.meter.disconnect()
            self._set_meter_connected_ui(False, "Manual Mode (Disconnected)")
            return

        raw_sel = self.port_var.get().strip()
        dev = self.port_map.get(raw_sel, raw_sel)
        if not dev:
            messagebox.showwarning(
                "No Port / LAN Address",
                "Plug in your SCPI Meter via USB-Serial (and click Refresh), or type a LAN SCPI address "
                "(e.g. '192.168.1.50:5025').\n\n"
                "(You can also type readings manually below without a meter connected.)",
            )
            return

        try:
            baud = int(self.baud_var.get())
        except ValueError:
            baud = SCPI_DEFAULT_BAUD

        init_mode = self.current_template.default_mode if self.current_template else "DIOD"
        try:
            idn = self.meter.connect(
                port=dev,
                baudrate=baud,
                initial_mode=init_mode,
                on_reading=lambda r: self.root.after(0, lambda rd=r: self._on_live_reading(rd)),
                on_disconnect=lambda msg: self.root.after(0, lambda m=msg: self._on_meter_lost(m)),
            )
        except Exception as exc:
            messagebox.showerror("SCPI Meter Connection Error", str(exc))
            return

        self.stability_tracker.reset(armed=True)
        self._set_meter_connected_ui(True, f"Connected: {idn[:42]}")

    def _set_meter_connected_ui(self, connected: bool, status_text: str) -> None:
        self.conn_status_var.set(status_text)
        if connected:
            self.btn_connect.config(text="Disconnect", bg="#b91c1c")
            self.btn_sync_mode.config(state="normal")
            self.btn_capture_live.config(state="normal")
            self.lcd_label.config(fg="#22c55e")
        else:
            self.btn_connect.config(text="Connect SCPI Meter", bg="#1a73e8")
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
        if event is not None and isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Text)):
            return None
        if self.meter.is_connected and self.latest_reading is not None:
            self._capture_live_now()
            return "break"
        return None

    def _capture_live_now(self) -> None:
        if not self.meter.is_connected or self.latest_reading is None:
            messagebox.showinfo("No Live Reading", "Connect your SCPI Meter first, or type a manual reading.")
            return
        self._apply_reading_to_active_pin(self.latest_reading, advance=True)

    # =========================================================================
    # TEMPLATE LOADING, CONSOLE-GROUPED DROPDOWN & INTERACTIVE VISUALS
    # =========================================================================
    def _build_grouped_dropdown_values(self) -> list[str]:
        """Organize Test Chart dropdown entries by console platform with clear section headers."""
        groups = [
            ("PlayStation 5", lambda t: not t.is_custom and t.platform.upper() == "PS5"),
            ("Xbox", lambda t: not t.is_custom and t.platform.upper() == "XBOX"),
            ("Nintendo Switch", lambda t: not t.is_custom and t.platform.upper() == "SWITCH"),
            ("Custom / Shared Charts", lambda t: t.is_custom or t.platform.upper() not in ("PS5", "XBOX", "SWITCH")),
        ]
        vals: list[str] = []
        seen: set[str] = set()
        for heading, pred in groups:
            items = [name for name, t in self.templates.items() if name not in seen and pred(t)]
            if items:
                vals.append(f"── {heading} ──")
                vals.extend(items)
                seen.update(items)
        return vals

    def reload_templates(self, select_name: str | None = None) -> None:
        self.templates.clear()
        all_tpls = get_builtin_templates() + load_custom_templates()
        for t in all_tpls:
            self.templates[t.name] = t
        vals = self._build_grouped_dropdown_values()
        self.tpl_cb["values"] = vals
        if select_name and select_name in self.templates:
            self.template_var.set(select_name)
        elif self.template_var.get() not in self.templates:
            first_real = next((v for v in vals if v in self.templates), "")
            if first_real:
                self.template_var.set(first_real)
        self._on_template_selected()

    def load_ad_hoc_template(self, tpl: DiagnosticChartTemplate) -> None:
        """Load a dynamically generated IC or Board Map chart into Bench Diagnostics (DMM)."""
        self.templates[tpl.name] = tpl
        self.tpl_cb["values"] = self._build_grouped_dropdown_values()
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
        sel_name = self.template_var.get()
        tpl = self.templates.get(sel_name)
        if tpl is None:
            # User clicked a non-selectable console section header ('── ... ──') — snap back cleanly
            if self.current_template is not None:
                self.template_var.set(self.current_template.name)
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

        # Load attached board photo if present on this template, and auto-show Board Map side-by-side!
        self._load_template_board_image(tpl)
        has_board_img = self._board_pil_img is not None
        self.show_board_map_var.set(has_board_img)
        self._sync_board_pane_visibility()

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
        if self.auto_center_pin_var.get() and self._board_pane_visible:
            self._center_board_on_pin(pt.pin_id)
        self._redraw_board_map()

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
        self._redraw_board_map()

    # =========================================================================
    # LIVE BOARD PHOTO MAP (DOCKED + POP-OUT + LIVE VALUES + ANNOTATED PNG)
    # =========================================================================
    def _load_template_board_image(self, tpl: DiagnosticChartTemplate) -> None:
        self._board_pil_img = None
        self._board_tk_img = None
        self._board_img_path = ""
        self._board_zoom = 1.0
        self._board_pan_x = 0.0
        self._board_pan_y = 0.0
        self.board_zoom_var.set("100%")

        img_str = (tpl.board_image_path or "").strip()
        if img_str and Path(img_str).is_file() and PIL_AVAILABLE and Image is not None:
            try:
                self._board_pil_img = Image.open(img_str).convert("RGBA")
                self._board_img_path = img_str
            except Exception:
                self._board_pil_img = None

        has_img = self._board_pil_img is not None
        self.btn_popout_board.config(state="normal" if has_img else "disabled")
        self.btn_export_png.config(state="normal" if has_img else "disabled")

    def _attach_dmm_board_photo(self) -> None:
        if not self.current_template:
            return
        if not PIL_AVAILABLE:
            messagebox.showwarning("Pillow Missing", "Pillow is required to display JPG/PNG board photos.")
            return
        chosen = filedialog.askopenfilename(
            title=f"Attach Board Reference Photo for {self.current_template.name}",
            filetypes=[("Board Images", "*.png *.jpg *.jpeg *.bmp *.webp *.gif"), ("All Files", "*.*")],
        )
        if not chosen:
            return
        self.current_template.board_image_path = chosen
        self._load_template_board_image(self.current_template)
        self.show_board_map_var.set(True)
        self._sync_board_pane_visibility()
        self._redraw_board_map()

    def _sync_board_pane_visibility(self) -> None:
        want = bool(self.show_board_map_var.get())
        if want and not self._board_pane_visible:
            self.work_paned.add(self.board_frame, weight=2)
            self._board_pane_visible = True
            self.root.after(20, self._redraw_board_map)
        elif not want and self._board_pane_visible:
            try:
                self.work_paned.forget(self.board_frame)
            except tk.TclError:
                pass
            self._board_pane_visible = False

    def _get_board_pin_radius(self) -> int:
        try:
            return max(2, min(14, int(self.board_pin_size_var.get())))
        except Exception:
            return 6

    def _reset_board_zoom(self) -> None:
        self._board_zoom = 1.0
        self._board_pan_x = 0.0
        self._board_pan_y = 0.0
        self.board_zoom_var.set("100%")
        self._redraw_board_map()

    def _adjust_board_zoom(self, factor: float, ax: float | None = None, ay: float | None = None) -> None:
        old_z = self._board_zoom
        new_z = max(MIN_ZOOM, min(MAX_ZOOM, old_z * factor))
        if abs(new_z - old_z) < 1e-6:
            return
        ratio = new_z / old_z
        if ax is not None and ay is not None:
            cw = max(320, self.board_canvas.winfo_width())
            ch = max(240, self.board_canvas.winfo_height())
            cx, cy = cw / 2.0, ch / 2.0
            self._board_pan_x = (ax - cx) - ((ax - cx) - self._board_pan_x) * ratio
            self._board_pan_y = (ay - cy) - ((ay - cy) - self._board_pan_y) * ratio
        else:
            self._board_pan_x *= ratio
            self._board_pan_y *= ratio
        self._board_zoom = new_z
        self.board_zoom_var.set(f"{int(round(new_z * 100))}%")
        self._redraw_board_map()

    def _center_board_on_pin(self, pin_id: str) -> None:
        if not self.current_template or self._board_pil_img is None:
            return
        coord = self.current_template.board_pins.get(pin_id)
        if coord is None or self._board_zoom <= 1.05:
            return
        cw = max(320, self.board_canvas.winfo_width())
        ch = max(240, self.board_canvas.winfo_height())
        iw, ih = self._board_pil_img.size
        base_scale = min((cw - 20) / max(1, iw), (ch - 20) / max(1, ih))
        scale = base_scale * self._board_zoom
        dw, dh = iw * scale, ih * scale
        nx, ny = coord
        self._board_pan_x = (0.5 - nx) * dw
        self._board_pan_y = (0.5 - ny) * dh

    def _on_board_wheel(self, event) -> None:
        if self._board_pil_img is None:
            return
        factor = 1.2 if event.delta > 0 else (1.0 / 1.2)
        self._adjust_board_zoom(factor, ax=float(event.x), ay=float(event.y))

    def _on_board_pan_start(self, event) -> None:
        self._board_drag_last = (event.x, event.y)

    def _on_board_pan_move(self, event) -> None:
        if self._board_drag_last is None or self._board_pil_img is None:
            return
        self._board_pan_x += event.x - self._board_drag_last[0]
        self._board_pan_y += event.y - self._board_drag_last[1]
        self._board_drag_last = (event.x, event.y)
        self._redraw_board_map()

    def _on_board_pan_end(self, _event) -> None:
        self._board_drag_last = None

    def _on_board_left_press(self, event) -> None:
        self._board_left_press = (event.x, event.y)
        self._board_left_dragged = False
        self._board_drag_last = (event.x, event.y)

    def _on_board_left_drag(self, event) -> None:
        if self._board_left_press is None or self._board_drag_last is None or self._board_pil_img is None:
            return
        if abs(event.x - self._board_left_press[0]) > 3 or abs(event.y - self._board_left_press[1]) > 3:
            self._board_left_dragged = True
        self._board_pan_x += event.x - self._board_drag_last[0]
        self._board_pan_y += event.y - self._board_drag_last[1]
        self._board_drag_last = (event.x, event.y)
        self._redraw_board_map()

    def _on_board_left_release(self, event) -> None:
        was_drag = self._board_left_dragged
        self._board_left_press = None
        self._board_drag_last = None
        self._board_left_dragged = False
        if was_drag or not self.current_template:
            return
        for pid, (rx0, ry0, rx1, ry1) in self._board_pin_hits.items():
            if rx0 <= event.x <= rx1 and ry0 <= event.y <= ry1:
                for idx, pt in enumerate(self.current_template.points):
                    if pt.pin_id == pid:
                        self._select_pin_index(idx)
                        self.manual_entry.focus_set()
                        self.manual_entry.select_range(0, tk.END)
                        return

    def _draw_live_board_pins(
        self,
        c: tk.Canvas,
        x0: float,
        y0: float,
        dw: float,
        dh: float,
        record_hits: bool = False,
    ) -> None:
        if not self.current_template or not self.current_template.board_pins:
            return
        active_pt = self._get_active_point()
        active_id = active_pt.pin_id if active_pt else ""
        base_r = self._get_board_pin_radius()
        font_sz = max(7, min(11, base_r + 2))
        chart_ids = {pt.pin_id for pt in self.current_template.points}

        for pid, (nx, ny) in self.current_template.board_pins.items():
            if pid not in chart_ids:
                continue
            ev = self.evals.get(pid, PointEvaluation("PENDING"))
            r_val = self.readings.get(pid)
            bg, _fg = LIVE_STATUS_COLORS.get(ev.status, ("#3b82f6", "#ffffff"))
            px = x0 + nx * dw
            py = y0 + ny * dh
            is_active = (pid == active_id)
            r = (base_r + 3) if is_active else base_r
            outline = "#facc15" if is_active else "#ffffff"
            c.create_oval(px - r, py - r, px + r, py + r, fill=bg, outline=outline, width=3 if is_active else 1.5)

            # Live label pill: show measured value right beside pin ID as soon as measured!
            lbl = f"{pid}: {r_val.format_short()}" if r_val else pid
            tw = len(lbl) * (font_sz * 0.70) + 10
            th = font_sz + 6
            lx0 = px + r + 3
            c.create_rectangle(lx0, py - th / 2, lx0 + tw, py + th / 2, fill="#0f172a", outline=bg, width=2 if is_active else 1)
            c.create_text(lx0 + tw / 2, py, text=lbl, font=("Consolas", font_sz, "bold"), fill="#f8fafc")

            if record_hits:
                self._board_pin_hits[pid] = (px - r - 4, py - r - 4, lx0 + tw + 4, py + r + 4)

    def _redraw_board_map(self) -> None:
        if self._board_pane_visible and self.board_canvas.winfo_exists():
            c = self.board_canvas
            c.delete("all")
            self._board_pin_hits.clear()
            cw = max(260, c.winfo_width())
            ch = max(200, c.winfo_height())
            if self._board_pil_img is not None and PIL_AVAILABLE and ImageTk is not None:
                tk_photo, dx, dy, full_box = render_pil_viewport(
                    self._board_pil_img, cw, ch, self._board_zoom, self._board_pan_x, self._board_pan_y
                )
                self._board_img_box = full_box
                if tk_photo is not None:
                    self._board_tk_img = tk_photo
                    c.create_image(dx, dy, anchor="nw", image=self._board_tk_img)
                self._draw_live_board_pins(c, *full_box, record_hits=True)
            else:
                c.create_text(
                    cw / 2,
                    ch / 2,
                    text="No board photo attached to this chart.\n\nSend a chart from PS5 '6. Power Rails & Board Map'\nor click 'Attach Photo...' above.",
                    font=("Segoe UI", 9),
                    fill="#94a3b8",
                    justify="center",
                )

        if self._board_popout_redraw_cb is not None:
            try:
                self._board_popout_redraw_cb()
            except Exception:
                pass

    def open_live_board_popout(self) -> tk.Toplevel | None:
        """Open a floating Always-on-Top live board map synced with DMM readings."""
        if self._board_pil_img is None:
            messagebox.showinfo("No Board Photo", "Attach a board photo or send a chart from PS5 Power Rails & Board Map first.")
            return None
        if self._board_popout_win is not None:
            try:
                if self._board_popout_win.winfo_exists():
                    self._board_popout_win.lift()
                    self._board_popout_win.focus_force()
                    return self._board_popout_win
            except tk.TclError:
                pass

        win = tk.Toplevel(self.root)
        title_name = self.current_template.name if self.current_template else "Board Map"
        win.title(f"Live DMM Board Map — {title_name}")
        win.geometry("920x660")
        topmost_var = tk.BooleanVar(value=True)
        win.attributes("-topmost", True)

        state = {"tk_img": None, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "drag": None}
        z_var = tk.StringVar(value="100%")

        hdr = ttk.Frame(win, padding=(10, 6))
        hdr.pack(fill="x")
        ttk.Label(hdr, text=f"LIVE BOARD MAP: {title_name}  (Drag to Pan • Scroll to Zoom)", font=("Segoe UI", 9, "bold")).pack(
            side="left"
        )
        ttk.Checkbutton(
            hdr,
            text="Always on Top",
            variable=topmost_var,
            command=lambda: win.attributes("-topmost", bool(topmost_var.get())),
        ).pack(side="right", padx=(8, 0))

        pcanvas = tk.Canvas(win, bg="#0f172a", highlightthickness=0, cursor="fleur")
        pcanvas.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        def _render(_e=None):
            if not pcanvas.winfo_exists():
                return
            pcanvas.delete("all")
            cw = max(360, pcanvas.winfo_width())
            ch = max(280, pcanvas.winfo_height())
            if self._board_pil_img is not None and PIL_AVAILABLE and ImageTk is not None:
                tk_photo, dx, dy, full_box = render_pil_viewport(
                    self._board_pil_img, cw, ch, state["zoom"], state["pan_x"], state["pan_y"]
                )
                if tk_photo is not None:
                    state["tk_img"] = tk_photo
                    pcanvas.create_image(dx, dy, anchor="nw", image=state["tk_img"])
                self._draw_live_board_pins(pcanvas, *full_box, record_hits=False)

        def _zoom(factor: float, ax: float | None = None, ay: float | None = None):
            old_z = state["zoom"]
            new_z = max(MIN_ZOOM, min(MAX_ZOOM, old_z * factor))
            if abs(new_z - old_z) < 1e-6:
                return
            ratio = new_z / old_z
            if ax is not None and ay is not None:
                cx, cy = max(360, pcanvas.winfo_width()) / 2.0, max(280, pcanvas.winfo_height()) / 2.0
                state["pan_x"] = (ax - cx) - ((ax - cx) - state["pan_x"]) * ratio
                state["pan_y"] = (ay - cy) - ((ay - cy) - state["pan_y"]) * ratio
            else:
                state["pan_x"] *= ratio
                state["pan_y"] *= ratio
            state["zoom"] = new_z
            z_var.set(f"{int(round(new_z * 100))}%")
            _render()

        def _fit():
            state["zoom"], state["pan_x"], state["pan_y"] = 1.0, 0.0, 0.0
            z_var.set("100%")
            _render()

        ttk.Button(hdr, text="Fit", width=4, command=_fit).pack(side="right")
        ttk.Button(hdr, text="+", width=3, command=lambda: _zoom(1.3)).pack(side="right", padx=2)
        ttk.Label(hdr, textvariable=z_var, font=("Consolas", 8, "bold"), width=5, anchor="center").pack(side="right")
        ttk.Button(hdr, text="-", width=3, command=lambda: _zoom(1.0 / 1.3)).pack(side="right", padx=2)

        def _p_start(e):
            state["drag"] = (e.x, e.y)

        def _p_move(e):
            if state["drag"] is None or self._board_pil_img is None:
                return
            state["pan_x"] += e.x - state["drag"][0]
            state["pan_y"] += e.y - state["drag"][1]
            state["drag"] = (e.x, e.y)
            _render()

        def _p_end(_e):
            state["drag"] = None

        pcanvas.bind("<Configure>", _render)
        pcanvas.bind("<MouseWheel>", lambda e: _zoom(1.2 if e.delta > 0 else 1.0 / 1.2, float(e.x), float(e.y)))
        for btn in ("1", "2", "3"):
            pcanvas.bind(f"<ButtonPress-{btn}>", _p_start)
            pcanvas.bind(f"<B{btn}-Motion>", _p_move)
            pcanvas.bind(f"<ButtonRelease-{btn}>", _p_end)

        def _on_close():
            self._board_popout_redraw_cb = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", _on_close)
        win.bind("<Escape>", lambda _e: _on_close())
        win.after(40, _render)
        self._board_popout_win = win
        self._board_popout_redraw_cb = _render
        return win

    def render_annotated_board_image(self):
        """Return a Pillow Image of the board photo stamped with current PASS/WARN/FAIL pins & measured values."""
        if self._board_pil_img is None or not PIL_AVAILABLE or ImageDraw is None or not self.current_template:
            return None
        im = self._board_pil_img.convert("RGB")
        draw = ImageDraw.Draw(im)
        w, h = im.size
        chart_ids = {pt.pin_id for pt in self.current_template.points}
        pin_r = max(8, int(min(w, h) * 0.008))

        rgb_map = {
            "PASS": (34, 197, 94),
            "WARN": (245, 158, 11),
            "FAIL": (239, 68, 68),
            "PENDING": (59, 130, 246),
        }
        for pid, (nx, ny) in self.current_template.board_pins.items():
            if pid not in chart_ids:
                continue
            ev = self.evals.get(pid, PointEvaluation("PENDING"))
            r_val = self.readings.get(pid)
            col = rgb_map.get(ev.status, (59, 130, 246))
            px, py = int(nx * w), int(ny * h)
            draw.ellipse((px - pin_r, py - pin_r, px + pin_r, py + pin_r), fill=col, outline=(255, 255, 255), width=3)
            lbl = f"{pid}: {r_val.format_short()} [{ev.status}]" if r_val else f"{pid} [PENDING]"
            tw = len(lbl) * 7 + 12
            lx0 = px + pin_r + 4
            draw.rectangle((lx0, py - 10, lx0 + tw, py + 10), fill=(15, 23, 42), outline=col, width=2)
            draw.text((lx0 + 6, py - 6), lbl, fill=(248, 250, 252))
        return im

    def _export_annotated_board_png(self) -> None:
        im = self.render_annotated_board_image()
        if im is None or not self.current_template:
            messagebox.showinfo("No Board Photo", "Attach a board photo first to export an annotated snapshot.")
            return
        out_path = self._ask_save_path(
            title="Save Annotated Board Diagnostic Snapshot (PNG)",
            suffix=f"{self._chart_suffix_slug()}_BoardMap",
            ext=".png",
            filetypes=[("PNG Image", "*.png"), ("JPEG Image", "*.jpg")],
            fallback_stem=self.current_template.platform,
        )
        if not out_path:
            return
        im.save(out_path)
        messagebox.showinfo("Export Complete", f"Saved annotated board map to:\n{out_path}")

    # =========================================================================
    # INTERACTIVE 19-PIN HDMI STRAIGHT LEFT-TO-RIGHT VISUAL STRIP
    # =========================================================================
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
                f"Could not parse '{raw}'.\nEnter a number (e.g. .750v, 0.782, 3.31) or 'OL'.",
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
            "Name for this calibrated reference chart\n(e.g., 'PS5 EDM-030 HDMI — My SCPI Meter Ref'):",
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
