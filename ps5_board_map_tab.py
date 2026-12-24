"""PS5 Sub-Tab 6: Interactive Per-Revision Power Rails, Fuses & Local Board Photo Pin-Map Annotator."""

from __future__ import annotations

import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

try:
    from PIL import Image, ImageTk  # type: ignore
    PIL_AVAILABLE = True
except Exception:
    Image = None
    ImageTk = None
    PIL_AVAILABLE = False

from ps5_board_rails import (
    PSDEVWIKI_PS5_URL,
    REPAIR_WIKI_PS5_URL,
    REPAIR_WIKI_SLIM_URL,
    RETROSIX_PS5_URL,
    BoardPhotoMapData,
    BoardRailSpec,
    Ps5BoardRevisionSpec,
    get_board_map_entry,
    get_bundled_board_photo,
    get_default_board_pins,
    get_ps5_board_revisions,
    load_all_board_maps,
    revision_rails_to_dmm_template,
    save_all_board_maps,
)

WIKIMEDIA_EDM010_URL = "https://commons.wikimedia.org/wiki/Category:PlayStation_5_motherboards"

STATE_COLORS = {
    "standby": ("#2563eb", "#ffffff"),   # Blue
    "power_on": ("#dc2626", "#ffffff"),  # Red
    "fuse": ("#d97706", "#ffffff"),      # Amber
}

STATE_LABELS = {
    "standby": "STANDBY",
    "power_on": "POWER-ON",
    "fuse": "FUSE (0Ω)",
}

MIN_ZOOM = 0.5
MAX_ZOOM = 10.0


def _load_pil_or_tk_image(path: Path):
    """Return (PIL.Image or None, tk.PhotoImage fallback or None)."""
    if PIL_AVAILABLE and Image is not None:
        return Image.open(path).convert("RGBA"), None
    return None, tk.PhotoImage(file=str(path))


def render_pil_viewport(
    pil_img,
    canvas_w: int,
    canvas_h: int,
    zoom: float,
    pan_x: float,
    pan_y: float,
):
    """Crop only the visible viewport region of pil_img and resize it for fast, low-RAM zoom up to 1000%.

    Returns (tk_photo, draw_x, draw_y, full_img_box=(x0, y0, dw, dh)).
    """
    iw, ih = pil_img.size
    base_scale = min((canvas_w - 20) / max(1, iw), (canvas_h - 20) / max(1, ih))
    scale = max(1e-4, base_scale * zoom)
    dw = iw * scale
    dh = ih * scale

    # Full virtual image rectangle on the canvas
    x0 = (canvas_w - dw) / 2.0 + pan_x
    y0 = (canvas_h - dh) / 2.0 + pan_y
    full_box = (x0, y0, dw, dh)

    # Intersect virtual image rectangle with visible canvas [0..canvas_w, 0..canvas_h]
    vis_x0 = max(0.0, x0)
    vis_y0 = max(0.0, y0)
    vis_x1 = min(float(canvas_w), x0 + dw)
    vis_y1 = min(float(canvas_h), y0 + dh)

    if vis_x1 <= vis_x0 + 1 or vis_y1 <= vis_y0 + 1:
        return None, 0.0, 0.0, full_box

    # Map visible canvas box back to source image pixel coordinates
    src_x0 = max(0, int((vis_x0 - x0) / scale))
    src_y0 = max(0, int((vis_y0 - y0) / scale))
    src_x1 = min(iw, int((vis_x1 - x0) / scale) + 1)
    src_y1 = min(ih, int((vis_y1 - y0) / scale) + 1)
    if src_x1 <= src_x0 or src_y1 <= src_y0:
        return None, 0.0, 0.0, full_box

    cropped = pil_img.crop((src_x0, src_y0, src_x1, src_y1))
    out_w = max(1, int(round((src_x1 - src_x0) * scale)))
    out_h = max(1, int(round((src_y1 - src_y0) * scale)))
    # Use BILINEAR during interactive zoom/pan for super-fast rendering
    resample = Image.Resampling.BILINEAR if zoom > 1.5 else Image.Resampling.LANCZOS
    resized = cropped.resize((out_w, out_h), resample)
    tk_photo = ImageTk.PhotoImage(resized)
    draw_x = x0 + src_x0 * scale
    draw_y = y0 + src_y0 * scale
    return tk_photo, draw_x, draw_y, full_box


class Ps5BoardMapTab:
    """Interactive PS5 Board Revision Standby/Power-On Voltage Map & Local Photo Pin Annotator."""

    def __init__(
        self,
        parent: ttk.Frame,
        root: tk.Tk,
        make_help_button,
        on_send_to_dmm,
        store_path: Path | None = None,
        *,
        platform_name: str = "PS5",
        help_section: str = "ps5_rails",
        help_tooltip: str = "PS5 Power Rails & Board Map Help (Standby vs Power-On, Local Photos & Pin Markers)",
        revisions_provider=get_ps5_board_revisions,
        bundled_photo_resolver=get_bundled_board_photo,
        default_pins_resolver=get_default_board_pins,
        dmm_template_builder=revision_rails_to_dmm_template,
        side_labels: tuple[str, str] = ("Front (APU)", "Back (Clamp/SB)"),
        third_filter_label: str = "Fuses",
        third_stage_heading: str = "3. KEY FUSES (Unpowered 0Ω)",
        table_heading: str = "2. Standby / Power-On Voltage Rails & Fuses",
        bundled_credit_text: str = "Wikimedia Commons CC0 / Public Domain",
        footer_links: list[tuple[str, str]] | None = None,
    ) -> None:
        self.parent = parent
        self.root = root
        self._make_help_button = make_help_button
        self._on_send_to_dmm = on_send_to_dmm
        self._store_path = store_path

        self._platform_name = platform_name
        self._help_section = help_section
        self._help_tooltip = help_tooltip
        self._bundled_photo_resolver = bundled_photo_resolver
        self._default_pins_resolver = default_pins_resolver
        self._dmm_template_builder = dmm_template_builder
        self._side_labels = side_labels
        self._third_filter_label = third_filter_label
        self._third_stage_heading = third_stage_heading
        self._table_heading = table_heading
        self._bundled_credit_text = bundled_credit_text
        self._footer_links = (
            footer_links
            if footer_links is not None
            else [
                ("Wikimedia (EDM-010 CC0)", WIKIMEDIA_EDM010_URL),
                ("RetroSix", RETROSIX_PS5_URL),
                ("Repair.wiki (Slim)", REPAIR_WIKI_SLIM_URL),
                ("Repair.wiki (PS5)", REPAIR_WIKI_PS5_URL),
            ]
        )

        self.revisions: list = list(revisions_provider())
        self.rev_by_title: dict[str, object] = {r.title: r for r in self.revisions}
        self.current_rev = self.revisions[0]

        self.board_maps: dict[str, BoardPhotoMapData] = load_all_board_maps(self._store_path)

        self.rev_var = tk.StringVar(value=self.revisions[0].title)
        self.side_var = tk.StringVar(value="front")       # "front" or "back"
        self.filter_var = tk.StringVar(value="all")       # "all", "standby", "power_on", "fuse"
        self.place_mode_var = tk.BooleanVar(value=False)
        self.pin_size_var = tk.IntVar(value=6)            # Pin radius in px (2..14)
        self.show_labels_var = tk.BooleanVar(value=True)
        self.zoom_var = tk.StringVar(value="100%")
        self.photo_status_var = tk.StringVar(value="No local board photo attached (showing built-in power sequence map)")
        self.selected_detail_var = tk.StringVar(value="Select any rail or fuse to inspect expected voltage & fault checks.")

        self.displayed_points: list[BoardRailSpec] = []
        self.selected_point_id: str = ""

        # Image / Zoom / Pan canvas state
        self._pil_img = None
        self._tk_img = None
        self._loaded_img_path: str = ""
        self._zoom: float = 1.0
        self._pan_x: float = 0.0
        self._pan_y: float = 0.0
        self._img_box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # x0, y0, dw, dh
        self._pin_hit_rects: dict[str, tuple[float, float, float, float]] = {}

        # Smooth drag-pan tracking (supports Left-drag when not placing, plus Right/Middle/Shift+Left drag always)
        self._drag_last: tuple[int, int] | None = None
        self._left_press_pos: tuple[int, int] | None = None
        self._left_dragged: bool = False
        self._popout_win: tk.Toplevel | None = None
        self._popout_redraw_cb = None

        self._build_ui()
        self._on_revision_or_side_changed()

    def _build_ui(self) -> None:
        # Top Revision & Action Bar
        top = ttk.Frame(self.parent, padding=(10, 8, 10, 4))
        top.pack(fill="x")

        ttk.Label(top, text="Board Revision:", font=("Segoe UI", 9, "bold")).pack(side="left")
        rev_cb = ttk.Combobox(
            top,
            textvariable=self.rev_var,
            state="readonly",
            values=list(self.rev_by_title.keys()),
            width=36,
        )
        rev_cb.pack(side="left", padx=(6, 12))
        rev_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_revision_or_side_changed())

        ttk.Label(top, text="Side:").pack(side="left")
        ttk.Radiobutton(
            top, text=self._side_labels[0], value="front", variable=self.side_var, command=self._on_revision_or_side_changed
        ).pack(side="left", padx=4)
        ttk.Radiobutton(
            top, text=self._side_labels[1], value="back", variable=self.side_var, command=self._on_revision_or_side_changed
        ).pack(side="left", padx=(2, 10))

        self._make_help_button(
            top,
            self._help_section,
            self._help_tooltip,
        ).pack(side="right", padx=(6, 0))

        tk.Button(
            top,
            text="Send to DMM Tab ->",
            font=("Segoe UI", 9, "bold"),
            bg="#0f766e",
            fg="white",
            command=self._send_to_dmm,
        ).pack(side="right", padx=(6, 0))

        tk.Button(
            top,
            text="Pop Out Map",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            command=self.open_popout_map,
        ).pack(side="right")

        # Main Split Pane: Left = Interactive Board Photo / Sequence Canvas, Right = Rail Checklist & DCPS Hints
        paned = ttk.PanedWindow(self.parent, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10, pady=(2, 8))

        # --- LEFT PANE: Board Photo & Pin Annotator ---
        left = ttk.LabelFrame(
            paned,
            text="1. Interactive Board Map (Drag to Pan, Scroll to Zoom up to 1000%, Place Pin Markers)",
            padding=6,
        )
        paned.add(left, weight=3)

        # Toolbar Row 1: Photo attach + Pin placement controls
        pbar = ttk.Frame(left)
        pbar.pack(fill="x", pady=(0, 4))
        ttk.Button(pbar, text="Attach Board Photo...", command=self._attach_board_photo).pack(side="left", padx=(0, 4))
        self.btn_remove_photo = ttk.Button(pbar, text="Remove", command=self._remove_board_photo)
        self.btn_remove_photo.pack(side="left", padx=(0, 10))

        self.chk_place = ttk.Checkbutton(
            pbar,
            text="Place Selected Pin on Click",
            variable=self.place_mode_var,
            command=self._update_canvas_cursor,
        )
        self.chk_place.pack(side="left", padx=(0, 6))
        ttk.Button(pbar, text="Clear Pin", command=self._clear_selected_pin).pack(side="left", padx=(0, 4))
        ttk.Button(pbar, text="Reset Defaults", command=self._reset_default_pins).pack(side="left", padx=(0, 8))

        # Zoom controls on right
        ttk.Button(pbar, text="Fit", width=4, command=self._reset_zoom_pan).pack(side="right")
        ttk.Button(pbar, text="+", width=3, command=lambda: self._adjust_zoom(1.3)).pack(side="right", padx=2)
        ttk.Label(pbar, textvariable=self.zoom_var, font=("Consolas", 8, "bold"), width=5, anchor="center").pack(side="right")
        ttk.Button(pbar, text="-", width=3, command=lambda: self._adjust_zoom(1.0 / 1.3)).pack(side="right", padx=2)

        # Toolbar Row 2: Adjustable Pin Size + Label Toggle + Pan Tip
        pbar2 = ttk.Frame(left)
        pbar2.pack(fill="x", pady=(0, 5))
        ttk.Label(pbar2, text="Pin Size (px):").pack(side="left")
        pin_spin = ttk.Spinbox(
            pbar2,
            from_=2,
            to=14,
            width=4,
            textvariable=self.pin_size_var,
            command=self._on_pin_style_changed,
        )
        pin_spin.pack(side="left", padx=(4, 10))
        self.pin_size_var.trace_add("write", lambda *_: self._on_pin_style_changed())

        ttk.Checkbutton(
            pbar2,
            text="Show Pin Labels",
            variable=self.show_labels_var,
            command=self._on_pin_style_changed,
        ).pack(side="left", padx=(0, 10))

        ttk.Label(
            pbar2,
            text="Tip: Left-drag (or Right-drag anytime) to pan  |  Scroll wheel zooms to cursor",
            font=("Segoe UI", 8),
            foreground="#475569",
        ).pack(side="right")

        self.canvas = tk.Canvas(
            left,
            bg="#0f172a",
            highlightthickness=1,
            highlightbackground="#475569",
            cursor="fleur",
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._redraw_canvas())
        self.canvas.bind("<ButtonPress-1>", self._on_left_press)
        self.canvas.bind("<B1-Motion>", self._on_left_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_left_release)
        self.canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self.canvas.bind("<ButtonPress-3>", self._on_pan_start)
        self.canvas.bind("<B3-Motion>", self._on_pan_move)
        self.canvas.bind("<ButtonRelease-3>", self._on_pan_end)
        self.canvas.bind("<ButtonPress-2>", self._on_pan_start)
        self.canvas.bind("<B2-Motion>", self._on_pan_move)
        self.canvas.bind("<ButtonRelease-2>", self._on_pan_end)

        foot = ttk.Frame(left)
        foot.pack(fill="x", pady=(4, 0))
        ttk.Label(foot, textvariable=self.photo_status_var, font=("Consolas", 8), foreground="#475569").pack(side="left")
        for idx, (lbl, url) in enumerate(self._footer_links):
            ttk.Button(foot, text=lbl, command=lambda u=url: webbrowser.open(u)).pack(
                side="right", padx=(4, 0) if idx < len(self._footer_links) - 1 else (0, 0)
            )

        # --- RIGHT PANE: Filterable Voltage & Fuse Table + DCPS Current Reference ---
        right = ttk.Frame(paned)
        paned.add(right, weight=2)

        tbl_frame = ttk.LabelFrame(right, text=self._table_heading, padding=6)
        tbl_frame.pack(fill="both", expand=True, pady=(0, 6))

        frow = ttk.Frame(tbl_frame)
        frow.pack(fill="x", pady=(0, 5))
        for lbl, val in [("All", "all"), ("Standby", "standby"), ("Power-On", "power_on"), (self._third_filter_label, "fuse")]:
            ttk.Radiobutton(
                frow, text=lbl, value=val, variable=self.filter_var, command=self._refresh_rail_table
            ).pack(side="left", padx=4)

        tw = ttk.Frame(tbl_frame)
        tw.pack(fill="both", expand=True)
        cols = ("point", "state", "expected", "pin", "loc")
        self.tree = ttk.Treeview(tw, columns=cols, show="headings", selectmode="browse")
        for col, title, width, anchor in [
            ("point", "Point", 92, "center"),
            ("state", "State", 78, "center"),
            ("expected", "Expected", 140, "center"),
            ("pin", "Map", 44, "center"),
            ("loc", "Location / Notes", 210, "w"),
        ]:
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, minwidth=36, anchor=anchor, stretch=(col == "loc"))

        self.tree.tag_configure("standby", background="#dbeafe")
        self.tree.tag_configure("power_on", background="#fee2e2")
        self.tree.tag_configure("fuse", background="#fef3c7")

        vsb = ttk.Scrollbar(tw, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        ttk.Label(
            tbl_frame,
            textvariable=self.selected_detail_var,
            font=("Consolas", 8),
            foreground="#0f172a",
            wraplength=460,
            justify="left",
            padding=(2, 5, 2, 0),
        ).pack(fill="x")

        dcps_frame = ttk.LabelFrame(right, text="3. Board Notes & 12V DCPS Bench Current Signatures", padding=6)
        dcps_frame.pack(fill="x")
        self.dcps_box = scrolledtext.ScrolledText(
            dcps_frame, height=7, font=("Consolas", 8), wrap="word", state="disabled", bg="#f8f9fa"
        )
        self.dcps_box.pack(fill="both", expand=True)

    # =========================================================================
    # REVISION / SIDE LOADING & TABLE SYNC
    # =========================================================================
    def _get_pin_radius(self) -> int:
        try:
            r = int(self.pin_size_var.get())
            return max(2, min(14, r))
        except Exception:
            return 6

    def _update_canvas_cursor(self) -> None:
        self.canvas.config(cursor="crosshair" if self.place_mode_var.get() else "fleur")

    def _on_pin_style_changed(self) -> None:
        self._redraw_canvas()
        if self._popout_redraw_cb is not None:
            try:
                self._popout_redraw_cb()
            except Exception:
                pass

    def _current_map_data(self) -> BoardPhotoMapData:
        return get_board_map_entry(self.board_maps, self.current_rev.rev_id, self.side_var.get())

    def _on_revision_or_side_changed(self) -> None:
        rev = self.rev_by_title.get(self.rev_var.get())
        if rev is not None:
            self.current_rev = rev

        lines = [
            f"Revision : {self.current_rev.rev_id}  ({self.current_rev.models})",
            f"Overview : {self.current_rev.board_notes}",
            "",
            "12V DCPS Current-Draw Quick Reference:",
        ]
        lines.extend(f"  • {h}" for h in self.current_rev.dcps_hints)
        self.dcps_box.config(state="normal")
        self.dcps_box.delete("1.0", tk.END)
        self.dcps_box.insert("1.0", "\n".join(lines))
        self.dcps_box.config(state="disabled")

        self._load_photo_for_current()
        self._refresh_rail_table()
        self._redraw_canvas()

    def _load_photo_for_current(self) -> None:
        mdata = self._current_map_data()
        img_str = mdata.image_path.strip()
        self._pil_img = None
        self._tk_img = None
        self._loaded_img_path = ""
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self.zoom_var.set("100%")

        using_bundled = False
        resolved_path: Path | None = None
        if img_str and Path(img_str).is_file():
            resolved_path = Path(img_str)
        else:
            bundled = self._bundled_photo_resolver(self.current_rev.rev_id, self.side_var.get())
            if bundled is not None:
                resolved_path = bundled
                using_bundled = True
                # Seed starter verified pins if user hasn't customized pins yet for this bundled board
                if not mdata.pins:
                    defaults = self._default_pins_resolver(self.current_rev.rev_id, self.side_var.get())
                    if defaults:
                        mdata.pins.update(defaults)

        if resolved_path is not None:
            try:
                pil_im, tk_im = _load_pil_or_tk_image(resolved_path)
                self._pil_img = pil_im
                self._tk_img = tk_im
                self._loaded_img_path = str(resolved_path)
                if using_bundled:
                    self.photo_status_var.set(
                        f"Built-in CC0/PD Photo: {resolved_path.name} ({self._bundled_credit_text})"
                    )
                    self.btn_remove_photo.config(state="disabled")
                else:
                    self.photo_status_var.set(f"Custom Photo: {resolved_path.name}")
                    self.btn_remove_photo.config(state="normal")
                return
            except Exception as exc:
                self.photo_status_var.set(f"Could not load photo ({exc}) — showing built-in diagram")
        else:
            self.photo_status_var.set(
                f"No photo attached for {self.current_rev.rev_id} ({self.side_var.get().upper()})"
            )
        self.btn_remove_photo.config(state="disabled")

    @staticmethod
    def _state_label(pt: BoardRailSpec) -> str:
        if pt.state == "fuse" and pt.mode == "DIOD":
            return "SHORT/DIOD"
        return STATE_LABELS.get(pt.state, pt.state)

    def _refresh_rail_table(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        flt = self.filter_var.get()
        mdata = self._current_map_data()

        shown: list[BoardRailSpec] = []
        for p in self.current_rev.points:
            if flt != "all" and p.state != flt:
                continue
            shown.append(p)
        self.displayed_points = shown

        sel_iid = "0"
        for idx, p in enumerate(shown):
            iid = str(idx)
            placed = "PIN" if p.point_id in mdata.pins else "-"
            self.tree.insert(
                "",
                "end",
                iid=iid,
                values=(p.point_id, self._state_label(p), p.expected_label, placed, p.location_hint),
                tags=(p.state,),
            )
            if p.point_id == self.selected_point_id:
                sel_iid = iid

        if shown:
            self.tree.selection_set(sel_iid)
            self._select_point(shown[int(sel_iid)])
        else:
            self.selected_point_id = ""

    def _select_point(self, pt: BoardRailSpec) -> None:
        self.selected_point_id = pt.point_id
        self.selected_detail_var.set(
            f"[{self._state_label(pt)}] {pt.point_id} — {pt.signal} ({pt.expected_label})\n"
            f"Location: {pt.location_hint}\n"
            f"Fault Check: {pt.fault_hint}"
        )
        self._redraw_canvas()
        if self._popout_redraw_cb is not None:
            try:
                self._popout_redraw_cb()
            except Exception:
                pass

    def _on_tree_select(self, _e=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.displayed_points):
            self._select_point(self.displayed_points[idx])

    # =========================================================================
    # LOCAL PHOTO ATTACHMENT & PIN PLACEMENT (SAVED TO %LOCALAPPDATA%)
    # =========================================================================
    def _attach_board_photo(self) -> None:
        ftypes = (
            [("Board Images", "*.png *.jpg *.jpeg *.bmp *.webp *.gif"), ("All Files", "*.*")]
            if PIL_AVAILABLE
            else [("PNG / GIF Images", "*.png *.gif"), ("All Files", "*.*")]
        )
        chosen = filedialog.askopenfilename(
            title=f"Attach Local Board Photo for {self._platform_name} {self.current_rev.rev_id} ({self.side_var.get().upper()})",
            filetypes=ftypes,
        )
        if not chosen:
            return
        mdata = self._current_map_data()
        mdata.image_path = chosen
        save_all_board_maps(self.board_maps, self._store_path)
        self._load_photo_for_current()
        self._redraw_canvas()

    def _remove_board_photo(self) -> None:
        mdata = self._current_map_data()
        if not mdata.image_path:
            return
        if not messagebox.askyesno(
            "Remove Board Photo",
            f"Unlink the attached photo for {self.current_rev.rev_id} ({self.side_var.get().upper()})?\n"
            "(Your original image file on disk will NOT be deleted.)",
        ):
            return
        mdata.image_path = ""
        save_all_board_maps(self.board_maps, self._store_path)
        self._load_photo_for_current()
        self._redraw_canvas()

    def place_pin_normalized(self, point_id: str, norm_x: float, norm_y: float) -> None:
        """Persist a normalized (0..1, 0..1) marker coordinate for point_id on the current revision/side."""
        mdata = self._current_map_data()
        mdata.pins[point_id] = (max(0.0, min(1.0, norm_x)), max(0.0, min(1.0, norm_y)))
        save_all_board_maps(self.board_maps, self._store_path)
        self._refresh_rail_table()
        self._redraw_canvas()
        if self._popout_redraw_cb is not None:
            try:
                self._popout_redraw_cb()
            except Exception:
                pass

    def _clear_selected_pin(self) -> None:
        if not self.selected_point_id:
            return
        mdata = self._current_map_data()
        if self.selected_point_id in mdata.pins:
            mdata.pins.pop(self.selected_point_id, None)
            save_all_board_maps(self.board_maps, self._store_path)
            self._refresh_rail_table()
            self._redraw_canvas()

    def _reset_default_pins(self) -> None:
        defaults = self._default_pins_resolver(self.current_rev.rev_id, self.side_var.get())
        mdata = self._current_map_data()
        mdata.pins = dict(defaults)
        save_all_board_maps(self.board_maps, self._store_path)
        self._refresh_rail_table()
        self._redraw_canvas()
        if self._popout_redraw_cb is not None:
            try:
                self._popout_redraw_cb()
            except Exception:
                pass

    # =========================================================================
    # VIEWPORT ZOOM, CURSOR-ANCHORED SCROLL ZOOM & LEFT/RIGHT-DRAG PANNING
    # =========================================================================
    def _reset_zoom_pan(self) -> None:
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self.zoom_var.set("100%")
        self._redraw_canvas()

    def _adjust_zoom(self, factor: float, anchor_x: float | None = None, anchor_y: float | None = None) -> None:
        old_zoom = self._zoom
        new_zoom = max(MIN_ZOOM, min(MAX_ZOOM, old_zoom * factor))
        if abs(new_zoom - old_zoom) < 1e-6:
            return
        if anchor_x is not None and anchor_y is not None:
            cw = max(360, self.canvas.winfo_width())
            ch = max(280, self.canvas.winfo_height())
            cx, cy = cw / 2.0, ch / 2.0
            ratio = new_zoom / old_zoom
            # Keep the exact point under (anchor_x, anchor_y) stationary as we zoom!
            self._pan_x = (anchor_x - cx) - ((anchor_x - cx) - self._pan_x) * ratio
            self._pan_y = (anchor_y - cy) - ((anchor_y - cy) - self._pan_y) * ratio
        else:
            ratio = new_zoom / old_zoom
            self._pan_x *= ratio
            self._pan_y *= ratio

        self._zoom = new_zoom
        self.zoom_var.set(f"{int(round(self._zoom * 100))}%")
        self._redraw_canvas()

    def _on_mouse_wheel(self, event) -> None:
        if self._pil_img is None:
            return
        factor = 1.2 if event.delta > 0 else (1.0 / 1.2)
        self._adjust_zoom(factor, anchor_x=float(event.x), anchor_y=float(event.y))

    def _has_photo(self) -> bool:
        return self._pil_img is not None or self._tk_img is not None

    def _on_pan_start(self, event) -> None:
        self._drag_last = (event.x, event.y)

    def _on_pan_move(self, event) -> None:
        if self._drag_last is None or not self._has_photo():
            return
        dx = event.x - self._drag_last[0]
        dy = event.y - self._drag_last[1]
        self._drag_last = (event.x, event.y)
        self._pan_x += dx
        self._pan_y += dy
        self._redraw_canvas()

    def _on_pan_end(self, _event) -> None:
        self._drag_last = None

    def _on_left_press(self, event) -> None:
        self._left_press_pos = (event.x, event.y)
        self._left_dragged = False
        # Allow Shift+Left-Drag to pan even in Place Mode; normal Left-Drag pans whenever Place Mode is OFF
        shift_held = bool(event.state & 0x0001)
        if (not self.place_mode_var.get() or shift_held) and self._has_photo():
            self._drag_last = (event.x, event.y)
        else:
            self._drag_last = None

    def _on_left_drag(self, event) -> None:
        if self._left_press_pos is None or self._drag_last is None or not self._has_photo():
            return
        total_dx = abs(event.x - self._left_press_pos[0])
        total_dy = abs(event.y - self._left_press_pos[1])
        if total_dx > 3 or total_dy > 3:
            self._left_dragged = True
        dx = event.x - self._drag_last[0]
        dy = event.y - self._drag_last[1]
        self._drag_last = (event.x, event.y)
        self._pan_x += dx
        self._pan_y += dy
        self._redraw_canvas()

    def _on_left_release(self, event) -> None:
        was_drag = self._left_dragged
        self._drag_last = None
        self._left_press_pos = None
        self._left_dragged = False
        if was_drag:
            return
        self._handle_canvas_click(event.x, event.y)

    def _handle_canvas_click(self, ex: int, ey: int) -> None:
        x0, y0, dw, dh = self._img_box
        if self.place_mode_var.get() and dw > 0 and dh > 0 and self.selected_point_id:
            if x0 <= ex <= x0 + dw and y0 <= ey <= y0 + dh:
                nx = (ex - x0) / dw
                ny = (ey - y0) / dh
                self.place_pin_normalized(self.selected_point_id, nx, ny)
                return

        for pid, (rx0, ry0, rx1, ry1) in self._pin_hit_rects.items():
            if rx0 <= ex <= rx1 and ry0 <= ey <= ry1:
                for idx, p in enumerate(self.displayed_points):
                    if p.point_id == pid and self.tree.exists(str(idx)):
                        self.tree.selection_set(str(idx))
                        self.tree.see(str(idx))
                        self._select_point(p)
                        return
                for p in self.current_rev.points:
                    if p.point_id == pid:
                        self._select_point(p)
                        return

    def _redraw_canvas(self) -> None:
        c = self.canvas
        c.delete("all")
        self._pin_hit_rects.clear()
        cw = max(360, c.winfo_width())
        ch = max(280, c.winfo_height())

        if self._pil_img is not None and PIL_AVAILABLE and ImageTk is not None:
            tk_photo, draw_x, draw_y, full_box = render_pil_viewport(
                self._pil_img, cw, ch, self._zoom, self._pan_x, self._pan_y
            )
            self._img_box = full_box
            if tk_photo is not None:
                self._tk_img = tk_photo
                c.create_image(draw_x, draw_y, anchor="nw", image=self._tk_img)
            self._draw_placed_pins(c, *full_box, record_hits=True)
            return

        if self._tk_img is not None:
            dw = float(self._tk_img.width())
            dh = float(self._tk_img.height())
            x0 = (cw - dw) / 2.0 + self._pan_x
            y0 = (ch - dh) / 2.0 + self._pan_y
            c.create_image(x0, y0, anchor="nw", image=self._tk_img)
            self._img_box = (x0, y0, dw, dh)
            self._draw_placed_pins(c, x0, y0, dw, dh, record_hits=True)
            return

        self._img_box = (0.0, 0.0, 0.0, 0.0)
        self._draw_builtin_sequence_diagram(c, cw, ch)

    def _draw_placed_pins(
        self,
        c: tk.Canvas,
        x0: float,
        y0: float,
        dw: float,
        dh: float,
        record_hits: bool = False,
    ) -> None:
        mdata = self._current_map_data()
        pt_map = {p.point_id: p for p in self.current_rev.points}
        base_r = self._get_pin_radius()
        show_lbl = bool(self.show_labels_var.get())
        font_sz = max(7, min(11, base_r + 2))

        for pid, (nx, ny) in mdata.pins.items():
            pt = pt_map.get(pid)
            state = pt.state if pt else "standby"
            bg, _fg = STATE_COLORS.get(state, ("#2563eb", "#ffffff"))
            px = x0 + nx * dw
            py = y0 + ny * dh
            is_sel = (pid == self.selected_point_id)
            r = (base_r + 2) if is_sel else base_r
            outline = "#facc15" if is_sel else "#ffffff"
            c.create_oval(px - r, py - r, px + r, py + r, fill=bg, outline=outline, width=3 if is_sel else 1.5)

            hit_r_x = px + r + 4
            if show_lbl or is_sel:
                tw = len(pid) * (font_sz * 0.72) + 8
                th = font_sz + 6
                lx0 = px + r + 3
                c.create_rectangle(lx0, py - th / 2, lx0 + tw, py + th / 2, fill="#0f172a", outline=bg, width=1)
                c.create_text(lx0 + tw / 2, py, text=pid, font=("Consolas", font_sz, "bold"), fill="#f8fafc")
                hit_r_x = lx0 + tw + 4

            if record_hits:
                self._pin_hit_rects[pid] = (px - r - 4, py - r - 4, hit_r_x, py + r + 4)

    def _draw_builtin_sequence_diagram(self, c: tk.Canvas, cw: int, ch: int) -> None:
        c.create_text(
            cw / 2,
            24,
            text=f"{self._platform_name} {self.current_rev.rev_id} ({self.side_var.get().upper()}) — Standby & Power-On Rail Sequence",
            font=("Segoe UI", 11, "bold"),
            fill="#f8fafc",
        )
        c.create_text(
            cw / 2,
            44,
            text="Attach your own overhead board photo above to zoom, pan & place clickable pin markers.",
            font=("Segoe UI", 8),
            fill="#94a3b8",
        )

        pad_x = 18
        gap = 14
        col_w = max(110, (cw - 2 * pad_x - 2 * gap) / 3.0)
        stages = [
            ("1. STANDBY (12V / AC Plugged In)", "standby", "#1d4ed8", "#1e3a8a"),
            ("2. POWER-ON (Press Power)", "power_on", "#b91c1c", "#7f1d1d"),
            (self._third_stage_heading, "fuse", "#b45309", "#78350f"),
        ]
        for idx, (heading, st_key, border, hdr_bg) in enumerate(stages):
            bx0 = pad_x + idx * (col_w + gap)
            bx1 = bx0 + col_w
            by0 = 64
            by1 = max(250, ch - 20)
            c.create_rectangle(bx0, by0, bx1, by1, fill="#1e293b", outline=border, width=2)
            c.create_rectangle(bx0, by0, bx1, by0 + 26, fill=hdr_bg, outline=border, width=1)
            c.create_text((bx0 + bx1) / 2, by0 + 13, text=heading, font=("Segoe UI", 8, "bold"), fill="#ffffff")

            items = [p for p in self.current_rev.points if p.state == st_key]
            y_cur = by0 + 40
            for p in items:
                if y_cur + 24 > by1:
                    break
                is_sel = (p.point_id == self.selected_point_id)
                fill = border if is_sel else "#334155"
                out_c = "#facc15" if is_sel else "#475569"
                c.create_rectangle(bx0 + 8, y_cur - 11, bx1 - 8, y_cur + 13, fill=fill, outline=out_c, width=2 if is_sel else 1)
                short_exp = p.expected_label.replace(" (STBY)", "").replace(" (ON)", "")
                c.create_text(
                    bx0 + 14,
                    y_cur + 1,
                    anchor="w",
                    text=f"{p.point_id:<11} {short_exp}"[:32],
                    font=("Consolas", 8, "bold"),
                    fill="#f8fafc",
                )
                self._pin_hit_rects[p.point_id] = (bx0 + 8, y_cur - 11, bx1 - 8, y_cur + 13)
                y_cur += 29

    # =========================================================================
    # DMM HANDOFF & INTERACTIVE POP-OUT BOARD MAP WINDOW (WITH PAN & ZOOM)
    # =========================================================================
    def _send_to_dmm(self) -> None:
        if self._on_send_to_dmm is None:
            return
        mdata = self._current_map_data()
        tpl = self._dmm_template_builder(
            self.current_rev,
            filter_state=self.filter_var.get(),
            board_image_path=self._loaded_img_path,
            board_pins=dict(mdata.pins),
        )
        self._on_send_to_dmm(tpl)

    def open_popout_map(self) -> tk.Toplevel:
        if self._popout_win is not None:
            try:
                if self._popout_win.winfo_exists():
                    self._popout_win.lift()
                    self._popout_win.focus_force()
                    return self._popout_win
            except tk.TclError:
                pass

        win = tk.Toplevel(self.root)
        win.title(f"{self._platform_name} Board Voltage Map — {self.current_rev.rev_id} ({self.side_var.get().upper()})")
        win.geometry("960x680")
        topmost_var = tk.BooleanVar(value=True)
        win.attributes("-topmost", True)

        state = {"tk_img": None, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "drag": None}
        p_zoom_var = tk.StringVar(value="100%")

        hdr = ttk.Frame(win, padding=(10, 6))
        hdr.pack(fill="x")
        ttk.Label(
            hdr,
            text=f"{self._platform_name} {self.current_rev.rev_id} ({self.side_var.get().upper()}) — Drag to Pan, Scroll to Zoom",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

        ttk.Checkbutton(
            hdr,
            text="Always on Top",
            variable=topmost_var,
            command=lambda: win.attributes("-topmost", bool(topmost_var.get())),
        ).pack(side="right", padx=(10, 0))

        pcanvas = tk.Canvas(win, bg="#0f172a", highlightthickness=0, cursor="fleur")
        pcanvas.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        def _render(_e=None):
            if not pcanvas.winfo_exists():
                return
            pcanvas.delete("all")
            cw = max(400, pcanvas.winfo_width())
            ch = max(300, pcanvas.winfo_height())
            if self._pil_img is not None and PIL_AVAILABLE and ImageTk is not None:
                tk_photo, dx, dy, full_box = render_pil_viewport(
                    self._pil_img, cw, ch, state["zoom"], state["pan_x"], state["pan_y"]
                )
                if tk_photo is not None:
                    state["tk_img"] = tk_photo
                    pcanvas.create_image(dx, dy, anchor="nw", image=state["tk_img"])
                self._draw_placed_pins(pcanvas, *full_box, record_hits=False)
            else:
                self._draw_builtin_sequence_diagram(pcanvas, cw, ch)

        def _p_zoom(factor: float, ax: float | None = None, ay: float | None = None):
            old_z = state["zoom"]
            new_z = max(MIN_ZOOM, min(MAX_ZOOM, old_z * factor))
            if abs(new_z - old_z) < 1e-6:
                return
            ratio = new_z / old_z
            if ax is not None and ay is not None:
                cx, cy = max(400, pcanvas.winfo_width()) / 2.0, max(300, pcanvas.winfo_height()) / 2.0
                state["pan_x"] = (ax - cx) - ((ax - cx) - state["pan_x"]) * ratio
                state["pan_y"] = (ay - cy) - ((ay - cy) - state["pan_y"]) * ratio
            else:
                state["pan_x"] *= ratio
                state["pan_y"] *= ratio
            state["zoom"] = new_z
            p_zoom_var.set(f"{int(round(new_z * 100))}%")
            _render()

        def _p_fit():
            state["zoom"], state["pan_x"], state["pan_y"] = 1.0, 0.0, 0.0
            p_zoom_var.set("100%")
            _render()

        ttk.Button(hdr, text="Fit", width=4, command=_p_fit).pack(side="right")
        ttk.Button(hdr, text="+", width=3, command=lambda: _p_zoom(1.3)).pack(side="right", padx=2)
        ttk.Label(hdr, textvariable=p_zoom_var, font=("Consolas", 8, "bold"), width=5, anchor="center").pack(side="right")
        ttk.Button(hdr, text="-", width=3, command=lambda: _p_zoom(1.0 / 1.3)).pack(side="right", padx=2)

        def _p_start(e):
            state["drag"] = (e.x, e.y)

        def _p_move(e):
            if state["drag"] is None or self._pil_img is None:
                return
            state["pan_x"] += e.x - state["drag"][0]
            state["pan_y"] += e.y - state["drag"][1]
            state["drag"] = (e.x, e.y)
            _render()

        def _p_end(_e):
            state["drag"] = None

        pcanvas.bind("<Configure>", _render)
        pcanvas.bind("<MouseWheel>", lambda e: _p_zoom(1.2 if e.delta > 0 else 1.0 / 1.2, float(e.x), float(e.y)))
        for btn in ("1", "2", "3"):
            pcanvas.bind(f"<ButtonPress-{btn}>", _p_start)
            pcanvas.bind(f"<B{btn}-Motion>", _p_move)
            pcanvas.bind(f"<ButtonRelease-{btn}>", _p_end)

        def _on_close():
            self._popout_redraw_cb = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", _on_close)
        win.bind("<Escape>", lambda _e: _on_close())
        win.after(40, _render)
        self._popout_win = win
        self._popout_redraw_cb = _render
        return win
