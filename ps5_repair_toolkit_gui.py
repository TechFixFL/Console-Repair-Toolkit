"""PS5 All-in-One NOR & UART Repair Toolkit (5-Tab Bench GUI)."""

from __future__ import annotations

import csv
import hashlib
import os
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from urllib.parse import quote_plus

from ps5_ch341_spi import (
    PS5_NOR_SIZE,
    CH341Cancelled,
    CH341Error,
    CH341SpiFlasher,
    check_ch341_environment,
)
from ps5_nor_core import (
    EXPECTED_SIZE,
    HDMI_TARGET_LABELS,
    HDMI_TARGET_NUVOTON,
    HDMI_TARGET_PANASONIC,
    HDMI_TARGET_REALTEK,
    RTC_EPOCH_OPTIONS,
    ErrorLogEntry,
    NorInfo,
    PatchResult,
    apply_donor_identity,
    apply_edition_patch,
    apply_fix_identity_checksum,
    apply_hdmi_patch,
    apply_serial_patch,
    build_comparison_report,
    build_job_filename,
    build_job_prefix,
    derive_double_read_paths,
    extract_error_log,
    extract_nor_info,
    format_error_log_report,
    load_toolkit_settings,
    resolve_job_directory,
    save_toolkit_settings,
    validate_nor_bytes,
)
from ps5_help_guide import attach_tooltip, open_help_window
from ps5_uart_client import (
    COMMON_BAUDRATES,
    DEFAULT_BAUDRATE,
    PS5UartClient,
    list_serial_ports,
)
from bench_dmm_tab import BenchDiagnosticsPanel
from ic_reference_tab import IcReferencePanel
from ps5_board_map_tab import Ps5BoardMapTab
from ps5_qa_usb_tab import Ps5QaUsbTab
from ps5_uart_pinouts import open_uart_pinout_window
from switch_ui_panel import SwitchSuitePanel
from xbox_ui_panel import XboxSuitePanel

BANK_OPTIONS = {
    "Auto (Newest Bank)": "auto",
    "Primary (0x1C5100)": "primary",
    "Mirror (0x1CE100)": "mirror",
}


class PS5RepairToolkitApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Console Repair Toolkit — PS5, Xbox, Switch, DMM & IC Reference")
        self.root.geometry("1220x860")
        self.root.minsize(1000, 720)

        style = ttk.Style()
        for theme in ("vista", "clam", "default"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break
        style.configure("Treeview", rowheight=23, font=("Consolas", 9))
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))
        style.configure("Platform.TNotebook.Tab", font=("Segoe UI", 10, "bold"), padding=(16, 6))

        # Persistent settings & active Customer / Job auto-naming state
        self._settings = load_toolkit_settings()
        self.customer_name_var = tk.StringVar()
        self.asset_id_var = tk.StringVar()
        self.job_prefix_preview_var = tk.StringVar()
        self.base_save_dir_var = tk.StringVar(value=str(self._settings.get("base_save_dir", "")))
        self.use_job_subfolder_var = tk.BooleanVar(value=bool(self._settings.get("use_job_subfolder", True)))

        # Shared RTC decoding preferences (used by both offline NOR & live UART tabs)
        self.epoch_label_var = tk.StringVar(value="2012-01-01 (PS5 Std)")
        self.local_tz_var = tk.BooleanVar(value=True)

        # Tab 1: Offline NOR Info & Error Log state
        self.inspect_path = tk.StringVar()
        self.inspect_bytes: bytes | None = None
        self.bank_label_var = tk.StringVar(value="Auto (Newest Bank)")
        self.hide_empty_var = tk.BooleanVar(value=True)
        self.sort_mode_var = tk.StringVar(value="Reverse Slot (63 -> 0)")
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add("write", lambda *_: self._refresh_error_table())
        self.current_info: NorInfo | None = None
        self.current_entries: list[ErrorLogEntry] = []
        self.displayed_entries: list[ErrorLogEntry] = []
        self.info_vars: dict[str, tk.StringVar] = {}

        # Tab 2: Live UART state
        self.uart_client = PS5UartClient()
        self.uart_port_map: dict[str, str] = {}
        self.uart_port_var = tk.StringVar()
        self.uart_baud_var = tk.StringVar(value=str(DEFAULT_BAUDRATE))
        self.uart_status_var = tk.StringVar(value="Disconnected")
        self.uart_cmd_var = tk.StringVar()
        self.uart_auto_csum_var = tk.BooleanVar(value=True)
        self.uart_entries: list[ErrorLogEntry] = []
        self.uart_busy = False

        # Tab 3: CH341A NOR Programmer state
        self.flash_bin_path = tk.StringVar()
        self.flash_env_var = tk.StringVar(value="Checking CH341A driver...")
        self.flash_chip_var = tk.StringVar(value="Not detected yet — click 'Detect Chip (JEDEC ID)'.")
        self.flash_status_var = tk.StringVar(value="Idle")
        self.flash_double_read_var = tk.BooleanVar(value=True)
        self.flash_auto_verify_var = tk.BooleanVar(value=True)
        self.flash_skip_blank_var = tk.BooleanVar(value=True)
        self.flash_cancel_event = threading.Event()
        self.flash_busy = False
        self.last_dumped_path: str = ""
        self.last_dumped_read2_path: str = ""
        self.last_patched_path: str = ""

        # Tab 4: Realtek / HDMI & NOR Patcher state
        self.patch_src_path = tk.StringVar()
        self.patch_src_bytes: bytes | None = None
        self.patch_src_info: NorInfo | None = None
        self.hdmi_target_var = tk.StringVar(value=HDMI_TARGET_PANASONIC)
        self.edition_target_var = tk.StringVar(value="slim")
        self.serial_edit_var = tk.StringVar()
        self.donor_path = tk.StringVar()
        self.customer_path = tk.StringVar()
        self.donor_mobo_sn_var = tk.BooleanVar(value=False)
        self.donor_macs_var = tk.BooleanVar(value=False)

        # Tab 4: NOR Diff state
        self.ref_path = tk.StringVar()
        self.pulled_path = tk.StringVar()
        self.last_diff_report: str = ""

        self._build_ui()
        self.customer_name_var.trace_add("write", lambda *_: self._update_job_preview())
        self.asset_id_var.trace_add("write", lambda *_: self._update_job_preview())
        self.base_save_dir_var.trace_add("write", lambda *_: self._on_job_folder_setting_changed())
        self.use_job_subfolder_var.trace_add("write", lambda *_: self._on_job_folder_setting_changed())
        self._update_job_preview()
        self.root.bind("<F1>", lambda _e: self._open_active_tab_help())
        self.root._app_close_cb = self._on_close  # type: ignore[attr-defined]
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _get_epoch_year(self) -> int:
        return RTC_EPOCH_OPTIONS.get(self.epoch_label_var.get(), 2012)

    def _open_help(self, section: str = "overview"):
        return open_help_window(self.root, initial_section=section)

    def _open_active_tab_help(self):
        if hasattr(self, "main_notebook"):
            sel_main = self.main_notebook.select()
            if sel_main == str(self.platform_xbox):
                return open_help_window(self.root, initial_section=self.xbox_panel.get_active_help_section())
            if sel_main == str(self.platform_switch):
                return open_help_window(self.root, initial_section=self.switch_panel.get_active_help_section())
            if sel_main == str(self.platform_dmm):
                return open_help_window(self.root, initial_section="dmm_diag")
            if sel_main == str(self.platform_ic):
                return open_help_window(self.root, initial_section="ic_ref")
        tab_map = {
            str(self.tab_errlog): "tab1",
            str(self.tab_uart): "tab2",
            str(self.tab_flasher): "tab3",
            str(self.tab_patcher): "tab4",
            str(self.tab_diff): "tab5",
            str(self.tab_board_map): "ps5_rails",
            str(self.tab_qa_usb): "ps5_qa_usb",
        }
        selected = self.notebook.select()
        return open_help_window(self.root, initial_section=tab_map.get(selected, "overview"))

    def _make_help_button(self, parent: tk.Misc, section: str, tooltip: str) -> ttk.Button:
        btn = ttk.Button(parent, text="?", width=3, command=lambda s=section: self._open_help(s))
        attach_tooltip(btn, tooltip)
        return btn

    def _on_close(self) -> None:
        self.uart_client.disconnect()
        if hasattr(self, "xbox_panel"):
            self.xbox_panel.disconnect()
        if hasattr(self, "switch_panel"):
            self.switch_panel.stop_monitors()
        if hasattr(self, "dmm_panel"):
            self.dmm_panel.disconnect()
        self.root.destroy()

    # =========================================================================
    # TOP CUSTOMER / JOB BAR & UNIFIED AUTO-NAMING SAVE HELPERS
    # =========================================================================
    def _update_job_preview(self) -> None:
        prefix = build_job_prefix(self.customer_name_var.get(), self.asset_id_var.get())
        if prefix:
            sel_main = self.main_notebook.select() if hasattr(self, "main_notebook") else ""
            if hasattr(self, "platform_xbox") and sel_main == str(self.platform_xbox):
                suffix, ext = "Xbox_POSTLog", ".txt"
            elif hasattr(self, "platform_switch") and sel_main == str(self.platform_switch):
                suffix, ext = "Switch_Diag_Checklist", ".txt"
            elif hasattr(self, "platform_dmm") and sel_main == str(self.platform_dmm):
                suffix, ext = "HDMI_Diode_Report", ".txt"
            else:
                suffix, ext = "NOR_Read1", ".bin"
            sample = build_job_filename(
                self.customer_name_var.get(),
                self.asset_id_var.get(),
                suffix,
                ext,
            )
            self.job_prefix_preview_var.set(f"Prefix: {prefix}   (e.g. {sample})")
        else:
            self.job_prefix_preview_var.set("Prefix: (none — using default filenames)")

    def _on_job_folder_setting_changed(self) -> None:
        self._settings["base_save_dir"] = self.base_save_dir_var.get().strip()
        self._settings["use_job_subfolder"] = bool(self.use_job_subfolder_var.get())
        save_toolkit_settings(self._settings)
        self._update_job_preview()

    def _clear_job_fields(self) -> None:
        self.customer_name_var.set("")
        self.asset_id_var.set("")

    def _browse_base_save_dir(self) -> None:
        current = self.base_save_dir_var.get().strip()
        kwargs: dict = {"title": "Select Base Save Folder for Customer Repair Files"}
        if current and Path(current).exists():
            kwargs["initialdir"] = current
        chosen = filedialog.askdirectory(**kwargs)
        if chosen:
            self.base_save_dir_var.set(chosen)

    def _clear_base_save_dir(self) -> None:
        self.base_save_dir_var.set("")

    def _get_job_initialdir(self, ensure_exists: bool = False) -> str | None:
        try:
            target = resolve_job_directory(
                self.base_save_dir_var.get(),
                self.customer_name_var.get(),
                self.asset_id_var.get(),
                create_subfolder=self.use_job_subfolder_var.get(),
                ensure_exists=ensure_exists,
            )
        except OSError:
            return None
        if target is None:
            return None
        if not ensure_exists and not target.exists():
            base = Path(self.base_save_dir_var.get().strip())
            return str(base) if base.exists() else None
        return str(target)

    def _open_job_folder(self) -> None:
        base_raw = self.base_save_dir_var.get().strip()
        if not base_raw:
            messagebox.showinfo(
                "No Base Folder Set",
                "Click 'Browse...' to set a Base Save Folder first. Once set, all Save dialogs will "
                "automatically open in <BaseFolder>\\<CustomerName_AssetID>\\.",
            )
            return
        folder = self._get_job_initialdir(ensure_exists=True)
        if not folder or not Path(folder).exists():
            messagebox.showerror("Folder Error", f"Could not open folder:\n{base_raw}")
            return
        try:
            os.startfile(folder)  # type: ignore[attr-defined]
        except Exception as exc:
            messagebox.showerror("Open Folder Error", str(exc))

    def _ask_save_path(
        self,
        title: str,
        suffix: str,
        ext: str,
        filetypes: list[tuple[str, str]],
        fallback_stem: str = "PS5",
    ) -> str:
        clean_ext = ext if ext.startswith(".") else f".{ext}"
        initialfile = build_job_filename(
            self.customer_name_var.get(),
            self.asset_id_var.get(),
            suffix=suffix,
            ext=clean_ext,
            fallback_stem=fallback_stem,
        )
        kwargs: dict = {
            "title": title,
            "initialfile": initialfile,
            "defaultextension": clean_ext,
            "filetypes": filetypes,
        }
        initialdir = self._get_job_initialdir(ensure_exists=True)
        if initialdir:
            kwargs["initialdir"] = initialdir
        return filedialog.asksaveasfilename(**kwargs)

    def _ask_open_path(
        self,
        title: str,
        filetypes: list[tuple[str, str]],
    ) -> str:
        kwargs: dict = {"title": title, "filetypes": filetypes}
        initialdir = self._get_job_initialdir(ensure_exists=False)
        if initialdir:
            kwargs["initialdir"] = initialdir
        return filedialog.askopenfilename(**kwargs)

    def _build_job_bar(self) -> None:
        bar = ttk.LabelFrame(
            self.root,
            text="Active Customer / Job (Auto-Names All Saved NOR Dumps, Patched BINs, Logs & Diff Reports)",
            padding=(10, 5),
        )
        bar.pack(fill="x", padx=10, pady=(8, 2))

        row1 = ttk.Frame(bar)
        row1.pack(fill="x", pady=(0, 4))

        ttk.Label(row1, text="Customer Name:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Entry(row1, textvariable=self.customer_name_var, width=24).pack(side="left", padx=(6, 12))

        ttk.Label(row1, text="Asset ID:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Entry(row1, textvariable=self.asset_id_var, width=18).pack(side="left", padx=(6, 14))

        ttk.Label(
            row1,
            textvariable=self.job_prefix_preview_var,
            font=("Consolas", 9, "bold"),
            foreground="#0f766e",
        ).pack(side="left", fill="x", expand=True)

        self.btn_global_help = self._make_help_button(
            row1,
            "overview",
            "Open README & Help Guide (press F1 for active-tab help)",
        )
        self.btn_global_help.pack(side="right", padx=(6, 0))
        ttk.Button(row1, text="Clear Job", width=10, command=self._clear_job_fields).pack(side="right", padx=(6, 0))

        row2 = ttk.Frame(bar)
        row2.pack(fill="x")

        ttk.Label(row2, text="Base Save Folder:").pack(side="left")
        ttk.Entry(row2, textvariable=self.base_save_dir_var, state="readonly").pack(
            side="left", fill="x", expand=True, padx=(6, 6)
        )
        ttk.Button(row2, text="Browse...", width=10, command=self._browse_base_save_dir).pack(side="left", padx=(0, 4))
        ttk.Button(row2, text="Clear", width=7, command=self._clear_base_save_dir).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(
            row2,
            text="Auto-create CustomerName_AssetID subfolder",
            variable=self.use_job_subfolder_var,
        ).pack(side="left", padx=(0, 10))
        ttk.Button(row2, text="Open Folder", width=11, command=self._open_job_folder).pack(side="right")

    def _build_ui(self) -> None:
        self._build_job_bar()

        # Top-level Platform Tabs: PlayStation 5 | Xbox (Pico 2)
        self.main_notebook = ttk.Notebook(self.root, style="Platform.TNotebook")
        self.main_notebook.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.main_notebook.bind("<<NotebookTabChanged>>", lambda _e: self._update_job_preview())

        self.platform_ps5 = ttk.Frame(self.main_notebook)
        self.platform_xbox = ttk.Frame(self.main_notebook)
        self.platform_switch = ttk.Frame(self.main_notebook)
        self.platform_dmm = ttk.Frame(self.main_notebook)
        self.platform_ic = ttk.Frame(self.main_notebook)

        self.main_notebook.add(self.platform_ps5, text="   PlayStation 5   ")
        self.main_notebook.add(self.platform_xbox, text="   Xbox   ")
        self.main_notebook.add(self.platform_switch, text="   Nintendo Switch / 2   ")
        self.main_notebook.add(self.platform_dmm, text="   Bench Diagnostics (DMM)   ")
        self.main_notebook.add(self.platform_ic, text="   IC Reference   ")

        # PlayStation 5 sub-tabs
        self.notebook = ttk.Notebook(self.platform_ps5)
        self.notebook.pack(fill="both", expand=True, padx=4, pady=4)

        self.tab_errlog = ttk.Frame(self.notebook)
        self.tab_uart = ttk.Frame(self.notebook)
        self.tab_flasher = ttk.Frame(self.notebook)
        self.tab_patcher = ttk.Frame(self.notebook)
        self.tab_diff = ttk.Frame(self.notebook)
        self.tab_board_map = ttk.Frame(self.notebook)
        self.tab_qa_usb = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_errlog, text="  1. NOR Info & UART Log  ")
        self.notebook.add(self.tab_uart, text="  2. Live UART Reader  ")
        self.notebook.add(self.tab_flasher, text="  3. NOR Programmer (CH341A)  ")
        self.notebook.add(self.tab_patcher, text="  4. Realtek / HDMI Patcher  ")
        self.notebook.add(self.tab_diff, text="  5. NOR Diff & Verify  ")
        self.notebook.add(self.tab_board_map, text="  6. Power Rails & Board Map  ")
        self.notebook.add(self.tab_qa_usb, text="  7. QA USB Drive Creator  ")

        self._build_errlog_tab()
        self._build_uart_tab()
        self._build_flasher_tab()
        self._build_patcher_tab()
        self._build_diff_tab()
        self.ps5_board_map_panel = Ps5BoardMapTab(
            parent=self.tab_board_map,
            root=self.root,
            make_help_button=self._make_help_button,
            on_send_to_dmm=self._send_ic_chart_to_dmm,
        )
        self.ps5_qa_usb_panel = Ps5QaUsbTab(
            parent=self.tab_qa_usb,
            root=self.root,
            make_help_button=self._make_help_button,
        )

        # Xbox sub-tabs
        self.xbox_panel = XboxSuitePanel(
            parent=self.platform_xbox,
            root=self.root,
            ask_save_path=self._ask_save_path,
            make_help_button=self._make_help_button,
            get_job_prefix=lambda: build_job_prefix(self.customer_name_var.get(), self.asset_id_var.get()),
            on_send_to_dmm=self._send_ic_chart_to_dmm,
        )

        # Nintendo Switch sub-tabs (Fault Wizard, APX/RCM Detector & Error Codes)
        self.switch_panel = SwitchSuitePanel(
            parent=self.platform_switch,
            root=self.root,
            ask_save_path=self._ask_save_path,
            make_help_button=self._make_help_button,
            get_job_prefix=lambda: build_job_prefix(self.customer_name_var.get(), self.asset_id_var.get()),
            on_open_dmm_chart=self._open_dmm_chart_by_id,
            on_popout_ic=self._popout_ic_by_id,
        )

        # Bench Diagnostics (Universal SCPI Meter + Manual Mode + Live Board Map)
        self.dmm_panel = BenchDiagnosticsPanel(
            parent=self.platform_dmm,
            root=self.root,
            ask_save_path=self._ask_save_path,
            make_help_button=self._make_help_button,
            get_job_prefix=lambda: build_job_prefix(self.customer_name_var.get(), self.asset_id_var.get()),
            is_panel_active=lambda: self.main_notebook.select() == str(self.platform_dmm),
        )

        # IC / Datasheet Reference Library (with Pop-Out Floating Windows & DMM Handoff)
        self.ic_panel = IcReferencePanel(
            parent=self.platform_ic,
            root=self.root,
            make_help_button=self._make_help_button,
            on_send_to_dmm=self._send_ic_chart_to_dmm,
        )

    def _send_ic_chart_to_dmm(self, tpl) -> None:
        self.dmm_panel.load_ad_hoc_template(tpl)
        self.main_notebook.select(self.platform_dmm)

    def _open_dmm_chart_by_id(self, template_id: str) -> None:
        if self.dmm_panel.select_template_by_id(template_id):
            self.main_notebook.select(self.platform_dmm)

    def _popout_ic_by_id(self, ic_id: str):
        return self.ic_panel.pop_out_by_id(ic_id)

    # =========================================================================
    # SHARED HELPERS FOR ERROR TABLES & EXPORT
    # =========================================================================
    def _create_error_treeview(self, parent: ttk.Frame, on_select, get_entries=None) -> ttk.Treeview:
        tree_wrap = ttk.Frame(parent)
        tree_wrap.pack(fill="both", expand=True)

        columns = ("slot", "date", "code", "desc", "state", "seq", "tsoc", "tenv")
        tree = ttk.Treeview(tree_wrap, columns=columns, show="headings", selectmode="browse")

        headings = [
            ("slot", "Slot", 46, "center"),
            ("date", "Date / CMOS Uptime", 178, "center"),
            ("code", "Code", 84, "center"),
            ("desc", "Error Description", 360, "w"),
            ("state", "OS / Sys State", 190, "w"),
            ("seq", "SeqNo", 58, "center"),
            ("tsoc", "T(SoC)", 74, "e"),
            ("tenv", "T(Env)", 74, "e"),
        ]
        for col, title, width, anchor in headings:
            tree.heading(col, text=title)
            tree.column(col, width=width, minwidth=44, anchor=anchor, stretch=(col == "desc"))

        tree.tag_configure("critical", background="#fde8e8")
        tree.tag_configure("hardware", background="#fef3c7")
        tree.tag_configure("power", background="#e8f0fe")
        tree.tag_configure("empty", foreground="#888888")

        vsb = ttk.Scrollbar(tree_wrap, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(tree_wrap, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_wrap.rowconfigure(0, weight=1)
        tree_wrap.columnconfigure(0, weight=1)
        tree.bind("<<TreeviewSelect>>", on_select)

        def _get_selected_entry() -> ErrorLogEntry | None:
            sel = tree.selection()
            if not sel or get_entries is None:
                return None
            try:
                idx = int(sel[0])
            except ValueError:
                return None
            items = get_entries()
            return items[idx] if 0 <= idx < len(items) else None

        def _copy_text(text: str) -> None:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()

        def _google_search_code(code_hex: str) -> None:
            query = quote_plus(f"PS5 UART Error {code_hex}")
            webbrowser.open(f"https://www.google.com/search?q={query}")

        def _on_right_click(event) -> None:
            row_id = tree.identify_row(event.y)
            if not row_id:
                return
            tree.selection_set(row_id)
            tree.focus(row_id)
            entry = _get_selected_entry()
            if entry is None:
                return
            code = entry.code_hex
            menu = tk.Menu(tree, tearoff=0)
            menu.add_command(
                label=f"Copy Error Code ({code})",
                command=lambda c=code: _copy_text(c),
            )
            menu.add_command(
                label="Copy Full Entry Details",
                command=lambda e=entry: _copy_text(self._format_entry_detail(e)),
            )
            menu.add_separator()
            menu.add_command(
                label=f'Google Search: "PS5 UART Error {code}"',
                command=lambda c=code: _google_search_code(c),
            )
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        def _on_ctrl_c(_event=None) -> str:
            entry = _get_selected_entry()
            if entry is not None:
                _copy_text(entry.code_hex)
            return "break"

        tree.bind("<Button-3>", _on_right_click)
        tree.bind("<Control-c>", _on_ctrl_c)
        tree.bind("<Control-C>", _on_ctrl_c)
        return tree

    @staticmethod
    def _format_entry_detail(e: ErrorLogEntry) -> str:
        return "\n".join(
            [
                f"Slot #{e.slot:02d} ({e.offset_str()})   |   Error Code: {e.code_hex} — {e.description}",
                f"Timestamp (RTC) : {e.rtc_detail_str()}",
                f"Power State     : 0x{e.pow_state_hex}  ->  OS: {e.os_state}  |  Sub/EAP: {e.eap_state}  |  Sys: {e.sys_state}",
                f"Wake UpCause    : 0x{e.up_cause_hex}  ->  {e.up_cause_str}",
                f"Sequence Step   : 0x{e.seq_no_hex}  ->  {e.seq_desc}   |   DevPm: 0x{e.dev_pm_hex} ({e.dev_pm_str})",
                f"Temperatures    : T(SoC) = {e.temp_soc_str()} (0x{e.t_soc_raw:04X})   |   T(Env) = {e.temp_env_str()} (0x{e.t_env_raw:04X})",
            ]
        )

    def _export_entries_csv(
        self,
        entries: list[ErrorLogEntry],
        suffix: str,
        fallback_stem: str = "PS5",
    ) -> None:
        out_path = self._ask_save_path(
            title="Save Decoded UART Error Log (CSV)",
            suffix=suffix,
            ext=".csv",
            filetypes=[("CSV Files", "*.csv"), ("All Files", "*.*")],
            fallback_stem=fallback_stem,
        )
        if not out_path:
            return
        with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "Slot",
                    "Source",
                    "Date_RTC",
                    "RTC_Hex",
                    "Error_Code",
                    "Description",
                    "PowState_Hex",
                    "OS_State",
                    "Sub_State",
                    "Sys_State",
                    "UpCause_Hex",
                    "UpCause",
                    "SeqNo_Hex",
                    "Sequence_Step",
                    "DevPm_Hex",
                    "DevPm",
                    "T_SoC_C",
                    "T_Env_C",
                ]
            )
            for e in entries:
                writer.writerow(
                    [
                        e.slot,
                        e.offset_str(),
                        e.rtc_str,
                        e.rtc_hex,
                        e.code_hex,
                        e.description,
                        e.pow_state_hex,
                        e.os_state,
                        e.eap_state,
                        e.sys_state,
                        e.up_cause_hex,
                        e.up_cause_str,
                        e.seq_no_hex,
                        e.seq_desc,
                        e.dev_pm_hex,
                        e.dev_pm_str,
                        "" if e.t_soc_c is None else f"{e.t_soc_c:.2f}",
                        "" if e.t_env_c is None else f"{e.t_env_c:.2f}",
                    ]
                )
        messagebox.showinfo("Export Complete", f"Saved CSV to:\n{out_path}")

    # =========================================================================
    # TAB 1: NOR INFO & OFFLINE UART ERROR LOG
    # =========================================================================
    def _build_errlog_tab(self) -> None:
        pad = {"padx": 10, "pady": 4}

        frame_file = ttk.LabelFrame(self.tab_errlog, text="1. Select 2 MB PS5 NOR Dump (.bin)", padding=8)
        frame_file.pack(fill="x", **pad)

        ttk.Label(frame_file, text="NOR Dump BIN:").pack(side="left")
        ttk.Entry(frame_file, textvariable=self.inspect_path, state="readonly").pack(
            side="left", fill="x", expand=True, padx=8
        )
        ttk.Button(frame_file, text="Browse & Extract...", command=self.select_inspect_bin).pack(side="left", padx=2)
        ttk.Button(
            frame_file,
            text="Use Pulled Dump from Diff Tab",
            command=self.load_pulled_into_inspector,
        ).pack(side="left", padx=(6, 0))
        self._make_help_button(
            frame_file,
            "tab1",
            "Tab 1 Help: NOR Info & Offline Error Log",
        ).pack(side="right", padx=(6, 0))

        # Console & NOR Info Summary
        frame_info = ttk.LabelFrame(self.tab_errlog, text="2. Console & NOR Summary", padding=8)
        frame_info.pack(fill="x", **pad)
        frame_info.columnconfigure(1, weight=1)
        frame_info.columnconfigure(3, weight=1)

        info_fields = [
            ("mobo", "Motherboard:"),
            ("hdmi", "HDMI IC / ID Csum:"),
            ("model_slot", "Edition / Slot:"),
            ("sku_region", "SKU / Region:"),
            ("serials", "Console / Mobo SN:"),
            ("firmware", "Firmware (Cur/Fac/Min):"),
            ("macs", "LAN / Wi-Fi MAC:"),
            ("magic", "NOR Integrity / MD5:"),
        ]
        for idx, (key, label) in enumerate(info_fields):
            row = idx // 2
            col_offset = (idx % 2) * 2
            var = tk.StringVar(value="-")
            self.info_vars[key] = var
            ttk.Label(frame_info, text=label, font=("Segoe UI", 9, "bold")).grid(
                row=row, column=col_offset, sticky="w", padx=(4, 6), pady=2
            )
            ttk.Label(frame_info, textvariable=var, font=("Consolas", 9)).grid(
                row=row, column=col_offset + 1, sticky="w", padx=(0, 14), pady=2
            )

        # Error Log Frame
        frame_log = ttk.LabelFrame(
            self.tab_errlog,
            text="3. Offline EMC / UART Error Log (Primary 0x1C5100 & Mirror 0x1CE100)",
            padding=8,
        )
        frame_log.pack(fill="both", expand=True, **pad)

        # Controls Row 1: Bank + Epoch + TZ + Export
        ctrl1 = ttk.Frame(frame_log)
        ctrl1.pack(fill="x", pady=(0, 4))

        ttk.Label(ctrl1, text="Log Bank:").pack(side="left")
        bank_cb = ttk.Combobox(
            ctrl1,
            textvariable=self.bank_label_var,
            values=list(BANK_OPTIONS.keys()),
            state="readonly",
            width=19,
        )
        bank_cb.pack(side="left", padx=(4, 10))
        bank_cb.bind("<<ComboboxSelected>>", lambda *_: self._reparse_inspect_log())

        ttk.Label(ctrl1, text="RTC Epoch:").pack(side="left")
        epoch_cb = ttk.Combobox(
            ctrl1,
            textvariable=self.epoch_label_var,
            values=list(RTC_EPOCH_OPTIONS.keys()),
            state="readonly",
            width=20,
        )
        epoch_cb.pack(side="left", padx=(4, 8))
        epoch_cb.bind("<<ComboboxSelected>>", lambda *_: self._reparse_inspect_log())

        ttk.Checkbutton(
            ctrl1,
            text="Local Time",
            variable=self.local_tz_var,
            command=self._reparse_inspect_log,
        ).pack(side="left", padx=(0, 10))

        ttk.Button(ctrl1, text="Export CSV...", command=self.export_errlog_csv).pack(side="right", padx=(4, 0))
        ttk.Button(ctrl1, text="Export TXT...", command=self.export_errlog_txt).pack(side="right", padx=(4, 0))
        ttk.Button(ctrl1, text="Copy Report", command=self.copy_errlog_report).pack(side="right", padx=(4, 0))

        # Controls Row 2: Filters + Count
        ctrl2 = ttk.Frame(frame_log)
        ctrl2.pack(fill="x", pady=(0, 6))

        ttk.Checkbutton(
            ctrl2,
            text="Hide Empty Slots",
            variable=self.hide_empty_var,
            command=self._refresh_error_table,
        ).pack(side="left")

        ttk.Label(ctrl2, text="Sort:").pack(side="left", padx=(10, 4))
        sort_cb = ttk.Combobox(
            ctrl2,
            textvariable=self.sort_mode_var,
            values=["Reverse Slot (63 -> 0)", "Slot Order (0 -> 63)", "RTC Newest First"],
            state="readonly",
            width=21,
        )
        sort_cb.pack(side="left", padx=(0, 10))
        sort_cb.bind("<<ComboboxSelected>>", lambda *_: self._refresh_error_table())

        ttk.Label(ctrl2, text="Filter:").pack(side="left")
        ttk.Entry(ctrl2, textvariable=self.filter_var, width=22).pack(side="left", padx=(4, 12))

        self.err_count_var = tk.StringVar(value="No dump loaded")
        ttk.Label(ctrl2, textvariable=self.err_count_var, font=("Segoe UI", 9, "bold")).pack(side="left")

        self.tree = self._create_error_treeview(
            frame_log, self._on_error_select, get_entries=lambda: self.displayed_entries
        )

        frame_detail = ttk.LabelFrame(frame_log, text="Selected Error Entry Details", padding=6)
        frame_detail.pack(fill="x", pady=(6, 0))

        self.detail_box = scrolledtext.ScrolledText(
            frame_detail,
            height=6,
            font=("Consolas", 9),
            state="disabled",
            wrap="word",
            bg="#f8f9fa",
        )
        self.detail_box.pack(fill="x")

    def select_inspect_bin(self) -> None:
        file_path = self._ask_open_path(
            title="Select 2 MB PS5 NOR Dump BIN",
            filetypes=[("Binary Files", "*.bin"), ("All Files", "*.*")],
        )
        if file_path:
            self.load_nor_for_inspection(file_path)

    def load_pulled_into_inspector(self) -> None:
        pulled = self.pulled_path.get()
        if not pulled:
            messagebox.showinfo(
                "No Pulled Dump Selected",
                "Select a 'Newly Pulled NOR Dump BIN' in the Diff tab first, or click Browse & Extract.",
            )
            return
        self.load_nor_for_inspection(pulled)

    def load_nor_for_inspection(self, path_str: str) -> None:
        path = Path(path_str)
        data, err = validate_nor_bytes(path)
        if err or data is None:
            messagebox.showerror("Invalid NOR File", err or "Could not read file.")
            return

        self.inspect_path.set(str(path))
        self.inspect_bytes = data
        self.current_info = extract_nor_info(data, filename=path.name)

        info = self.current_info
        csum_badge = f"Csum OK ({info.id_checksum_stored})" if info.id_checksum_ok else f"Csum BAD! ({info.id_checksum_stored} != {info.id_checksum_expected})"
        self.info_vars["mobo"].set(f"{info.mobo} [{info.board_id_hex}]")
        self.info_vars["hdmi"].set(f"{info.hdmi_chip_name}  |  {csum_badge}")
        self.info_vars["model_slot"].set(f"{info.model}  |  Active Slot {info.active_slot}")
        self.info_vars["sku_region"].set(f"{info.sku}  |  {info.region}")
        self.info_vars["serials"].set(f"SN: {info.console_sn}  |  MB: {info.mobo_sn}")
        self.info_vars["firmware"].set(f"{info.fw_current} / {info.fw_factory} / {info.fw_min}")
        self.info_vars["macs"].set(f"LAN: {info.lan_mac}  |  Wi-Fi: {info.wifi_mac}")
        self.info_vars["magic"].set(f"{info.magic_status}  |  MD5: {info.md5[:12]}...")

        self._reparse_inspect_log()

    def _reparse_inspect_log(self) -> None:
        if self.inspect_bytes is None:
            return
        bank_key = BANK_OPTIONS.get(self.bank_label_var.get(), "auto")
        entries, bank_used, banks_differ = extract_error_log(
            self.inspect_bytes,
            bank=bank_key,
            epoch_year=self._get_epoch_year(),
            use_local_tz=self.local_tz_var.get(),
        )
        self.current_entries = entries
        self._bank_used_label = bank_used
        self._banks_differ = banks_differ
        self._refresh_error_table()

    def _refresh_error_table(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)

        if not self.current_entries:
            self.err_count_var.set("No dump loaded")
            self._write_detail("Load a 2 MB PS5 NOR dump (.bin) to view Console Info and UART/EMC error history.")
            return

        total_logged = sum(1 for e in self.current_entries if not e.is_empty)
        entries = list(self.current_entries)

        if self.hide_empty_var.get():
            entries = [e for e in entries if not e.is_empty]

        sort_mode = self.sort_mode_var.get()
        if sort_mode == "RTC Newest First":
            entries.sort(
                key=lambda e: (not e.is_empty, e.rtc_u32 if not e.is_empty else -1, e.slot),
                reverse=True,
            )
        elif sort_mode == "Reverse Slot (63 -> 0)":
            entries.sort(key=lambda e: (not e.is_empty, e.slot), reverse=True)
        else:
            entries.sort(key=lambda e: e.slot)

        query = self.filter_var.get().strip().lower()
        if query:
            entries = [
                e
                for e in entries
                if query in e.code_hex.lower()
                or query in e.description.lower()
                or query in e.os_state.lower()
                or query in e.sys_state.lower()
                or query in e.seq_no_hex.lower()
                or query in e.seq_desc.lower()
                or query in e.up_cause_str.lower()
                or query in e.rtc_str.lower()
            ]

        self.displayed_entries = entries
        bank_note = getattr(self, "_bank_used_label", "Primary")
        diff_note = " (Primary/Mirror differ!)" if getattr(self, "_banks_differ", False) else ""
        self.err_count_var.set(f"{bank_note}{diff_note}  |  Showing {len(entries)} / {total_logged} logged")

        for idx, e in enumerate(entries):
            state_summary = "-" if e.is_empty else f"{e.os_state} / {e.sys_state}"
            self.tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    f"{e.slot:02d}",
                    e.rtc_str,
                    e.code_hex,
                    e.description,
                    state_summary,
                    e.seq_no_hex,
                    e.temp_soc_str(),
                    e.temp_env_str(),
                ),
                tags=(e.severity,),
            )

        if entries:
            self.tree.selection_set("0")
            self._write_detail(self._format_entry_detail(entries[0]))
        else:
            self._write_detail("No error entries match the current filter.")

    def _on_error_select(self, _event=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.displayed_entries):
            self._write_detail(self._format_entry_detail(self.displayed_entries[idx]))

    def _write_detail(self, text: str) -> None:
        self.detail_box.config(state="normal")
        self.detail_box.delete("1.0", tk.END)
        self.detail_box.insert(tk.END, text)
        self.detail_box.config(state="disabled")

    def copy_errlog_report(self) -> None:
        if not self.current_info:
            messagebox.showwarning("No Dump Loaded", "Load a 2 MB PS5 NOR dump first.")
            return
        report = format_error_log_report(
            self.current_info,
            self.displayed_entries if self.displayed_entries else self.current_entries,
            include_empty=not self.hide_empty_var.get(),
            source_label=getattr(self, "_bank_used_label", "NOR Dump"),
        )
        self.root.clipboard_clear()
        self.root.clipboard_append(report)
        messagebox.showinfo("Copied", "Decoded NOR Info & UART Error Log copied to clipboard.")

    def export_errlog_txt(self) -> None:
        if not self.current_info:
            messagebox.showwarning("No Dump Loaded", "Load a 2 MB PS5 NOR dump first.")
            return
        stem = Path(self.current_info.filename).stem
        out_path = self._ask_save_path(
            title="Save Decoded UART Error Log (TXT)",
            suffix="UART_ErrorLog",
            ext=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            fallback_stem=stem,
        )
        if not out_path:
            return
        report = format_error_log_report(
            self.current_info,
            self.displayed_entries if self.displayed_entries else self.current_entries,
            include_empty=not self.hide_empty_var.get(),
            source_label=getattr(self, "_bank_used_label", "NOR Dump"),
        )
        Path(out_path).write_text(report, encoding="utf-8")
        messagebox.showinfo("Export Complete", f"Saved report to:\n{out_path}")

    def export_errlog_csv(self) -> None:
        if not self.current_info:
            messagebox.showwarning("No Dump Loaded", "Load a 2 MB PS5 NOR dump first.")
            return
        stem = Path(self.current_info.filename).stem
        rows = self.displayed_entries if self.displayed_entries else self.current_entries
        self._export_entries_csv(rows, "UART_ErrorLog", fallback_stem=stem)

    # =========================================================================
    # TAB 2: LIVE UART READER
    # =========================================================================
    def _build_uart_tab(self) -> None:
        pad = {"padx": 10, "pady": 4}

        # 1. Serial Port Connection Frame
        frame_conn = ttk.LabelFrame(
            self.tab_uart,
            text="1. USB-TTL Serial Connection (3.3V Logic Only — Cross TX <-> RX, Console on AC Standby)",
            padding=8,
        )
        frame_conn.pack(fill="x", **pad)

        ttk.Label(frame_conn, text="COM Port:").pack(side="left")
        self.uart_port_cb = ttk.Combobox(frame_conn, textvariable=self.uart_port_var, state="readonly", width=36)
        self.uart_port_cb.pack(side="left", padx=(6, 4))
        ttk.Button(frame_conn, text="Refresh", command=self._refresh_uart_ports).pack(side="left", padx=(0, 10))

        ttk.Label(frame_conn, text="Baud:").pack(side="left")
        ttk.Combobox(
            frame_conn,
            textvariable=self.uart_baud_var,
            values=[str(b) for b in COMMON_BAUDRATES],
            state="readonly",
            width=9,
        ).pack(side="left", padx=(4, 10))

        self.uart_connect_btn = tk.Button(
            frame_conn,
            text="Connect",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            width=12,
            command=self._toggle_uart_connection,
        )
        self.uart_connect_btn.pack(side="left", padx=(0, 10))

        ttk.Label(frame_conn, textvariable=self.uart_status_var, font=("Segoe UI", 9, "bold")).pack(side="left")

        self._make_help_button(
            frame_conn,
            "tab2",
            "Tab 2 Help: Live UART Reader",
        ).pack(side="right", padx=(6, 0))

        pinout_link = tk.Label(
            frame_conn,
            text="UART Pinouts (By Board)",
            fg="#1a73e8",
            cursor="hand2",
            font=("Segoe UI", 9, "underline"),
        )
        pinout_link.pack(side="right", padx=(8, 2))
        pinout_link.bind("<Button-1>", lambda _e: open_uart_pinout_window(self.root))

        # 2. Actions Bar
        frame_act = ttk.Frame(self.tab_uart)
        frame_act.pack(fill="x", **pad)

        self.btn_uart_read = ttk.Button(
            frame_act,
            text="Read Error Logs (errlog 0..3F)",
            command=self._uart_read_errlogs,
            state="disabled",
        )
        self.btn_uart_read.pack(side="left", padx=(0, 6))

        self.btn_uart_ver = ttk.Button(
            frame_act,
            text="Read Version",
            command=self._uart_read_version,
            state="disabled",
        )
        self.btn_uart_ver.pack(side="left", padx=(0, 6))

        self.btn_uart_clear = ttk.Button(
            frame_act,
            text="Clear Error Logs...",
            command=self._uart_clear_errlogs,
            state="disabled",
        )
        self.btn_uart_clear.pack(side="left", padx=(0, 12))

        ttk.Label(
            frame_act,
            text="Note: Retail PS5 EMC reports T(SoC)/T(Env) snapshots inside errlog entries (no live gettemp command).",
            foreground="#555555",
        ).pack(side="left")

        ttk.Button(frame_act, text="Export CSV...", command=self._uart_export_csv).pack(side="right", padx=(4, 0))
        ttk.Button(frame_act, text="Export TXT...", command=self._uart_export_txt).pack(side="right", padx=(4, 0))

        # 3. Split Paned Window: Top = Decoded Live Table + Detail, Bottom = Raw Serial Terminal
        paned = ttk.PanedWindow(self.tab_uart, orient="vertical")
        paned.pack(fill="both", expand=True, **pad)

        top_pane = ttk.LabelFrame(
            paned, text="2. Live Decoded UART Error Log (Right-click any row to Copy Code or Google Search)", padding=6
        )
        self.uart_tree = self._create_error_treeview(
            top_pane, self._on_uart_error_select, get_entries=lambda: self.uart_entries
        )

        self.uart_detail_var = tk.StringVar(value="Connect a 3.3V USB-TTL adapter and click 'Read Error Logs'.")
        ttk.Label(top_pane, textvariable=self.uart_detail_var, font=("Consolas", 9), wraplength=1080).pack(
            fill="x", pady=(5, 0)
        )

        bot_pane = ttk.LabelFrame(paned, text="3. Raw UART Terminal & Custom EMC Command", padding=6)

        self.uart_console = scrolledtext.ScrolledText(
            bot_pane,
            height=10,
            font=("Consolas", 9),
            state="disabled",
            wrap="word",
            bg="#111827",
            fg="#e5e7eb",
            insertbackground="white",
        )
        self.uart_console.pack(fill="both", expand=True)

        cmd_bar = ttk.Frame(bot_pane)
        cmd_bar.pack(fill="x", pady=(6, 0))
        ttk.Label(cmd_bar, text="Command:").pack(side="left")
        cmd_entry = ttk.Entry(cmd_bar, textvariable=self.uart_cmd_var, font=("Consolas", 9))
        cmd_entry.pack(side="left", fill="x", expand=True, padx=6)
        cmd_entry.bind("<Return>", lambda *_: self._uart_send_custom())

        ttk.Checkbutton(cmd_bar, text="Auto EMC Checksum (:XX)", variable=self.uart_auto_csum_var).pack(
            side="left", padx=(0, 8)
        )
        self.btn_uart_send = ttk.Button(cmd_bar, text="Send", command=self._uart_send_custom, state="disabled")
        self.btn_uart_send.pack(side="left", padx=(0, 6))
        ttk.Button(cmd_bar, text="Clear Console", command=self._uart_clear_console).pack(side="left")

        paned.add(top_pane, weight=3)
        paned.add(bot_pane, weight=2)

        self._refresh_uart_ports()

    def _refresh_uart_ports(self) -> None:
        ports = list_serial_ports()
        self.uart_port_map = {label: dev for dev, label in ports}
        labels = [label for _dev, label in ports]
        self.uart_port_cb["values"] = labels
        if labels:
            if self.uart_port_var.get() not in labels:
                self.uart_port_var.set(labels[0])
        else:
            self.uart_port_var.set("(No COM ports detected)")

    def _uart_log(self, text: str) -> None:
        def _append():
            self.uart_console.config(state="normal")
            self.uart_console.insert(tk.END, text + "\n")
            self.uart_console.see(tk.END)
            self.uart_console.config(state="disabled")

        self.root.after(0, _append)

    def _uart_clear_console(self) -> None:
        self.uart_console.config(state="normal")
        self.uart_console.delete("1.0", tk.END)
        self.uart_console.config(state="disabled")

    def _set_uart_controls(self, connected: bool) -> None:
        state = "normal" if connected else "disabled"
        self.btn_uart_read.config(state=state)
        self.btn_uart_ver.config(state=state)
        self.btn_uart_clear.config(state=state)
        self.btn_uart_send.config(state=state)
        if connected:
            self.uart_connect_btn.config(text="Disconnect", bg="#d93025")
        else:
            self.uart_connect_btn.config(text="Connect", bg="#1a73e8")

    def _toggle_uart_connection(self) -> None:
        if self.uart_client.is_connected:
            self.uart_client.disconnect()
            self.uart_status_var.set("Disconnected")
            self._set_uart_controls(False)
            self._uart_log("[INFO] Serial port disconnected.")
            return

        label = self.uart_port_var.get()
        dev = self.uart_port_map.get(label)
        if not dev:
            messagebox.showwarning("No COM Port", "No valid COM port selected. Plug in your USB-TTL adapter and click Refresh.")
            return
        try:
            baud = int(self.uart_baud_var.get())
            self.uart_client.connect(
                port=dev,
                baudrate=baud,
                on_line=lambda line: self._uart_log(f"RX < {line}"),
                on_error=lambda err: self._on_uart_port_error(err),
            )
            self.uart_status_var.set(f"Connected: {dev} @ {baud}")
            self._set_uart_controls(True)
            self._uart_log(f"[INFO] Connected to {dev} at {baud} baud (8N1).")
        except Exception as exc:
            messagebox.showerror("UART Connection Failed", f"Could not open {dev}:\n{exc}")

    def _on_uart_port_error(self, err: str) -> None:
        def _handle():
            self.uart_client.disconnect()
            self.uart_status_var.set("Disconnected (Error)")
            self._set_uart_controls(False)
            self._uart_log(f"[ERROR] Serial port dropped: {err}")

        self.root.after(0, _handle)

    def _uart_send_custom(self) -> None:
        cmd = self.uart_cmd_var.get().strip()
        if not cmd or not self.uart_client.is_connected:
            return
        try:
            sent = self.uart_client.send_raw(cmd, add_checksum=self.uart_auto_csum_var.get())
            self._uart_log(f"TX > {sent}")
            self.uart_cmd_var.set("")
        except Exception as exc:
            messagebox.showerror("Send Failed", str(exc))

    def _uart_read_version(self) -> None:
        if not self.uart_client.is_connected or self.uart_busy:
            return
        self.uart_busy = True
        self.uart_status_var.set("Reading EMC version...")

        def _worker():
            try:
                self._uart_log("TX > version (with checksum)")
                replies = self.uart_client.read_version()
                summary = " | ".join(replies) if replies else "No reply (timeout)"
                self.root.after(0, lambda: self.uart_status_var.set(f"Version: {summary[:48]}"))
            except Exception as exc:
                self._uart_log(f"[ERROR] {exc}")
            finally:
                self.uart_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _uart_read_errlogs(self) -> None:
        if not self.uart_client.is_connected or self.uart_busy:
            return
        self.uart_busy = True
        epoch_year = self._get_epoch_year()
        use_local = self.local_tz_var.get()

        def _worker():
            try:
                self._uart_log("[INFO] Querying errlog 0 .. errlog 3F ...")
                entries, _raw = self.uart_client.read_error_logs(
                    max_slots=64,
                    epoch_year=epoch_year,
                    use_local_tz=use_local,
                    on_progress=lambda cur, tot: self.root.after(
                        0, lambda c=cur, t=tot: self.uart_status_var.set(f"Reading errlog {c}/{t}...")
                    ),
                )

                def _update_ui():
                    self.uart_entries = entries
                    self._populate_uart_tree(entries)
                    self.uart_status_var.set(f"Read complete: {len(entries)} error(s) found")

                self.root.after(0, _update_ui)
            except Exception as exc:
                self._uart_log(f"[ERROR] {exc}")
                self.root.after(0, lambda: messagebox.showerror("UART Read Error", str(exc)))
                self.root.after(0, lambda: self.uart_status_var.set("Read failed / timeout"))
            finally:
                self.uart_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _populate_uart_tree(self, entries: list[ErrorLogEntry]) -> None:
        for item in self.uart_tree.get_children():
            self.uart_tree.delete(item)
        for idx, e in enumerate(entries):
            state_summary = f"{e.os_state} / {e.sys_state}"
            self.uart_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    f"{e.slot:02d}",
                    e.rtc_str,
                    e.code_hex,
                    e.description,
                    state_summary,
                    e.seq_no_hex,
                    e.temp_soc_str(),
                    e.temp_env_str(),
                ),
                tags=(e.severity,),
            )
        if entries:
            self.uart_tree.selection_set("0")
            self.uart_detail_var.set(self._format_entry_detail(entries[0]).replace("\n", "   |   "))
        else:
            self.uart_detail_var.set("No errors stored in PS5 UART errlog (or log was cleared).")

    def _on_uart_error_select(self, _event=None) -> None:
        sel = self.uart_tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.uart_entries):
            e = self.uart_entries[idx]
            self.uart_detail_var.set(
                f"Slot {e.slot:02d} | {e.code_hex}: {e.description} | RTC 0x{e.rtc_hex} ({e.rtc_str}) | "
                f"PowState 0x{e.pow_state_hex} ({e.os_state}/{e.sys_state}) | UpCause: {e.up_cause_str} | "
                f"SeqNo {e.seq_no_hex}: {e.seq_desc} | DevPm: {e.dev_pm_str} | SoC {e.temp_soc_str()} / Env {e.temp_env_str()}"
            )

    def _uart_clear_errlogs(self) -> None:
        if not self.uart_client.is_connected or self.uart_busy:
            return
        if not messagebox.askyesno(
            "Confirm Clear Error Log",
            "This sends 'errlog clear' to the PS5 Southbridge and permanently erases stored UART error history.\n\n"
            "Export your current log first if needed. Continue?",
        ):
            return
        self.uart_busy = True

        def _worker():
            try:
                self._uart_log("TX > errlog clear (with checksum)")
                replies = self.uart_client.clear_error_logs()
                self.root.after(0, lambda: self.uart_status_var.set(f"Clear reply: {' '.join(replies)[:40]}"))
                self.root.after(0, lambda: self._populate_uart_tree([]))
            except Exception as exc:
                self._uart_log(f"[ERROR] {exc}")
            finally:
                self.uart_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _uart_export_txt(self) -> None:
        if not self.uart_entries:
            messagebox.showwarning("No Live Entries", "Read UART error logs first before exporting.")
            return
        out_path = self._ask_save_path(
            title="Save Live UART Error Log (TXT)",
            suffix="Live_UART_ErrorLog",
            ext=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            fallback_stem="PS5",
        )
        if not out_path:
            return
        report = format_error_log_report(None, self.uart_entries, include_empty=False, source_label="Live UART")
        Path(out_path).write_text(report, encoding="utf-8")
        messagebox.showinfo("Export Complete", f"Saved live UART report to:\n{out_path}")

    def _uart_export_csv(self) -> None:
        if not self.uart_entries:
            messagebox.showwarning("No Live Entries", "Read UART error logs first before exporting.")
            return
        self._export_entries_csv(self.uart_entries, "Live_UART_ErrorLog", fallback_stem="PS5")

    # =========================================================================
    # TAB 3: CH341A SPI NOR PROGRAMMER (READ / WRITE / VERIFY)
    # =========================================================================
    def _build_flasher_tab(self) -> None:
        pad = {"padx": 10, "pady": 4}

        # 1. Hardware & Chip Detection
        frame_hw = ttk.LabelFrame(
            self.tab_flasher,
            text="1. CH341A SPI Programmer & Chip Detection (3.3V-Modded CH341A, Jumper Pins 1-2)",
            padding=8,
        )
        frame_hw.pack(fill="x", **pad)

        hw_top = ttk.Frame(frame_hw)
        hw_top.pack(fill="x")
        ttk.Label(hw_top, text="Driver / DLL:").pack(side="left")
        ttk.Label(hw_top, textvariable=self.flash_env_var, font=("Consolas", 9, "bold")).pack(
            side="left", padx=(6, 12)
        )
        self.btn_flash_detect = tk.Button(
            hw_top,
            text="Detect Chip (JEDEC ID)",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            command=self._flash_detect_chip,
        )
        self.btn_flash_detect.pack(side="left", padx=(0, 8))

        self._make_help_button(
            hw_top,
            "tab3",
            "Tab 3 Help: CH341A NOR Programmer",
        ).pack(side="right", padx=(8, 0))

        wiring_link = tk.Label(
            hw_top,
            text="SOIC-8 / CH341A Wiring Guide",
            fg="#1a73e8",
            cursor="hand2",
            font=("Segoe UI", 9, "underline"),
        )
        wiring_link.pack(side="right")
        wiring_link.bind("<Button-1>", lambda _e: open_uart_pinout_window(self.root))

        hw_bot = ttk.Frame(frame_hw)
        hw_bot.pack(fill="x", pady=(6, 0))
        ttk.Label(hw_bot, text="Detected Chip:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Label(hw_bot, textvariable=self.flash_chip_var, font=("Consolas", 9)).pack(side="left", padx=(6, 0))

        # 2. Two-column Read vs Write/Verify cards
        mid = ttk.Frame(self.tab_flasher)
        mid.pack(fill="x", **pad)
        mid.columnconfigure(0, weight=1)
        mid.columnconfigure(1, weight=1)

        # Left Card: Read NOR
        card_read = ttk.LabelFrame(mid, text="2A. Read 2 MB NOR (Backup from Chip)", padding=8)
        card_read.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        ttk.Checkbutton(
            card_read,
            text="Read NOR Twice, Save Both Files (_Read1 / _Read2) & Compare",
            variable=self.flash_double_read_var,
        ).pack(anchor="w", pady=(0, 6))

        read_btns = ttk.Frame(card_read)
        read_btns.pack(fill="x", pady=(0, 6))
        self.btn_flash_read = tk.Button(
            read_btns,
            text="Read 2 MB NOR & Save BIN...",
            font=("Segoe UI", 9, "bold"),
            bg="#0f766e",
            fg="white",
            command=self._flash_read_nor,
        )
        self.btn_flash_read.pack(side="left", padx=(0, 6))

        handoff_row = ttk.Frame(card_read)
        handoff_row.pack(fill="x")
        self.btn_flash_to_tab1 = ttk.Button(
            handoff_row,
            text="Open Dump in Tab 1",
            command=self._flash_open_dump_tab1,
            state="disabled",
        )
        self.btn_flash_to_tab1.pack(side="left", padx=(0, 4))
        self.btn_flash_to_patcher = ttk.Button(
            handoff_row,
            text="Send to Patcher",
            command=self._flash_open_dump_patcher,
            state="disabled",
        )
        self.btn_flash_to_patcher.pack(side="left", padx=(0, 4))
        self.btn_flash_diff_reads = ttk.Button(
            handoff_row,
            text="Compare Read 1 vs 2",
            command=self._flash_open_reads_in_diff,
            state="disabled",
        )
        self.btn_flash_diff_reads.pack(side="left")

        # Right Card: Write & Verify NOR
        card_write = ttk.LabelFrame(mid, text="2B. Write / Verify 2 MB BIN on Chip", padding=8)
        card_write.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        file_row = ttk.Frame(card_write)
        file_row.pack(fill="x", pady=(0, 6))
        ttk.Entry(file_row, textvariable=self.flash_bin_path, state="readonly").pack(
            side="left", fill="x", expand=True, padx=(0, 6)
        )
        ttk.Button(file_row, text="Browse BIN...", command=self._flash_select_bin).pack(side="left", padx=(0, 4))
        ttk.Button(file_row, text="Use Last Patched", command=self._flash_use_last_patched).pack(side="left")

        opts_row = ttk.Frame(card_write)
        opts_row.pack(fill="x", pady=(0, 6))
        ttk.Checkbutton(
            opts_row, text="Auto-Verify After Write", variable=self.flash_auto_verify_var
        ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            opts_row, text="Skip Blank (0xFF) Pages", variable=self.flash_skip_blank_var
        ).pack(side="left")

        write_btns = ttk.Frame(card_write)
        write_btns.pack(fill="x")
        self.btn_flash_verify = ttk.Button(
            write_btns,
            text="Verify Chip vs BIN",
            command=self._flash_verify_nor,
        )
        self.btn_flash_verify.pack(side="left", padx=(0, 6))

        self.btn_flash_write = tk.Button(
            write_btns,
            text="Erase & Write BIN to Chip",
            font=("Segoe UI", 9, "bold"),
            bg="#b91c1c",
            fg="white",
            command=self._flash_write_nor,
        )
        self.btn_flash_write.pack(side="left", padx=(0, 6))

        self.btn_flash_cancel = ttk.Button(
            write_btns,
            text="Cancel",
            command=self._flash_cancel,
            state="disabled",
        )
        self.btn_flash_cancel.pack(side="right")

        # 3. Progress Bar
        prog_frame = ttk.Frame(self.tab_flasher)
        prog_frame.pack(fill="x", **pad)
        self.flash_progress = ttk.Progressbar(prog_frame, mode="determinate", maximum=100)
        self.flash_progress.pack(side="left", fill="x", expand=True, padx=(0, 10))
        ttk.Label(prog_frame, textvariable=self.flash_status_var, font=("Segoe UI", 9, "bold"), width=34).pack(
            side="right"
        )

        # 4. Programmer Activity Log
        frame_log = ttk.LabelFrame(self.tab_flasher, text="3. SPI Programmer Activity Log", padding=6)
        frame_log.pack(fill="both", expand=True, **pad)

        self.flash_log_box = scrolledtext.ScrolledText(
            frame_log,
            font=("Consolas", 9),
            state="disabled",
            wrap="word",
            bg="#f8f9fa",
        )
        self.flash_log_box.pack(fill="both", expand=True)

        # Check CH341A DLL & driver availability on startup
        _ok, env_msg = check_ch341_environment()
        self.flash_env_var.set(env_msg)
        self._flash_log(
            f"[INIT] {env_msg}\n"
            "[TIP] Always unplug PS5 AC power before clipping onto the NOR chip (use a 3.3V-modded CH341A).\n"
            "[TIP] Click 'Detect Chip (JEDEC ID)' first — expect EF 40 15 (Winbond W25Q16JV, 2 MB)."
        )

    def _flash_log(self, text: str) -> None:
        def _append():
            self.flash_log_box.config(state="normal")
            self.flash_log_box.insert(tk.END, text + "\n")
            self.flash_log_box.see(tk.END)
            self.flash_log_box.config(state="disabled")

        self.root.after(0, _append)

    def _flash_set_busy(self, busy: bool, status: str = "") -> None:
        self.flash_busy = busy

        def _apply():
            state = "disabled" if busy else "normal"
            self.btn_flash_detect.config(state=state)
            self.btn_flash_read.config(state=state)
            self.btn_flash_verify.config(state=state)
            self.btn_flash_write.config(state=state)
            self.btn_flash_cancel.config(state="normal" if busy else "disabled")
            if status:
                self.flash_status_var.set(status)
            if not busy:
                self.flash_progress["value"] = 0

        self.root.after(0, _apply)

    def _flash_update_progress(self, done: int, total: int, label: str) -> None:
        pct = (done / total * 100.0) if total else 0.0
        self.root.after(
            0,
            lambda: (
                self.flash_progress.configure(value=pct),
                self.flash_status_var.set(f"{label}: {pct:5.1f}% ({done // 1024:,} / {total // 1024:,} KB)"),
            ),
        )

    def _flash_cancel(self) -> None:
        if self.flash_busy:
            self.flash_cancel_event.set()
            self._flash_log("[CANCEL] Cancel requested — stopping at next safe boundary...")

    def _flash_select_bin(self) -> None:
        file_path = self._ask_open_path(
            title="Select 2 MB PS5 NOR BIN to Write or Verify",
            filetypes=[("Binary Files", "*.bin"), ("All Files", "*.*")],
        )
        if not file_path:
            return
        data, err = validate_nor_bytes(Path(file_path))
        if err or data is None:
            messagebox.showerror("Invalid NOR File", err or "Could not read file.")
            return
        self.flash_bin_path.set(file_path)
        info = extract_nor_info(data, filename=Path(file_path).name)
        self._flash_log(
            f"[FILE] Selected {Path(file_path).name} | MD5: {info.md5} | "
            f"{info.mobo} | {info.hdmi_chip_name} | ID Csum: {'OK' if info.id_checksum_ok else 'BAD!'}"
        )

    def _flash_use_last_patched(self) -> None:
        if not self.last_patched_path or not Path(self.last_patched_path).exists():
            messagebox.showinfo(
                "No Patched File Yet",
                "Apply and save a patched BIN in Tab 4 (Realtek / HDMI Patcher) first, or click Browse BIN...",
            )
            return
        self.flash_bin_path.set(self.last_patched_path)
        self._flash_log(f"[FILE] Loaded last patched BIN: {self.last_patched_path}")

    def _flash_open_dump_tab1(self) -> None:
        if self.last_dumped_path and Path(self.last_dumped_path).exists():
            self.load_nor_for_inspection(self.last_dumped_path)
            self.notebook.select(self.tab_errlog)

    def _flash_open_dump_patcher(self) -> None:
        if self.last_dumped_path and Path(self.last_dumped_path).exists():
            self._load_patch_src(self.last_dumped_path)
            self.notebook.select(self.tab_patcher)

    def _flash_open_reads_in_diff(self, path1: str | None = None, path2: str | None = None) -> None:
        p1 = path1 or self.last_dumped_path
        p2 = path2 or self.last_dumped_read2_path
        if not p1 or not p2 or not Path(p1).exists() or not Path(p2).exists():
            messagebox.showinfo(
                "No Double-Read Pair Yet",
                "Run a Double-Read in Tab 3 first so both _Read1.bin and _Read2.bin are available to compare.",
            )
            return
        self.ref_path.set(p1)
        self.pulled_path.set(p2)
        self.run_comparison()
        self.notebook.select(self.tab_diff)

    def _flash_detect_chip(self) -> None:
        if self.flash_busy:
            return
        self._flash_set_busy(True, "Detecting SPI chip...")

        def _worker():
            try:
                with CH341SpiFlasher() as fl:
                    chip = fl.read_jedec_id()
                    sr = fl.read_status()
                size_txt = f"{chip.size_bytes // (1024 * 1024)} MB" if chip.size_bytes else "Unknown size"
                summary = f"JEDEC {chip.jedec_hex}  |  {chip.manufacturer} {chip.model} ({size_txt}, {chip.voltage})  |  SR1=0x{sr:02X}"
                self.root.after(0, lambda: self.flash_chip_var.set(summary))
                self._flash_log(f"[DETECT] {summary}")
                if chip.note:
                    self._flash_log(f"         {chip.note}")
                if chip.voltage == "1.8V":
                    self.root.after(
                        0,
                        lambda: messagebox.showwarning(
                            "1.8V Flash Detected",
                            f"Detected {chip.manufacturer} {chip.model} ({chip.jedec_hex}), which is a 1.8V chip!\n\n"
                            "Ensure you are using a 1.8V SPI level-shifter adapter before reading or writing.",
                        ),
                    )
            except CH341Error as exc:
                self._flash_log(f"[ERROR] {exc}")
                self.root.after(0, lambda: messagebox.showerror("CH341A Detect Error", str(exc)))
            finally:
                self._flash_set_busy(False, "Idle")

        threading.Thread(target=_worker, daemon=True).start()

    def _flash_read_nor(self) -> None:
        if self.flash_busy:
            return
        double_read = self.flash_double_read_var.get()
        if double_read:
            out_path = self._ask_save_path(
                title="Save Double-Read 2 MB PS5 NOR Backups (_Read1 & _Read2)",
                suffix="NOR_Read1",
                ext=".bin",
                filetypes=[("Binary Files", "*.bin"), ("All Files", "*.*")],
                fallback_stem="PS5",
            )
        else:
            out_path = self._ask_save_path(
                title="Save 2 MB PS5 NOR Backup BIN",
                suffix="NOR_Backup",
                ext=".bin",
                filetypes=[("Binary Files", "*.bin"), ("All Files", "*.*")],
                fallback_stem="PS5",
            )
        if not out_path:
            return

        if double_read:
            p1, p2 = derive_double_read_paths(out_path)
        else:
            p1, p2 = Path(out_path), None

        self.flash_cancel_event.clear()
        self._flash_set_busy(True, "Reading 2 MB NOR...")

        def _worker():
            t0 = time.monotonic()
            try:
                with CH341SpiFlasher() as fl:
                    chip = fl.read_jedec_id()
                    self.root.after(
                        0,
                        lambda: self.flash_chip_var.set(
                            f"JEDEC {chip.jedec_hex}  |  {chip.manufacturer} {chip.model} ({chip.voltage})"
                        ),
                    )
                    self._flash_log(f"[READ] Chip: {chip.jedec_hex} ({chip.manufacturer} {chip.model})")
                    if chip.jedec_bytes in (b"\xFF\xFF\xFF", b"\x00\x00\x00"):
                        raise CH341Error(f"Aborted read — {chip.note}")

                    self._flash_log("[READ] Starting Pass 1 (2,097,152 bytes)...")
                    d1 = fl.read_nor(
                        PS5_NOR_SIZE,
                        progress_cb=lambda d, tot: self._flash_update_progress(d, tot, "Read Pass 1"),
                        cancel_check=self.flash_cancel_event.is_set,
                    )
                    md5_1 = hashlib.md5(d1).hexdigest().upper()
                    self._flash_log(f"[READ] Pass 1 complete — MD5: {md5_1}")

                    d2: bytes | None = None
                    md5_2 = ""
                    if double_read and p2 is not None:
                        self._flash_log("[READ] Starting Pass 2 (saving both reads & comparing)...")
                        d2 = fl.read_nor(
                            PS5_NOR_SIZE,
                            progress_cb=lambda d, tot: self._flash_update_progress(d, tot, "Read Pass 2"),
                            cancel_check=self.flash_cancel_event.is_set,
                        )
                        md5_2 = hashlib.md5(d2).hexdigest().upper()
                        self._flash_log(f"[READ] Pass 2 complete — MD5: {md5_2}")

                elapsed = time.monotonic() - t0
                p1.parent.mkdir(parents=True, exist_ok=True)
                p1.write_bytes(d1)
                info = extract_nor_info(d1, filename=p1.name)
                self.last_dumped_path = str(p1)

                if double_read and p2 is not None and d2 is not None:
                    p2.write_bytes(d2)
                    self.last_dumped_read2_path = str(p2)

                    if d1 == d2:
                        self._flash_log(
                            f"[MATCH] Double-Read VERIFIED 100% IDENTICAL ({elapsed:.1f}s) — MD5: {md5_1}\n"
                            f"        Read 1: {p1}\n"
                            f"        Read 2: {p2}\n"
                            f"        {info.mobo} | {info.model} | HDMI: {info.hdmi_chip_name} | "
                            f"SN: {info.console_sn} | ID Csum: {'OK' if info.id_checksum_ok else 'BAD'} | {info.magic_status}"
                        )
                        self.root.after(
                            0,
                            lambda: (
                                self.btn_flash_to_tab1.config(state="normal"),
                                self.btn_flash_to_patcher.config(state="normal"),
                                self.btn_flash_diff_reads.config(state="normal"),
                                messagebox.showinfo(
                                    "Double-Read Verified (100% Match)",
                                    f"Both 2 MB NOR reads matched 100% in {elapsed:.1f}s!\n\n"
                                    f"Read 1: {p1.name}\n"
                                    f"Read 2: {p2.name}\n"
                                    f"Folder: {p1.parent}\n"
                                    f"MD5 (Identical): {info.md5}\n"
                                    f"Board: {info.mobo}\n"
                                    f"HDMI IC: {info.hdmi_chip_name}\n"
                                    f"ID Checksum: {'OK' if info.id_checksum_ok else 'BAD!'}\n"
                                    f"Integrity: {info.magic_status}",
                                ),
                            ),
                        )
                    else:
                        diff_cnt = sum(1 for a, b in zip(d1, d2) if a != b)
                        self._flash_log(
                            f"[WARNING] DOUBLE-READ MISMATCH ({diff_cnt:,} differing bytes!) — DO NOT USE FOR WRITING!\n"
                            f"          Pass 1 MD5: {md5_1}  ->  {p1}\n"
                            f"          Pass 2 MD5: {md5_2}  ->  {p2}\n"
                            f"          Reseat SOIC-8 clip, hold /SSB_RESET (JL5110) low on EDM-010/020, or desolder chip."
                        )

                        def _prompt_mismatch(
                            cnt=diff_cnt,
                            path1=str(p1),
                            path2=str(p2),
                            name1=p1.name,
                            name2=p2.name,
                            h1=md5_1,
                            h2=md5_2,
                        ):
                            self.btn_flash_to_tab1.config(state="normal")
                            self.btn_flash_to_patcher.config(state="normal")
                            self.btn_flash_diff_reads.config(state="normal")
                            open_diff = messagebox.askyesno(
                                "Double-Read MISMATCH — Inspect Diff?",
                                f"WARNING: Read 1 and Read 2 DO NOT MATCH ({cnt:,} differing bytes)!\n\n"
                                f"Both files were saved for inspection:\n"
                                f"  Read 1: {name1}  (MD5: {h1})\n"
                                f"  Read 2: {name2}  (MD5: {h2})\n\n"
                                "DO NOT write either file to the console. Reseat the SOIC-8 clip, hold /SSB_RESET "
                                "(JL5110) low on EDM-010/020, or desolder the NOR chip and re-read.\n\n"
                                "Open both files in Tab 5 (NOR Diff & Verify) now to inspect the differing bytes?",
                                icon="warning",
                            )
                            if open_diff:
                                self._flash_open_reads_in_diff(path1, path2)

                        self.root.after(0, _prompt_mismatch)
                else:
                    self.last_dumped_read2_path = ""
                    self._flash_log(
                        f"[SAVED] {p1} ({elapsed:.1f}s)\n"
                        f"        {info.mobo} | {info.model} | HDMI: {info.hdmi_chip_name} | "
                        f"SN: {info.console_sn} | ID Csum: {'OK' if info.id_checksum_ok else 'BAD'} | {info.magic_status}"
                    )
                    self.root.after(
                        0,
                        lambda: (
                            self.btn_flash_to_tab1.config(state="normal"),
                            self.btn_flash_to_patcher.config(state="normal"),
                            self.btn_flash_diff_reads.config(state="disabled"),
                            messagebox.showinfo(
                                "NOR Backup Complete",
                                f"2 MB NOR dump saved successfully in {elapsed:.1f}s!\n\n"
                                f"File: {p1.name}\n"
                                f"Folder: {p1.parent}\n"
                                f"MD5: {info.md5}\n"
                                f"Board: {info.mobo}\n"
                                f"HDMI IC: {info.hdmi_chip_name}\n"
                                f"ID Checksum: {'OK' if info.id_checksum_ok else 'BAD!'}\n"
                                f"Integrity: {info.magic_status}",
                            ),
                        ),
                    )
            except CH341Cancelled as exc:
                self._flash_log(f"[CANCELLED] {exc}")
            except CH341Error as exc:
                self._flash_log(f"[ERROR] {exc}")
                self.root.after(0, lambda: messagebox.showerror("CH341A Read Error", str(exc)))
            finally:
                self._flash_set_busy(False, "Idle")

        threading.Thread(target=_worker, daemon=True).start()

    def _flash_verify_nor(self) -> None:
        if self.flash_busy:
            return
        path_str = self.flash_bin_path.get()
        if not path_str:
            messagebox.showwarning("No BIN Selected", "Select a 2 MB BIN file to verify against the chip first.")
            return
        expected, err = validate_nor_bytes(Path(path_str))
        if err or expected is None:
            messagebox.showerror("Invalid NOR File", err or "Could not read file.")
            return

        self.flash_cancel_event.clear()
        self._flash_set_busy(True, "Verifying chip against BIN...")

        def _worker():
            t0 = time.monotonic()
            try:
                with CH341SpiFlasher() as fl:
                    chip = fl.read_jedec_id()
                    self._flash_log(f"[VERIFY] Chip: {chip.jedec_hex} ({chip.manufacturer} {chip.model})")
                    if chip.jedec_bytes in (b"\xFF\xFF\xFF", b"\x00\x00\x00"):
                        raise CH341Error(f"Aborted verify — {chip.note}")
                    actual = fl.read_nor(
                        PS5_NOR_SIZE,
                        progress_cb=lambda d, tot: self._flash_update_progress(d, tot, "Verifying"),
                        cancel_check=self.flash_cancel_event.is_set,
                    )
                elapsed = time.monotonic() - t0
                if actual == expected:
                    md5 = hashlib.md5(actual).hexdigest().upper()
                    self._flash_log(f"[VERIFY] PASS — 100% byte-for-byte match ({elapsed:.1f}s, MD5: {md5})")
                    self.root.after(
                        0,
                        lambda: messagebox.showinfo(
                            "Verify PASSED",
                            f"Chip contents match {Path(path_str).name} 100%!\n\nMD5: {md5}\nTime: {elapsed:.1f}s",
                        ),
                    )
                else:
                    diffs = [i for i in range(PS5_NOR_SIZE) if actual[i] != expected[i]]
                    preview = "\n".join(
                        f"  0x{off:06X}: File=0x{expected[off]:02X}  Chip=0x{actual[off]:02X}" for off in diffs[:10]
                    )
                    self._flash_log(
                        f"[VERIFY] FAILED — {len(diffs):,} differing byte(s) ({elapsed:.1f}s):\n{preview}"
                    )
                    self.root.after(
                        0,
                        lambda: messagebox.showerror(
                            "Verify FAILED",
                            f"Chip does NOT match {Path(path_str).name}!\n"
                            f"Total differing bytes: {len(diffs):,}\n\nFirst mismatches:\n{preview}",
                        ),
                    )
            except CH341Cancelled as exc:
                self._flash_log(f"[CANCELLED] {exc}")
            except CH341Error as exc:
                self._flash_log(f"[ERROR] {exc}")
                self.root.after(0, lambda: messagebox.showerror("CH341A Verify Error", str(exc)))
            finally:
                self._flash_set_busy(False, "Idle")

        threading.Thread(target=_worker, daemon=True).start()

    def _flash_write_nor(self) -> None:
        if self.flash_busy:
            return
        path_str = self.flash_bin_path.get()
        if not path_str:
            messagebox.showwarning("No BIN Selected", "Select a 2 MB BIN file to write first.")
            return
        data, err = validate_nor_bytes(Path(path_str))
        if err or data is None:
            messagebox.showerror("Invalid NOR File", err or "Could not read file.")
            return

        info = extract_nor_info(data, filename=Path(path_str).name)
        warnings_list: list[str] = []
        if "WARNING" in info.magic_status:
            warnings_list.append(f"• {info.magic_status}")
        if not info.id_checksum_ok:
            warnings_list.append(
                f"• Identity Block Checksum is BAD ({info.id_checksum_stored} != {info.id_checksum_expected}) — "
                "writing this will cause 3 beeps on plug-in!"
            )
        warn_block = ("\n\nWARNINGS:\n" + "\n".join(warnings_list)) if warnings_list else ""

        if not messagebox.askyesno(
            "Confirm Erase & Write 2 MB NOR",
            f"You are about to ERASE and WRITE the physical PS5 NOR chip with:\n\n"
            f"File       : {info.filename}\n"
            f"Board      : {info.mobo}\n"
            f"HDMI IC    : {info.hdmi_chip_name}\n"
            f"Console SN : {info.console_sn}\n"
            f"ID Checksum: {'OK' if info.id_checksum_ok else 'BAD!'}\n"
            f"MD5        : {info.md5}"
            f"{warn_block}\n\n"
            "Ensure you have saved a verified backup first. Continue?",
        ):
            return

        auto_verify = self.flash_auto_verify_var.get()
        skip_blank = self.flash_skip_blank_var.get()
        self.flash_cancel_event.clear()
        self._flash_set_busy(True, "Preparing erase & write...")

        def _worker():
            t0 = time.monotonic()
            try:
                with CH341SpiFlasher() as fl:
                    chip = fl.read_jedec_id()
                    self._flash_log(f"[WRITE] Chip: {chip.jedec_hex} ({chip.manufacturer} {chip.model})")
                    if chip.jedec_bytes in (b"\xFF\xFF\xFF", b"\x00\x00\x00"):
                        raise CH341Error(f"Aborted write — {chip.note}")

                    self.root.after(0, lambda: self.flash_status_var.set("Erasing chip (do not unplug)..."))
                    fl.erase_chip(status_cb=lambda msg: self._flash_log(f"[ERASE] {msg}"))
                    self._flash_log("[ERASE] Chip erase complete.")

                    pages = fl.program_nor(
                        data,
                        progress_cb=lambda d, tot: self._flash_update_progress(d, tot, "Writing"),
                        cancel_check=self.flash_cancel_event.is_set,
                        skip_blank_pages=skip_blank,
                    )
                    self._flash_log(f"[WRITE] Programmed {pages:,} non-blank pages.")

                    if auto_verify:
                        self._flash_log("[VERIFY] Reading back 2 MB to verify write...")
                        readback = fl.read_nor(
                            PS5_NOR_SIZE,
                            progress_cb=lambda d, tot: self._flash_update_progress(d, tot, "Verifying"),
                            cancel_check=self.flash_cancel_event.is_set,
                        )
                        if readback != data:
                            diffs = sum(1 for a, b in zip(readback, data) if a != b)
                            raise CH341Error(
                                f"Post-write verification FAILED ({diffs:,} differing bytes)!\n"
                                "Check clip seating / 3.3V power and try writing again."
                            )
                        self._flash_log("[VERIFY] Post-write verification PASSED 100%!")

                elapsed = time.monotonic() - t0
                self._flash_log(f"[DONE] NOR write finished successfully in {elapsed:.1f}s.")
                self.root.after(
                    0,
                    lambda: messagebox.showinfo(
                        "Write Complete",
                        f"Successfully wrote {info.filename} to the NOR chip"
                        f"{' and verified 100%!' if auto_verify else '!'}\n\n"
                        f"MD5: {info.md5}\nTotal time: {elapsed:.1f}s",
                    ),
                )
            except CH341Cancelled as exc:
                self._flash_log(f"[CANCELLED] {exc}")
            except CH341Error as exc:
                self._flash_log(f"[ERROR] {exc}")
                self.root.after(0, lambda: messagebox.showerror("CH341A Write Error", str(exc)))
            finally:
                self._flash_set_busy(False, "Idle")

        threading.Thread(target=_worker, daemon=True).start()

    # =========================================================================
    # TAB 4: REALTEK / HDMI IC, CHECKSUM, EDITION, SERIAL & DONOR PATCHER
    # =========================================================================
    def _build_patcher_tab(self) -> None:
        pad = {"padx": 10, "pady": 4}

        # 1. Source NOR Dump
        frame_src = ttk.LabelFrame(self.tab_patcher, text="1. Source 2 MB PS5 NOR Dump (.bin)", padding=8)
        frame_src.pack(fill="x", **pad)

        src_top = ttk.Frame(frame_src)
        src_top.pack(fill="x")
        ttk.Label(src_top, text="Source NOR BIN:").pack(side="left")
        ttk.Entry(src_top, textvariable=self.patch_src_path, state="readonly").pack(
            side="left", fill="x", expand=True, padx=8
        )
        ttk.Button(src_top, text="Browse...", command=self._select_patch_src).pack(side="left", padx=2)
        ttk.Button(src_top, text="Use Loaded Dump from Tab 1", command=self._load_tab1_into_patcher).pack(
            side="left", padx=(6, 0)
        )
        self._make_help_button(
            src_top,
            "tab4",
            "Tab 4 Help: Realtek / HDMI Patcher",
        ).pack(side="right", padx=(6, 0))

        self.patch_status_var = tk.StringVar(value="Load a 2 MB PS5 NOR dump to inspect HDMI IC flag & checksum.")
        ttk.Label(frame_src, textvariable=self.patch_status_var, font=("Consolas", 9)).pack(
            anchor="w", pady=(6, 0)
        )

        # 2. Two-column patch controls
        mid = ttk.Frame(self.tab_patcher)
        mid.pack(fill="x", **pad)
        mid.columnconfigure(0, weight=1)
        mid.columnconfigure(1, weight=1)

        # Left Card: Realtek RTD2175P -> Panasonic / Nuvoton MN864739 HDMI Patch
        card_hdmi = ttk.LabelFrame(
            mid,
            text="2A. Realtek -> Panasonic / Nuvoton MN864739 HDMI Patch",
            padding=8,
        )
        card_hdmi.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        ttk.Label(
            card_hdmi,
            text="Converts a Realtek RTD2175P (0x01) NOR dump to Panasonic / Nuvoton MN864739 (0xFF):",
            font=("Segoe UI", 8),
            foreground="#374151",
        ).pack(anchor="w", pady=(0, 4))

        hdmi_choices = (
            (
                HDMI_TARGET_PANASONIC,
                "Full Patch (Recommended) — Set 0x1C4062=0xFF, reset pairing/flag/counter & update checksum",
            ),
            (
                HDMI_TARGET_NUVOTON,
                "Minimal Patch — Set 0x1C4062=0xFF & update 0x1C41FE checksum only",
            ),
        )
        for key, label in hdmi_choices:
            ttk.Radiobutton(card_hdmi, text=label, value=key, variable=self.hdmi_target_var).pack(
                anchor="w", pady=2
            )

        btn_hdmi_row = ttk.Frame(card_hdmi)
        btn_hdmi_row.pack(fill="x", pady=(8, 0))
        ttk.Button(btn_hdmi_row, text="Preview Byte Changes", command=self._preview_hdmi_patch).pack(
            side="left", padx=(0, 6)
        )
        tk.Button(
            btn_hdmi_row,
            text="Patch to MN864739 & Save BIN...",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            command=self._apply_and_save_hdmi_patch,
        ).pack(side="left", padx=(0, 6))
        ttk.Button(btn_hdmi_row, text="Fix Checksum Only...", command=self._fix_checksum_only).pack(side="left")

        # Right Card: Edition Flag & Serial Editor
        card_misc = ttk.LabelFrame(
            mid,
            text="2B. Console Edition (0x1C7010) & Serial Editor (0x1C7210)",
            padding=8,
        )
        card_misc.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        ed_row = ttk.Frame(card_misc)
        ed_row.pack(fill="x", pady=(0, 8))
        ttk.Label(ed_row, text="Edition:").pack(side="left")
        for val, lbl in (("slim", "Slim"), ("disc", "Disc"), ("digital", "Digital")):
            ttk.Radiobutton(ed_row, text=lbl, value=val, variable=self.edition_target_var).pack(side="left", padx=6)
        ttk.Button(ed_row, text="Apply Edition & Save...", command=self._apply_and_save_edition).pack(side="right")

        sn_row = ttk.Frame(card_misc)
        sn_row.pack(fill="x", pady=(4, 0))
        ttk.Label(sn_row, text="Console SN (17B):").pack(side="left")
        ttk.Entry(sn_row, textvariable=self.serial_edit_var, font=("Consolas", 9), width=20).pack(
            side="left", padx=6
        )
        ttk.Button(sn_row, text="Apply Serial & Save...", command=self._apply_and_save_serial).pack(side="right")

        # 3. Donor NOR Identity Transplant
        frame_donor = ttk.LabelFrame(
            self.tab_patcher,
            text="3. Donor NOR Identity Transplant (Copy Customer Serial + SKU + Current FW onto Donor NOR)",
            padding=8,
        )
        frame_donor.pack(fill="x", **pad)
        frame_donor.columnconfigure(1, weight=1)

        ttk.Label(frame_donor, text="Donor Base NOR BIN:").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Entry(frame_donor, textvariable=self.donor_path, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=8
        )
        ttk.Button(frame_donor, text="Browse...", command=self._select_donor_bin).grid(row=0, column=2)

        ttk.Label(frame_donor, text="Customer Original BIN:").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Entry(frame_donor, textvariable=self.customer_path, state="readonly").grid(
            row=1, column=1, sticky="ew", padx=8
        )
        ttk.Button(frame_donor, text="Browse...", command=self._select_customer_bin).grid(row=1, column=2)

        donor_opts = ttk.Frame(frame_donor)
        donor_opts.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        ttk.Checkbutton(donor_opts, text="Also copy Mobo Serial (0x1C7200)", variable=self.donor_mobo_sn_var).pack(
            side="left", padx=(0, 12)
        )
        ttk.Checkbutton(
            donor_opts,
            text="Also copy LAN & Wi-Fi MACs (recomputes 0x1C41FE checksum)",
            variable=self.donor_macs_var,
        ).pack(side="left")
        ttk.Button(
            donor_opts,
            text="Transplant Identity & Save BIN...",
            command=self._apply_and_save_donor_transplant,
        ).pack(side="right")

        # 4. Patch Preview & Audit Log
        frame_preview = ttk.LabelFrame(
            self.tab_patcher,
            text="4. Byte-Level Patch Preview & Verification Log (Originals are NEVER overwritten silently)",
            padding=8,
        )
        frame_preview.pack(fill="both", expand=True, **pad)

        self.patch_log_box = scrolledtext.ScrolledText(
            frame_preview,
            font=("Consolas", 9),
            state="disabled",
            wrap="word",
            bg="#f8f9fa",
        )
        self.patch_log_box.pack(fill="both", expand=True)

    def _write_patch_log(self, text: str) -> None:
        self.patch_log_box.config(state="normal")
        self.patch_log_box.delete("1.0", tk.END)
        self.patch_log_box.insert(tk.END, text)
        self.patch_log_box.config(state="disabled")

    def _load_patch_src(self, path_str: str) -> None:
        path = Path(path_str)
        data, err = validate_nor_bytes(path)
        if err or data is None:
            messagebox.showerror("Invalid NOR File", err or "Could not read file.")
            return
        self.patch_src_path.set(str(path))
        self.patch_src_bytes = data
        info = extract_nor_info(data, filename=path.name)
        self.patch_src_info = info
        self.serial_edit_var.set("" if info.console_sn == "-" else info.console_sn)

        csum_txt = f"OK ({info.id_checksum_stored})" if info.id_checksum_ok else f"BAD ({info.id_checksum_stored} != expected {info.id_checksum_expected})"
        self.patch_status_var.set(
            f"Detected: {info.mobo}  |  HDMI IC: {info.hdmi_chip_name}  |  Edition: {info.model}  |  ID Csum: {csum_txt}"
        )
        self._write_patch_log(
            f"Loaded Source NOR: {path.name}\n"
            f"  Motherboard : {info.mobo} [{info.board_id_hex}]\n"
            f"  HDMI IC     : {info.hdmi_chip_name} (offset 0x1C4062)\n"
            f"  ID Checksum : {csum_txt} (offset 0x1C41FE-0x1C41FF)\n"
            f"  Edition     : {info.model}   |   Console SN: {info.console_sn}   |   SKU: {info.sku}\n\n"
            "Select a target above and click 'Preview Byte Changes' or 'Apply & Save BIN...'."
        )

    def _select_patch_src(self) -> None:
        file_path = self._ask_open_path(
            title="Select Source 2 MB PS5 NOR Dump BIN",
            filetypes=[("Binary Files", "*.bin"), ("All Files", "*.*")],
        )
        if file_path:
            self._load_patch_src(file_path)

    def _load_tab1_into_patcher(self) -> None:
        p = self.inspect_path.get()
        if not p:
            messagebox.showinfo("No Dump Loaded", "Load a NOR dump in Tab 1 first, or click Browse...")
            return
        self._load_patch_src(p)

    def _save_patch_result(self, result: PatchResult, suffix: str, fallback_stem: str, header: str) -> None:
        out_path = self._ask_save_path(
            title="Save Patched 2 MB PS5 NOR BIN",
            suffix=suffix,
            ext=".bin",
            filetypes=[("Binary Files", "*.bin"), ("All Files", "*.*")],
            fallback_stem=fallback_stem,
        )
        if not out_path:
            return
        Path(out_path).write_bytes(result.data)
        self.last_patched_path = out_path
        info_after = extract_nor_info(result.data, filename=Path(out_path).name)
        lines = [
            header,
            f"Saved To    : {out_path}",
            f"Output Size : {len(result.data):,} bytes",
            f"Output MD5  : {info_after.md5}",
            f"HDMI IC     : {info_after.hdmi_chip_name}",
            f"ID Checksum : {'OK' if info_after.id_checksum_ok else 'BAD'} ({info_after.id_checksum_stored})",
            "-" * 74,
            "Applied Byte Changes:",
        ]
        lines.extend(c.format_line() for c in result.changes)
        self._write_patch_log("\n".join(lines))
        messagebox.showinfo("Patched NOR Saved", f"Saved patched 2 MB NOR dump to:\n{out_path}")

    def _preview_hdmi_patch(self) -> None:
        if self.patch_src_bytes is None:
            messagebox.showwarning("No Source NOR", "Select a source 2 MB NOR dump first.")
            return
        target = self.hdmi_target_var.get()
        mode_lbl = (
            "Realtek -> Panasonic/Nuvoton MN864739 (Full Patch)"
            if target == HDMI_TARGET_PANASONIC
            else "Realtek -> Panasonic/Nuvoton MN864739 (Minimal Patch)"
        )
        res = apply_hdmi_patch(self.patch_src_bytes, target)
        lines = [
            f"PREVIEW — {mode_lbl} (No file written yet)",
            "-" * 74,
        ]
        if self.patch_src_info is not None and self.patch_src_info.hdmi_chip_raw == 0xFF:
            lines.append("NOTE: Source dump already has 0x1C4062 = 0xFF (Panasonic / Nuvoton MN864739).")
        lines.extend(c.format_line() for c in res.changes)
        self._write_patch_log("\n".join(lines))

    def _apply_and_save_hdmi_patch(self) -> None:
        if self.patch_src_bytes is None or self.patch_src_info is None:
            messagebox.showwarning("No Source NOR", "Select a source 2 MB NOR dump first.")
            return
        if self.patch_src_info.hdmi_chip_raw == 0xFF and self.patch_src_info.id_checksum_ok:
            if not messagebox.askyesno(
                "Already Set to MN864739",
                "This NOR dump already has 0x1C4062 = 0xFF (Panasonic / Nuvoton MN864739) "
                "and a valid checksum.\n\nDo you still want to apply the patch and save a new copy?",
            ):
                return
        target = self.hdmi_target_var.get()
        res = apply_hdmi_patch(self.patch_src_bytes, target)
        stem = Path(self.patch_src_info.filename).stem
        suffix = "MN864739_PATCHED" if target == HDMI_TARGET_PANASONIC else "MN864739_MIN_PATCHED"
        mode_lbl = (
            "Realtek -> Panasonic/Nuvoton MN864739 (Full Patch)"
            if target == HDMI_TARGET_PANASONIC
            else "Realtek -> Panasonic/Nuvoton MN864739 (Minimal Patch)"
        )
        self._save_patch_result(
            res,
            suffix,
            stem,
            f"HDMI PATCH APPLIED: {mode_lbl}",
        )

    def _fix_checksum_only(self) -> None:
        if self.patch_src_bytes is None or self.patch_src_info is None:
            messagebox.showwarning("No Source NOR", "Select a source 2 MB NOR dump first.")
            return
        res = apply_fix_identity_checksum(self.patch_src_bytes)
        stem = Path(self.patch_src_info.filename).stem
        self._save_patch_result(res, "CSUM_FIXED", stem, "IDENTITY BLOCK CHECKSUM RECALCULATED")

    def _apply_and_save_edition(self) -> None:
        if self.patch_src_bytes is None or self.patch_src_info is None:
            messagebox.showwarning("No Source NOR", "Select a source 2 MB NOR dump first.")
            return
        ed = self.edition_target_var.get()
        res = apply_edition_patch(self.patch_src_bytes, ed)
        stem = Path(self.patch_src_info.filename).stem
        self._save_patch_result(res, ed.upper(), stem, f"CONSOLE EDITION SET TO: {ed.upper()}")

    def _apply_and_save_serial(self) -> None:
        if self.patch_src_bytes is None or self.patch_src_info is None:
            messagebox.showwarning("No Source NOR", "Select a source 2 MB NOR dump first.")
            return
        try:
            res = apply_serial_patch(self.patch_src_bytes, self.serial_edit_var.get())
        except ValueError as exc:
            messagebox.showerror("Invalid Serial", str(exc))
            return
        stem = Path(self.patch_src_info.filename).stem
        self._save_patch_result(res, "SN_PATCHED", stem, "CONSOLE SERIAL UPDATED")

    def _select_donor_bin(self) -> None:
        file_path = self._ask_open_path(
            title="Select Donor Base 2 MB NOR BIN",
            filetypes=[("Binary Files", "*.bin"), ("All Files", "*.*")],
        )
        if not file_path:
            return
        data, err = validate_nor_bytes(Path(file_path))
        if err or data is None:
            messagebox.showerror("Invalid Donor BIN", err or "Could not read file.")
            return
        self.donor_path.set(file_path)

    def _select_customer_bin(self) -> None:
        file_path = self._ask_open_path(
            title="Select Customer Original 2 MB NOR BIN",
            filetypes=[("Binary Files", "*.bin"), ("All Files", "*.*")],
        )
        if not file_path:
            return
        data, err = validate_nor_bytes(Path(file_path))
        if err or data is None:
            messagebox.showerror("Invalid Customer BIN", err or "Could not read file.")
            return
        self.customer_path.set(file_path)

    def _apply_and_save_donor_transplant(self) -> None:
        if not self.donor_path.get() or not self.customer_path.get():
            messagebox.showwarning("Missing Files", "Select both Donor Base NOR BIN and Customer Original BIN.")
            return
        d_data, d_err = validate_nor_bytes(Path(self.donor_path.get()))
        c_data, c_err = validate_nor_bytes(Path(self.customer_path.get()))
        if d_err or d_data is None:
            messagebox.showerror("Invalid Donor BIN", d_err or "Could not read donor file.")
            return
        if c_err or c_data is None:
            messagebox.showerror("Invalid Customer BIN", c_err or "Could not read customer file.")
            return
        res = apply_donor_identity(
            d_data,
            c_data,
            include_mobo_sn=self.donor_mobo_sn_var.get(),
            include_macs=self.donor_macs_var.get(),
        )
        stem = Path(self.customer_path.get()).stem
        self._save_patch_result(res, "DONOR_TRANSPLANT", stem, "DONOR NOR IDENTITY TRANSPLANT COMPLETE")

    # =========================================================================
    # TAB 4: NOR DIFF & PATCH VERIFICATION
    # =========================================================================
    def _build_diff_tab(self) -> None:
        pad = {"padx": 10, "pady": 6}

        frame_files = ttk.LabelFrame(
            self.tab_diff,
            text=f"1. Select NOR Binary Files (Must be {EXPECTED_SIZE:,} bytes / 2 MB)",
            padding=10,
        )
        frame_files.pack(fill="x", **pad)
        frame_files.columnconfigure(1, weight=1)

        ttk.Label(frame_files, text="Original Patched Reference BIN:").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(frame_files, textvariable=self.ref_path, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=8
        )
        ttk.Button(frame_files, text="Browse...", width=12, command=self.select_ref).grid(row=0, column=2)

        ttk.Label(frame_files, text="Newly Pulled NOR Dump BIN:").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(frame_files, textvariable=self.pulled_path, state="readonly").grid(
            row=1, column=1, sticky="ew", padx=8
        )
        ttk.Button(frame_files, text="Browse...", width=12, command=self.select_pulled).grid(row=1, column=2)

        frame_btn = ttk.Frame(self.tab_diff)
        frame_btn.pack(fill="x", **pad)

        tk.Button(
            frame_btn,
            text="Compare NOR Dumps & Verify Patch",
            font=("Segoe UI", 10, "bold"),
            bg="#1a73e8",
            fg="white",
            height=2,
            command=self.run_comparison,
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))

        ttk.Button(
            frame_btn,
            text="Inspect Pulled Dump Errors ->",
            command=self.open_pulled_in_errlog_tab,
        ).pack(side="left", fill="y", padx=(0, 6))

        ttk.Button(
            frame_btn,
            text="Export Report (.txt)",
            command=self.export_diff_report,
        ).pack(side="left", fill="y")

        self._make_help_button(
            frame_btn,
            "tab5",
            "Tab 5 Help: NOR Diff & Verify",
        ).pack(side="right", padx=(6, 0))

        frame_out = ttk.LabelFrame(self.tab_diff, text="2. Verification & Diff Report", padding=8)
        frame_out.pack(fill="both", expand=True, **pad)

        self.report_box = scrolledtext.ScrolledText(
            frame_out,
            font=("Consolas", 9),
            state="disabled",
            wrap="word",
            bg="#f8f9fa",
        )
        self.report_box.pack(fill="both", expand=True)

    def select_ref(self) -> None:
        file_path = self._ask_open_path(
            title="Select Original Patched Reference BIN",
            filetypes=[("Binary Files", "*.bin"), ("All Files", "*.*")],
        )
        if not file_path:
            return
        data, err = validate_nor_bytes(Path(file_path))
        if err or data is None:
            messagebox.showerror("Invalid NOR File", err or "Could not read file.")
            return
        self.ref_path.set(file_path)

    def select_pulled(self) -> None:
        file_path = self._ask_open_path(
            title="Select Newly Pulled NOR Dump BIN",
            filetypes=[("Binary Files", "*.bin"), ("All Files", "*.*")],
        )
        if not file_path:
            return
        data, err = validate_nor_bytes(Path(file_path))
        if err or data is None:
            messagebox.showerror("Invalid NOR File", err or "Could not read file.")
            return
        self.pulled_path.set(file_path)

    def _write_diff_report(self, text: str) -> None:
        self.last_diff_report = text
        self.report_box.config(state="normal")
        self.report_box.delete("1.0", tk.END)
        self.report_box.insert(tk.END, text)
        self.report_box.config(state="disabled")

    def run_comparison(self) -> None:
        if not self.ref_path.get() or not self.pulled_path.get():
            messagebox.showwarning(
                "Missing Files",
                "Please select both the Original Patched BIN and the Newly Pulled Dump.",
            )
            return

        p1 = Path(self.ref_path.get())
        p2 = Path(self.pulled_path.get())
        data1, err1 = validate_nor_bytes(p1)
        if err1 or data1 is None:
            messagebox.showerror("Invalid Reference BIN", err1 or "Could not read file.")
            return
        data2, err2 = validate_nor_bytes(p2)
        if err2 or data2 is None:
            messagebox.showerror("Invalid Pulled Dump BIN", err2 or "Could not read file.")
            return

        report = build_comparison_report(
            data1,
            data2,
            p1.name,
            p2.name,
            epoch_year=self._get_epoch_year(),
            use_local_tz=self.local_tz_var.get(),
        )
        self._write_diff_report(report)

    def open_pulled_in_errlog_tab(self) -> None:
        pulled = self.pulled_path.get()
        if not pulled:
            messagebox.showwarning("Missing Pulled Dump", "Please select a Newly Pulled NOR Dump BIN first.")
            return
        self.load_nor_for_inspection(pulled)
        self.notebook.select(self.tab_errlog)

    def export_diff_report(self) -> None:
        if not self.last_diff_report:
            messagebox.showwarning("No Report", "Run a comparison first before exporting.")
            return
        out_path = self._ask_save_path(
            title="Save NOR Diff Report",
            suffix="NOR_Diff_Report",
            ext=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            fallback_stem="PS5",
        )
        if not out_path:
            return
        Path(out_path).write_text(self.last_diff_report, encoding="utf-8")
        messagebox.showinfo("Export Complete", f"Saved diff report to:\n{out_path}")


def main() -> None:
    root = tk.Tk()
    PS5RepairToolkitApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
