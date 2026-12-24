"""Xbox Suite GUI Panel (3 sub-tabs: Live Pico 2 POST Monitor, Offline Lookup, Pico 2 Flasher & Wiring)."""

from __future__ import annotations

import csv
import datetime
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from urllib.parse import quote_plus

from xbox_error_db import (
    XboxCodeInfo,
    all_catalog_entries,
    lookup_xbox_code,
    parse_pico_post_line,
)
from xbox_pico_client import (
    PICO_DEFAULT_BAUD,
    PicoBootselDrive,
    XboxPicoClient,
    XboxPostEvent,
    find_pico_bootsel_drives,
    flash_uf2_to_drive,
    format_xbox_post_report,
    list_xbox_serial_ports,
    validate_uf2_file,
)
from xbox_board_map_tab import XboxBoardMapTab
from xbox_hdd_tab import XboxOneHddPrepTab
from xbox_pinouts import build_xbox_pinout_notebook, open_xbox_pinout_window
from xbox_series_ssd_tab import XboxSeriesSsdClonerTab

XBOX_CONSOLES = [
    "Xbox Series S (J404 DEBUG SMBUS)",
    "Xbox Series X (J8 I2C)",
    "Xbox One OG / One S / One X (J403)",
]

LOOKUP_CATEGORIES = {
    "All Codes": None,
    "SMC Fatal Power (0xE0xx)": "fatal",
    "Thermal (0xE4xx / E011)": "thermal",
    "Reset / Timeout (0xEAxx)": "reset",
    "SP / RAM / SVID / SSD": "hardware",
    "Retail On-Screen E-Codes": "retail",
}

PICO_POST_RELEASES_URL = "https://github.com/xboxoneresearch/PicoDurangoPOST/releases"
XBOX_ERRORS_DB_URL = "https://errors.xboxresearch.com/"


class XboxSuitePanel:
    """Encapsulates the 3 Xbox diagnostic sub-tabs hosted under the main Xbox tab."""

    def __init__(
        self,
        parent: ttk.Frame,
        root: tk.Tk,
        ask_save_path,
        make_help_button,
        get_job_prefix,
        on_send_to_dmm=None,
    ) -> None:
        self.parent = parent
        self.root = root
        self._ask_save_path = ask_save_path
        self._make_help_button = make_help_button
        self._get_job_prefix = get_job_prefix
        self._on_send_to_dmm = on_send_to_dmm

        # Live POST Monitor state
        self.pico_client = XboxPicoClient()
        self.port_map: dict[str, str] = {}
        self.port_var = tk.StringVar()
        self.baud_var = tk.StringVar(value=str(PICO_DEFAULT_BAUD))
        self.console_var = tk.StringVar(value=XBOX_CONSOLES[0])
        self.status_var = tk.StringVar(value="Disconnected")
        self.last_code_var = tk.StringVar(value="Last / Hang Code: (waiting for console power-on)")
        self.detail_var = tk.StringVar(value="Select any captured POST code row to view bench repair checks.")
        self.cmd_var = tk.StringVar()
        self.events: list[XboxPostEvent] = []
        self._cycle_start_t: float = time.monotonic()
        self._cycle_num: int = 1
        self._code_counter: int = 0

        # Offline Lookup state
        self.lookup_query_var = tk.StringVar()
        self.lookup_cat_var = tk.StringVar(value="All Codes")
        self.lookup_entries: list[XboxCodeInfo] = []
        self.lookup_custom_var = tk.StringVar()

        # Pico 2 UF2 Flasher state
        self.bootsel_drives: dict[str, PicoBootselDrive] = {}
        self.bootsel_var = tk.StringVar(value="Click 'Scan BOOTSEL Drives' with Pico 2 in BOOTSEL mode")
        self.uf2_path_var = tk.StringVar()
        self.uf2_status_var = tk.StringVar(
            value="Hold BOOTSEL on your Pico 2 while plugging into USB — it will mount as an RP2350 drive."
        )

        self._build_ui()
        self.refresh_ports()
        self._refresh_lookup_table()

    def disconnect(self) -> None:
        self.pico_client.disconnect()

    def get_active_help_section(self) -> str:
        sel = self.notebook.select()
        if sel == str(self.tab_post):
            return "xbox_post"
        if sel == str(self.tab_lookup):
            return "xbox_lookup"
        if sel == str(self.tab_flasher):
            return "xbox_pico"
        if sel == str(self.tab_hdd):
            return "xbox_hdd"
        if sel == str(self.tab_series_ssd):
            return "xbox_series_ssd"
        if sel == str(self.tab_board_map):
            return "xbox_rails"
        return "xbox_post"

    def _build_ui(self) -> None:
        self.notebook = ttk.Notebook(self.parent)
        self.notebook.pack(fill="both", expand=True, padx=4, pady=4)

        self.tab_post = ttk.Frame(self.notebook)
        self.tab_lookup = ttk.Frame(self.notebook)
        self.tab_flasher = ttk.Frame(self.notebook)
        self.tab_hdd = ttk.Frame(self.notebook)
        self.tab_series_ssd = ttk.Frame(self.notebook)
        self.tab_board_map = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_post, text="  1. Live POST / SMC Monitor (Pico 2)  ")
        self.notebook.add(self.tab_lookup, text="  2. Offline Error & E-Code Lookup  ")
        self.notebook.add(self.tab_flasher, text="  3. Pico 2 Flasher & Wiring  ")
        self.notebook.add(self.tab_hdd, text="  4. Xbox One HDD Prep  ")
        self.notebook.add(self.tab_series_ssd, text="  5. Series X|S SSD Cloner  ")
        self.notebook.add(self.tab_board_map, text="  6. Power Rails & Board Map  ")

        self._build_post_tab()
        self._build_lookup_tab()
        self._build_flasher_tab()
        self.hdd_panel = XboxOneHddPrepTab(
            parent=self.tab_hdd,
            root=self.root,
            make_help_button=self._make_help_button,
        )
        self.series_ssd_panel = XboxSeriesSsdClonerTab(
            parent=self.tab_series_ssd,
            root=self.root,
            ask_save_path=self._ask_save_path,
            make_help_button=self._make_help_button,
            on_jump_to_osu1=lambda: self.notebook.select(self.tab_hdd),
        )
        self.board_map_panel = XboxBoardMapTab(
            parent=self.tab_board_map,
            root=self.root,
            make_help_button=self._make_help_button,
            on_send_to_dmm=self._on_send_to_dmm,
        )

    # =========================================================================
    # SHARED RIGHT-CLICK HELPERS FOR XBOX CODES
    # =========================================================================
    def _copy_text(self, text: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update_idletasks()

    @staticmethod
    def _google_search_xbox(code: str) -> None:
        q = quote_plus(f"Xbox POST error {code}")
        webbrowser.open(f"https://www.google.com/search?q={q}")

    @staticmethod
    def _open_xboxresearch(code: str) -> None:
        webbrowser.open(f"{XBOX_ERRORS_DB_URL}?q={quote_plus(code)}")

    def _bind_code_context_menu(self, tree: ttk.Treeview, get_code_info) -> None:
        def _on_right_click(event) -> None:
            row_id = tree.identify_row(event.y)
            if not row_id:
                return
            tree.selection_set(row_id)
            tree.focus(row_id)
            info: XboxCodeInfo | None = get_code_info()
            if info is None:
                return
            code_disp = info.code if info.subsystem == "Retail E-Code" else f"0x{info.code}"
            menu = tk.Menu(tree, tearoff=0)
            menu.add_command(
                label=f"Copy Code ({code_disp})",
                command=lambda c=code_disp: self._copy_text(c),
            )
            menu.add_command(
                label="Copy Full Details & Bench Checks",
                command=lambda i=info, c=code_disp: self._copy_text(
                    f"{c} | {i.name} ({i.subsystem})\nDescription: {i.description}\nBench Checks: {i.checks}"
                ),
            )
            menu.add_separator()
            menu.add_command(
                label=f'Google Search: "Xbox POST error {info.code}"',
                command=lambda c=info.code: self._google_search_xbox(c),
            )
            menu.add_command(
                label="Lookup on errors.xboxresearch.com",
                command=lambda c=info.code: self._open_xboxresearch(c),
            )
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        def _on_ctrl_c(_event=None) -> str:
            info: XboxCodeInfo | None = get_code_info()
            if info is not None:
                code_disp = info.code if info.subsystem == "Retail E-Code" else f"0x{info.code}"
                self._copy_text(code_disp)
            return "break"

        tree.bind("<Button-3>", _on_right_click)
        tree.bind("<Control-c>", _on_ctrl_c)
        tree.bind("<Control-C>", _on_ctrl_c)

    # =========================================================================
    # XBOX SUB-TAB 1: LIVE POST / SMC MONITOR (PICO 2)
    # =========================================================================
    def _build_post_tab(self) -> None:
        pad = {"padx": 10, "pady": 4}

        # 1. Pico 2 Connection Bar
        frame_conn = ttk.LabelFrame(
            self.tab_post,
            text="1. Raspberry Pi Pico 2 / PicoDurangoPOST Connection (USB Serial @ 115200, I2C Slave 0x38)",
            padding=8,
        )
        frame_conn.pack(fill="x", **pad)

        row1 = ttk.Frame(frame_conn)
        row1.pack(fill="x")

        ttk.Label(row1, text="COM Port:").pack(side="left")
        self.port_cb = ttk.Combobox(row1, textvariable=self.port_var, state="readonly", width=34)
        self.port_cb.pack(side="left", padx=(6, 4))
        ttk.Button(row1, text="Refresh", command=self.refresh_ports).pack(side="left", padx=(0, 8))

        ttk.Label(row1, text="Console:").pack(side="left")
        ttk.Combobox(
            row1,
            textvariable=self.console_var,
            values=XBOX_CONSOLES,
            state="readonly",
            width=31,
        ).pack(side="left", padx=(4, 8))

        self.btn_connect = tk.Button(
            row1,
            text="Connect",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            width=11,
            command=self._toggle_connection,
        )
        self.btn_connect.pack(side="left", padx=(0, 8))

        self._make_help_button(
            row1,
            "xbox_post",
            "Xbox Tab 1 Help: Live POST / SMC Monitor (Pico 2)",
        ).pack(side="right", padx=(6, 0))

        pin_link = tk.Label(
            row1,
            text="Wiring & Pinouts",
            fg="#1a73e8",
            cursor="hand2",
            font=("Segoe UI", 9, "underline"),
        )
        pin_link.pack(side="right", padx=(6, 2))
        pin_link.bind("<Button-1>", lambda _e: open_xbox_pinout_window(self.root))

        row2 = ttk.Frame(frame_conn)
        row2.pack(fill="x", pady=(5, 0))
        ttk.Label(row2, text="Status:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Label(row2, textvariable=self.status_var, font=("Consolas", 9, "bold")).pack(side="left", padx=(6, 16))
        ttk.Label(
            row2,
            textvariable=self.last_code_var,
            font=("Consolas", 9, "bold"),
            foreground="#b91c1c",
        ).pack(side="left", fill="x", expand=True)

        # 2. Actions Bar
        act = ttk.Frame(self.tab_post)
        act.pack(fill="x", **pad)
        ttk.Button(act, text="Mark New Power Cycle", command=self._mark_power_cycle).pack(side="left", padx=(0, 6))
        self.btn_ctrl_c = ttk.Button(
            act, text="Pico Menu (Ctrl+C)", command=self._send_pico_ctrl_c, state="disabled"
        )
        self.btn_ctrl_c.pack(side="left", padx=(0, 6))
        self.btn_resume = ttk.Button(
            act, text="Resume POST ('post')", command=self._send_pico_resume, state="disabled"
        )
        self.btn_resume.pack(side="left", padx=(0, 6))
        ttk.Button(act, text="Clear Session", command=self._clear_session).pack(side="left", padx=(0, 12))

        ttk.Button(act, text="Export CSV", command=self._export_post_csv).pack(side="right", padx=(4, 0))
        ttk.Button(act, text="Export TXT", command=self._export_post_txt).pack(side="right", padx=(4, 0))

        # 3. PanedWindow: Live Decoded POST Table + Raw Serial Console
        paned = ttk.PanedWindow(self.tab_post, orient="vertical")
        paned.pack(fill="both", expand=True, **pad)

        # Top pane: Decoded POST timeline
        top_pane = ttk.LabelFrame(
            paned,
            text="2. Live Decoded Xbox POST / SMC Sequence (Right-click any code to Copy, Google, or open errors.xboxresearch.com)",
            padding=6,
        )
        paned.add(top_pane, weight=3)

        tree_wrap = ttk.Frame(top_pane)
        tree_wrap.pack(fill="both", expand=True)

        cols = ("idx", "elapsed", "code", "subsys", "sev", "desc", "checks")
        self.post_tree = ttk.Treeview(tree_wrap, columns=cols, show="headings", selectmode="browse")
        headings = [
            ("idx", "#", 44, "center"),
            ("elapsed", "Elapsed", 78, "e"),
            ("code", "Code", 76, "center"),
            ("subsys", "Subsys", 84, "center"),
            ("sev", "Severity", 78, "center"),
            ("desc", "Name & Description", 320, "w"),
            ("checks", "Suggested Bench Checks", 360, "w"),
        ]
        for col, title, width, anchor in headings:
            self.post_tree.heading(col, text=title)
            self.post_tree.column(col, width=width, minwidth=44, anchor=anchor, stretch=(col in ("desc", "checks")))

        self.post_tree.tag_configure("fatal", background="#fde8e8")
        self.post_tree.tag_configure("thermal", background="#ffedd5")
        self.post_tree.tag_configure("reset", background="#fef3c7")
        self.post_tree.tag_configure("hardware", background="#e0e7ff")
        self.post_tree.tag_configure("retail", background="#f3e8ff")
        self.post_tree.tag_configure("boot", background="#f0fdf4")
        self.post_tree.tag_configure("divider", background="#e5e7eb", font=("Segoe UI", 9, "bold"))

        vsb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.post_tree.yview)
        hsb = ttk.Scrollbar(tree_wrap, orient="horizontal", command=self.post_tree.xview)
        self.post_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.post_tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_wrap.rowconfigure(0, weight=1)
        tree_wrap.columnconfigure(0, weight=1)

        self.post_tree.bind("<<TreeviewSelect>>", self._on_post_select)
        self._bind_code_context_menu(self.post_tree, self._get_selected_post_info)

        ttk.Label(
            top_pane,
            textvariable=self.detail_var,
            font=("Consolas", 9),
            wraplength=1100,
            justify="left",
        ).pack(fill="x", pady=(5, 0))

        # Bottom pane: Raw Serial Console & Manual Command
        bot_pane = ttk.LabelFrame(paned, text="3. Raw Pico 2 Serial Stream & REPL Console", padding=6)
        paned.add(bot_pane, weight=1)

        self.raw_box = scrolledtext.ScrolledText(
            bot_pane,
            height=6,
            font=("Consolas", 9),
            state="disabled",
            wrap="word",
            bg="#111827",
            fg="#e5e7eb",
        )
        self.raw_box.pack(fill="both", expand=True)

        cmd_row = ttk.Frame(bot_pane)
        cmd_row.pack(fill="x", pady=(5, 0))
        ttk.Label(cmd_row, text="Send Command:").pack(side="left")
        cmd_entry = ttk.Entry(cmd_row, textvariable=self.cmd_var, font=("Consolas", 9))
        cmd_entry.pack(side="left", fill="x", expand=True, padx=6)
        cmd_entry.bind("<Return>", lambda _e: self._send_manual_cmd())
        self.btn_send = ttk.Button(cmd_row, text="Send", command=self._send_manual_cmd, state="disabled")
        self.btn_send.pack(side="left", padx=(0, 8))
        ttk.Label(
            cmd_row,
            text="Tip: Press 'Pico Menu (Ctrl+C)', then type 'help' or 'post'",
            font=("Segoe UI", 8),
            foreground="#4b5563",
        ).pack(side="right")

    def refresh_ports(self) -> None:
        ports = list_xbox_serial_ports()
        self.port_map.clear()
        labels: list[str] = []
        for dev, lbl, _is_pico in ports:
            self.port_map[lbl] = dev
            labels.append(lbl)
        self.port_cb["values"] = labels
        if labels:
            if self.port_var.get() not in labels:
                self.port_var.set(labels[0])
        else:
            self.port_var.set("")

    def _raw_log(self, text: str) -> None:
        def _append():
            self.raw_box.config(state="normal")
            self.raw_box.insert(tk.END, text + "\n")
            self.raw_box.see(tk.END)
            self.raw_box.config(state="disabled")

        self.root.after(0, _append)

    def _toggle_connection(self) -> None:
        if self.pico_client.is_connected:
            self.pico_client.disconnect()
            self._set_connected_ui(False, "Disconnected")
            self._raw_log("[INFO] Disconnected from Pico 2 serial port.")
            return

        lbl = self.port_var.get()
        dev = self.port_map.get(lbl)
        if not dev:
            messagebox.showwarning(
                "No COM Port",
                "Select your Raspberry Pi Pico 2 COM port first (or click Refresh).\n\n"
                "If your Pico 2 is brand new, flash PicoDurangoPOST (*_pico2.uf2) in Sub-Tab 3 first.",
            )
            return
        try:
            self.pico_client.connect(
                port=dev,
                baudrate=PICO_DEFAULT_BAUD,
                on_raw=lambda line: self._raw_log(f"RX < {line}"),
                on_code=lambda code, raw: self.root.after(0, lambda c=code, r=raw: self._record_post_code(c, r)),
                on_disconnect=lambda reason: self.root.after(
                    0, lambda r=reason: self._on_unexpected_disconnect(r)
                ),
            )
        except Exception as exc:
            messagebox.showerror("Serial Connection Error", str(exc))
            return

        self._cycle_start_t = time.monotonic()
        self._set_connected_ui(True, f"Connected ({dev} @ 115200)")
        self._raw_log(f"[INFO] Connected to {dev} @ 115200 baud — listening for Xbox POST codes...")

    def _set_connected_ui(self, connected: bool, status_text: str) -> None:
        self.status_var.set(status_text)
        if connected:
            self.btn_connect.config(text="Disconnect", bg="#b91c1c")
            self.btn_ctrl_c.config(state="normal")
            self.btn_resume.config(state="normal")
            self.btn_send.config(state="normal")
        else:
            self.btn_connect.config(text="Connect", bg="#1a73e8")
            self.btn_ctrl_c.config(state="disabled")
            self.btn_resume.config(state="disabled")
            self.btn_send.config(state="disabled")

    def _on_unexpected_disconnect(self, reason: str) -> None:
        self._set_connected_ui(False, "Disconnected (port lost)")
        self._raw_log(f"[WARN] Serial port closed: {reason}")

    def _record_post_code(self, code_hex: str, raw_line: str) -> None:
        if self._code_counter == 0:
            self._cycle_start_t = time.monotonic()
        self._code_counter += 1
        elapsed_ms = int((time.monotonic() - self._cycle_start_t) * 1000)
        info = lookup_xbox_code(code_hex)
        ev = XboxPostEvent(
            index=self._code_counter,
            timestamp_wall=datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3],
            elapsed_ms=elapsed_ms,
            code_hex=info.code,
            info=info,
            raw_line=raw_line,
        )
        self.events.append(ev)
        iid = str(len(self.events) - 1)
        self.post_tree.insert(
            "",
            "end",
            iid=iid,
            values=(
                str(ev.index),
                f"+{ev.elapsed_ms:,} ms",
                f"0x{ev.code_hex}",
                info.subsystem,
                info.severity.upper(),
                f"{info.name} — {info.description}",
                info.checks,
            ),
            tags=(info.severity,),
        )
        self.post_tree.see(iid)
        self.last_code_var.set(f"Last / Hang Code: 0x{ev.code_hex} — {info.name} ({info.severity.upper()})")

    def inject_test_line(self, line: str) -> list[str]:
        """Parse and record a raw PicoDurangoPOST line (used for bench testing & automated tests)."""
        self._raw_log(f"RX < {line}")
        codes = parse_pico_post_line(line)
        for c in codes:
            self._record_post_code(c, line)
        return codes

    def _mark_power_cycle(self) -> None:
        self._cycle_num += 1
        self._cycle_start_t = time.monotonic()
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        lbl = f"Power Cycle #{self._cycle_num} ({stamp})"
        ev = XboxPostEvent(
            index=0,
            timestamp_wall=stamp,
            elapsed_ms=0,
            code_hex="",
            info=XboxCodeInfo("", "", "", "info", "", ""),
            raw_line="",
            is_divider=True,
            divider_label=lbl,
        )
        self.events.append(ev)
        iid = str(len(self.events) - 1)
        self.post_tree.insert("", "end", iid=iid, values=("—", "0 ms", "CYCLE", "", "", f"--- {lbl} ---", ""), tags=("divider",))
        self.post_tree.see(iid)

    def _send_pico_ctrl_c(self) -> None:
        try:
            self.pico_client.send_ctrl_c()
            self._raw_log("TX > <CTRL+C> (Open PicoDurangoPOST REPL menu)")
        except Exception as exc:
            self._raw_log(f"[ERROR] {exc}")

    def _send_pico_resume(self) -> None:
        try:
            self.pico_client.send_text("post")
            self._raw_log("TX > post")
        except Exception as exc:
            self._raw_log(f"[ERROR] {exc}")

    def _send_manual_cmd(self) -> None:
        cmd = self.cmd_var.get().strip()
        if not cmd or not self.pico_client.is_connected:
            return
        try:
            self.pico_client.send_text(cmd)
            self._raw_log(f"TX > {cmd}")
            self.cmd_var.set("")
        except Exception as exc:
            self._raw_log(f"[ERROR] {exc}")

    def _clear_session(self) -> None:
        self.events.clear()
        self._code_counter = 0
        self._cycle_num = 1
        self._cycle_start_t = time.monotonic()
        for item in self.post_tree.get_children():
            self.post_tree.delete(item)
        self.last_code_var.set("Last / Hang Code: (waiting for console power-on)")
        self.detail_var.set("Session cleared.")

    def _get_selected_post_info(self) -> XboxCodeInfo | None:
        sel = self.post_tree.selection()
        if not sel:
            return None
        idx = int(sel[0])
        if 0 <= idx < len(self.events) and not self.events[idx].is_divider:
            return self.events[idx].info
        return None

    def _on_post_select(self, _event=None) -> None:
        info = self._get_selected_post_info()
        if info is None:
            return
        self.detail_var.set(
            f"0x{info.code} [{info.subsystem} / {info.severity.upper()}] {info.name}: "
            f"{info.description}   |   Check: {info.checks}"
        )

    def _export_post_txt(self) -> None:
        if not self.events:
            messagebox.showwarning("No Captured Codes", "Capture at least one Xbox POST code before exporting.")
            return
        out_path = self._ask_save_path(
            title="Save Xbox POST / SMC Diagnostic Log (TXT)",
            suffix="Xbox_POSTLog",
            ext=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            fallback_stem="Xbox",
        )
        if not out_path:
            return
        report = format_xbox_post_report(
            self.events,
            console_model=self.console_var.get(),
            customer_prefix=self._get_job_prefix(),
        )
        Path(out_path).write_text(report, encoding="utf-8")
        messagebox.showinfo("Export Complete", f"Saved Xbox POST log to:\n{out_path}")

    def _export_post_csv(self) -> None:
        code_events = [e for e in self.events if not e.is_divider]
        if not code_events:
            messagebox.showwarning("No Captured Codes", "Capture at least one Xbox POST code before exporting.")
            return
        out_path = self._ask_save_path(
            title="Save Xbox POST / SMC Diagnostic Log (CSV)",
            suffix="Xbox_POSTLog",
            ext=".csv",
            filetypes=[("CSV Files", "*.csv"), ("All Files", "*.*")],
            fallback_stem="Xbox",
        )
        if not out_path:
            return
        with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(
                ["Index", "Wall_Time", "Elapsed_ms", "Code", "Subsystem", "Severity", "Name", "Description", "Bench_Checks", "Raw_Line"]
            )
            for e in code_events:
                writer.writerow(
                    [
                        e.index,
                        e.timestamp_wall,
                        e.elapsed_ms,
                        f"0x{e.code_hex}",
                        e.info.subsystem,
                        e.info.severity.upper(),
                        e.info.name,
                        e.info.description,
                        e.info.checks,
                        e.raw_line,
                    ]
                )
        messagebox.showinfo("Export Complete", f"Saved Xbox POST CSV to:\n{out_path}")

    # =========================================================================
    # XBOX SUB-TAB 2: OFFLINE ERROR CODE & RETAIL E-CODE LOOKUP
    # =========================================================================
    def _build_lookup_tab(self) -> None:
        pad = {"padx": 10, "pady": 4}

        top = ttk.LabelFrame(
            self.tab_lookup,
            text="1. Search Offline Xbox POST / SMC / SP & On-Screen E-Code Database",
            padding=8,
        )
        top.pack(fill="x", **pad)

        row1 = ttk.Frame(top)
        row1.pack(fill="x")
        ttk.Label(row1, text="Filter:").pack(side="left")
        ent = ttk.Entry(row1, textvariable=self.lookup_query_var, width=26)
        ent.pack(side="left", padx=(6, 10))
        self.lookup_query_var.trace_add("write", lambda *_: self._refresh_lookup_table())

        ttk.Label(row1, text="Category:").pack(side="left")
        cat_cb = ttk.Combobox(
            row1,
            textvariable=self.lookup_cat_var,
            values=list(LOOKUP_CATEGORIES.keys()),
            state="readonly",
            width=26,
        )
        cat_cb.pack(side="left", padx=(4, 12))
        cat_cb.bind("<<ComboboxSelected>>", lambda *_: self._refresh_lookup_table())

        ttk.Label(row1, text="Decode Any Hex:").pack(side="left")
        hex_ent = ttk.Entry(row1, textvariable=self.lookup_custom_var, font=("Consolas", 9), width=10)
        hex_ent.pack(side="left", padx=(4, 4))
        hex_ent.bind("<Return>", lambda _e: self._decode_custom_code())
        ttk.Button(row1, text="Decode", command=self._decode_custom_code).pack(side="left", padx=(0, 8))

        self._make_help_button(
            row1,
            "xbox_lookup",
            "Xbox Tab 2 Help: Offline Error & E-Code Lookup",
        ).pack(side="right", padx=(6, 0))

        db_link = tk.Label(
            row1,
            text="errors.xboxresearch.com",
            fg="#1a73e8",
            cursor="hand2",
            font=("Segoe UI", 9, "underline"),
        )
        db_link.pack(side="right", padx=(6, 2))
        db_link.bind("<Button-1>", lambda _e: webbrowser.open(XBOX_ERRORS_DB_URL))

        frame_tbl = ttk.LabelFrame(
            self.tab_lookup,
            text="2. Known Xbox Diagnostic Codes (Right-click to Copy, Google, or Lookup Online)",
            padding=6,
        )
        frame_tbl.pack(fill="both", expand=True, **pad)

        wrap = ttk.Frame(frame_tbl)
        wrap.pack(fill="both", expand=True)

        cols = ("code", "subsys", "sev", "name", "desc")
        self.lookup_tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="browse")
        for col, title, width, anchor in [
            ("code", "Code", 80, "center"),
            ("subsys", "Subsystem", 104, "center"),
            ("sev", "Severity", 84, "center"),
            ("name", "Symbol / Name", 240, "w"),
            ("desc", "Description", 440, "w"),
        ]:
            self.lookup_tree.heading(col, text=title)
            self.lookup_tree.column(col, width=width, minwidth=50, anchor=anchor, stretch=(col == "desc"))

        self.lookup_tree.tag_configure("fatal", background="#fde8e8")
        self.lookup_tree.tag_configure("thermal", background="#ffedd5")
        self.lookup_tree.tag_configure("reset", background="#fef3c7")
        self.lookup_tree.tag_configure("hardware", background="#e0e7ff")
        self.lookup_tree.tag_configure("retail", background="#f3e8ff")

        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.lookup_tree.yview)
        self.lookup_tree.configure(yscrollcommand=vsb.set)
        self.lookup_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.lookup_tree.bind("<<TreeviewSelect>>", self._on_lookup_select)
        self._bind_code_context_menu(self.lookup_tree, self._get_selected_lookup_info)

        frame_det = ttk.LabelFrame(self.tab_lookup, text="3. Selected Code Bench Troubleshooting Notes", padding=6)
        frame_det.pack(fill="x", **pad)
        self.lookup_detail_box = scrolledtext.ScrolledText(
            frame_det, height=5, font=("Consolas", 9), state="disabled", wrap="word", bg="#f8f9fa"
        )
        self.lookup_detail_box.pack(fill="x")

    def _refresh_lookup_table(self) -> None:
        for item in self.lookup_tree.get_children():
            self.lookup_tree.delete(item)
        q = self.lookup_query_var.get().strip().lower()
        cat_sev = LOOKUP_CATEGORIES.get(self.lookup_cat_var.get())
        items = all_catalog_entries()
        if cat_sev:
            items = [c for c in items if c.severity == cat_sev]
        if q:
            items = [
                c
                for c in items
                if q in c.code.lower()
                or q in c.name.lower()
                or q in c.subsystem.lower()
                or q in c.description.lower()
                or q in c.checks.lower()
            ]
        self.lookup_entries = items
        for idx, c in enumerate(items):
            code_disp = c.code if c.subsystem == "Retail E-Code" else f"0x{c.code}"
            self.lookup_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(code_disp, c.subsystem, c.severity.upper(), c.name, c.description),
                tags=(c.severity,),
            )
        if items:
            self.lookup_tree.selection_set("0")
            self._write_lookup_detail(items[0])
        else:
            self._write_lookup_text("No local catalog entries match your filter. Use 'Decode Any Hex' for prefix decoding.")

    def _get_selected_lookup_info(self) -> XboxCodeInfo | None:
        sel = self.lookup_tree.selection()
        if not sel:
            return None
        idx = int(sel[0])
        return self.lookup_entries[idx] if 0 <= idx < len(self.lookup_entries) else None

    def _on_lookup_select(self, _event=None) -> None:
        info = self._get_selected_lookup_info()
        if info is not None:
            self._write_lookup_detail(info)

    def _decode_custom_code(self) -> None:
        raw = self.lookup_custom_var.get().strip()
        if not raw:
            return
        info = lookup_xbox_code(raw)
        self._write_lookup_detail(info)

    def _write_lookup_detail(self, info: XboxCodeInfo) -> None:
        code_disp = info.code if info.subsystem == "Retail E-Code" else f"0x{info.code}"
        txt = (
            f"Code        : {code_disp}   |   Name: {info.name}   |   Subsystem: {info.subsystem} ({info.severity.upper()})\n"
            f"Description : {info.description}\n"
            f"Bench Checks: {info.checks}"
        )
        self._write_lookup_text(txt)

    def _write_lookup_text(self, text: str) -> None:
        self.lookup_detail_box.config(state="normal")
        self.lookup_detail_box.delete("1.0", tk.END)
        self.lookup_detail_box.insert(tk.END, text)
        self.lookup_detail_box.config(state="disabled")

    # =========================================================================
    # XBOX SUB-TAB 3: PICO 2 UF2 FLASHER & WIRING DIAGRAMS
    # =========================================================================
    def _build_flasher_tab(self) -> None:
        pad = {"padx": 10, "pady": 4}

        frame_uf2 = ttk.LabelFrame(
            self.tab_flasher,
            text="1. One-Click PicoDurangoPOST (.uf2) Flasher for Raspberry Pi Pico 2 (RP2350) / Pico (RP2040)",
            padding=8,
        )
        frame_uf2.pack(fill="x", **pad)

        row1 = ttk.Frame(frame_uf2)
        row1.pack(fill="x", pady=(0, 6))
        ttk.Label(row1, text="BOOTSEL Drive:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.bootsel_cb = ttk.Combobox(row1, textvariable=self.bootsel_var, state="readonly", width=44)
        self.bootsel_cb.pack(side="left", padx=(6, 6))
        ttk.Button(row1, text="Scan BOOTSEL Drives", command=self._scan_bootsel_drives).pack(side="left", padx=(0, 8))

        self._make_help_button(
            row1,
            "xbox_pico",
            "Xbox Tab 3 Help: Pico 2 Flasher & Wiring",
        ).pack(side="right", padx=(6, 0))

        dl_link = tk.Label(
            row1,
            text="Download PicoDurangoPOST (.uf2)",
            fg="#1a73e8",
            cursor="hand2",
            font=("Segoe UI", 9, "underline"),
        )
        dl_link.pack(side="right", padx=(6, 2))
        dl_link.bind("<Button-1>", lambda _e: webbrowser.open(PICO_POST_RELEASES_URL))

        row2 = ttk.Frame(frame_uf2)
        row2.pack(fill="x", pady=(0, 6))
        ttk.Label(row2, text="Firmware .uf2:").pack(side="left")
        ttk.Entry(row2, textvariable=self.uf2_path_var, state="readonly").pack(
            side="left", fill="x", expand=True, padx=(6, 6)
        )
        ttk.Button(row2, text="Browse .uf2...", command=self._browse_uf2).pack(side="left", padx=(0, 6))
        tk.Button(
            row2,
            text="Flash .uf2 to Pico",
            font=("Segoe UI", 9, "bold"),
            bg="#0f766e",
            fg="white",
            command=self._flash_uf2,
        ).pack(side="left")

        ttk.Label(frame_uf2, textvariable=self.uf2_status_var, font=("Consolas", 9)).pack(anchor="w")

        frame_wire = ttk.LabelFrame(
            self.tab_flasher,
            text="2. Raspberry Pi Pico 2 & Xbox Motherboard Wiring Diagrams (I2C POST Bus)",
            padding=8,
        )
        frame_wire.pack(fill="both", expand=True, **pad)
        build_xbox_pinout_notebook(frame_wire)

    def _scan_bootsel_drives(self) -> None:
        drives = find_pico_bootsel_drives()
        self.bootsel_drives.clear()
        labels: list[str] = []
        for d in drives:
            lbl = d.label()
            self.bootsel_drives[lbl] = d
            labels.append(lbl)
        self.bootsel_cb["values"] = labels
        if labels:
            self.bootsel_var.set(labels[0])
            self.uf2_status_var.set(f"Detected {len(labels)} Pico BOOTSEL drive(s): {labels[0]}")
        else:
            self.bootsel_var.set("No BOOTSEL drive found")
            self.uf2_status_var.set(
                "No RP2350 / RPI-RP2 drive detected. Unplug Pico 2, hold BOOTSEL button, plug USB back in, then Scan."
            )

    def _browse_uf2(self) -> None:
        path_str = filedialog.askopenfilename(
            title="Select PicoDurangoPOST Firmware (.uf2)",
            filetypes=[("UF2 Firmware", "*.uf2"), ("All Files", "*.*")],
        )
        if not path_str:
            return
        ok, msg = validate_uf2_file(Path(path_str))
        if not ok:
            messagebox.showerror("Invalid UF2 File", msg)
            return
        self.uf2_path_var.set(path_str)
        self.uf2_status_var.set(f"Selected: {Path(path_str).name} — {msg}")

    def _flash_uf2(self) -> None:
        drive = self.bootsel_drives.get(self.bootsel_var.get())
        if drive is None:
            messagebox.showwarning(
                "No Pico BOOTSEL Drive",
                "Hold the BOOTSEL button while plugging in your Pico 2, then click 'Scan BOOTSEL Drives'.",
            )
            return
        uf2_str = self.uf2_path_var.get().strip()
        if not uf2_str:
            messagebox.showwarning("No .uf2 Selected", "Click 'Browse .uf2...' to select a PicoDurangoPOST .uf2 file.")
            return
        uf2_path = Path(uf2_str)
        fname_l = uf2_path.name.lower()
        if drive.is_pico2 and ("pico2" not in fname_l and "rp2350" not in fname_l):
            if not messagebox.askyesno(
                "Verify Pico 2 (RP2350) Firmware",
                f"Detected a Raspberry Pi Pico 2 (RP2350) at {drive.drive_root}, but the selected file "
                f"'{uf2_path.name}' does not have 'pico2' or 'rp2350' in its name.\n\n"
                "RP2040 builds will NOT boot on a Pico 2. Continue flashing anyway?",
                icon="warning",
            ):
                return

        def _worker():
            try:
                flash_uf2_to_drive(uf2_path, drive.drive_root)
                self.root.after(
                    0,
                    lambda: (
                        self.uf2_status_var.set(
                            f"Flashed {uf2_path.name} -> {drive.drive_root}! Pico 2 will reboot into COM port mode."
                        ),
                        self.refresh_ports(),
                        messagebox.showinfo(
                            "UF2 Flash Complete",
                            f"Copied {uf2_path.name} to {drive.drive_root}.\n\n"
                            "Your Pico 2 will automatically eject and reboot as a USB COM port.\n"
                            "Switch to Xbox Sub-Tab 1 and click 'Refresh' to connect.",
                        ),
                    ),
                )
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("UF2 Flash Error", str(exc)))

        threading.Thread(target=_worker, daemon=True).start()
