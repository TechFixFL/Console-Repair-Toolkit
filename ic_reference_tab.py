"""Main Tab 4: IC / Datasheet Reference Library with Visual Pinouts, Pop-Out Floating Windows & DMM Handoff."""

from __future__ import annotations

import os
import re
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from ic_reference_db import (
    IcPinEntry,
    IcReferenceEntry,
    get_builtin_ics,
    ic_to_dmm_template,
    load_custom_ics,
    load_ic_attachments,
    save_custom_ic,
    save_ic_attachment,
)

PIN_TYPE_COLORS = {
    "power": ("#ef4444", "#ffffff"),  # Red
    "gnd": ("#1e293b", "#ffffff"),    # Dark slate
    "data": ("#2563eb", "#ffffff"),   # Blue
    "ctrl": ("#7c3aed", "#ffffff"),   # Purple
    "nc": ("#cbd5e1", "#0f172a"),     # Gray
}

PLATFORM_FILTERS = ["All", "PS5", "Xbox", "Switch", "Shared"]


# =============================================================================
# SHARED VISUAL IC PACKAGE RENDERER (USED IN MAIN TAB & POP-OUT WINDOWS)
# =============================================================================
def draw_ic_package_diagram(
    canvas: tk.Canvas,
    entry: IcReferenceEntry,
    selected_pin: str = "",
) -> dict[str, tuple[int, int, int, int]]:
    """Render an interactive top-view IC package or power-block diagram and return clickable pin rects."""
    canvas.delete("all")
    hit_rects: dict[str, tuple[int, int, int, int]] = {}
    w = max(460, canvas.winfo_width())
    h = max(210, canvas.winfo_height())

    # Legend in top-right
    lx = w - 12
    for lbl, ptype in reversed([("Power", "power"), ("GND", "gnd"), ("Data", "data"), ("Ctrl/I2C", "ctrl")]):
        bg, fg = PIN_TYPE_COLORS[ptype]
        canvas.create_rectangle(lx - 54, 6, lx, 20, fill=bg, outline="#334155")
        canvas.create_text(lx - 27, 13, text=lbl, font=("Segoe UI", 7, "bold"), fill=fg)
        lx -= 58

    canvas.create_text(
        10,
        13,
        anchor="w",
        text=f"{entry.part_number} — {entry.package} (Top View)",
        font=("Segoe UI", 9, "bold"),
        fill="#0f172a",
    )

    pin_map = {p.pin: p for p in entry.pins}

    if entry.diagram_kind == "soic8":
        _draw_soic8(canvas, w, h, entry, pin_map, selected_pin, hit_rects)
    elif entry.diagram_kind in ("qfn40", "qfn38", "qfn80"):
        _draw_qfn(canvas, w, h, entry, pin_map, selected_pin, hit_rects)
    else:
        _draw_pmic_block(canvas, w, h, entry, selected_pin, hit_rects)

    return hit_rects


def _draw_soic8(
    c: tk.Canvas,
    w: int,
    h: int,
    entry: IcReferenceEntry,
    pin_map: dict[str, IcPinEntry],
    selected_pin: str,
    hit_rects: dict[str, tuple[int, int, int, int]],
) -> None:
    cx, cy = w // 2, h // 2 + 10
    bw, bh = 128, 136
    x0, y0, x1, y1 = cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2

    c.create_rectangle(x0, y0, x1, y1, fill="#1e293b", outline="#0f172a", width=2)
    c.create_arc(cx - 14, y0 - 12, cx + 14, y0 + 12, start=180, extent=180, fill="#f8fafc", outline="#94a3b8")
    c.create_oval(x0 + 12, y0 + 12, x0 + 22, y0 + 22, fill="#f8fafc", outline="")
    c.create_text(cx, cy - 8, text=entry.part_number, font=("Consolas", 10, "bold"), fill="#f8fafc")
    c.create_text(cx, cy + 10, text="SOIC-8", font=("Segoe UI", 8), fill="#cbd5e1")

    step = bh / 4.0
    # Left side: pins 1..4 top-to-bottom; Right side: pins 8..5 top-to-bottom
    for i in range(4):
        py = int(y0 + (i + 0.5) * step)
        for side, pnum in (("L", str(i + 1)), ("R", str(8 - i))):
            pinfo = pin_map.get(pnum)
            ptype = pinfo.pin_type if pinfo else "nc"
            bg, fg = PIN_TYPE_COLORS.get(ptype, ("#cbd5e1", "#0f172a"))
            is_sel = (pnum == selected_pin)
            out_col = "#facc15" if is_sel else "#334155"
            out_w = 3 if is_sel else 1

            if side == "L":
                rx0, ry0, rx1, ry1 = x0 - 30, py - 11, x0, py + 11
                c.create_rectangle(rx0, ry0, rx1, ry1, fill=bg, outline=out_col, width=out_w)
                c.create_text((rx0 + rx1) // 2, py, text=pnum, font=("Consolas", 9, "bold"), fill=fg)
                if pinfo:
                    c.create_text(rx0 - 6, py, anchor="e", text=pinfo.name, font=("Consolas", 8, "bold"), fill="#0f172a")
                hit_rects[pnum] = (rx0 - 110, ry0, rx1, ry1)
            else:
                rx0, ry0, rx1, ry1 = x1, py - 11, x1 + 30, py + 11
                c.create_rectangle(rx0, ry0, rx1, ry1, fill=bg, outline=out_col, width=out_w)
                c.create_text((rx0 + rx1) // 2, py, text=pnum, font=("Consolas", 9, "bold"), fill=fg)
                if pinfo:
                    c.create_text(rx1 + 6, py, anchor="w", text=pinfo.name, font=("Consolas", 8, "bold"), fill="#0f172a")
                hit_rects[pnum] = (rx0, ry0, rx1 + 110, ry1)


def _draw_qfn(
    c: tk.Canvas,
    w: int,
    h: int,
    entry: IcReferenceEntry,
    pin_map: dict[str, IcPinEntry],
    selected_pin: str,
    hit_rects: dict[str, tuple[int, int, int, int]],
) -> None:
    cx, cy = w // 2, h // 2 + 4
    side = min(152, h - 72)
    x0, y0, x1, y1 = cx - side // 2, cy - side // 2, cx + side // 2, cy + side // 2

    # Package body
    c.create_rectangle(x0, y0, x1, y1, fill="#1e293b", outline="#0f172a", width=2)
    # Pin 1 dot (top-left corner; pins run counter-clockwise: L -> B -> R -> T)
    c.create_oval(x0 + 7, y0 + 7, x0 + 15, y0 + 15, fill="#f8fafc", outline="")

    # Exposed center thermal GND pad
    ep_s = int(side * 0.44)
    ex0, ey0, ex1, ey1 = cx - ep_s // 2, cy - ep_s // 2, cx + ep_s // 2, cy + ep_s // 2
    ep_sel = (selected_pin == "E-Pad")
    c.create_rectangle(
        ex0, ey0, ex1, ey1,
        fill="#334155",
        outline="#facc15" if ep_sel else "#94a3b8",
        width=3 if ep_sel else 1,
    )
    c.create_text(cx, cy - 8, text=entry.part_number, font=("Consolas", 8, "bold"), fill="#f8fafc")
    c.create_text(cx, cy + 7, text="E-Pad (GND)", font=("Segoe UI", 7), fill="#cbd5e1")
    hit_rects["E-Pad"] = (ex0, ey0, ex1, ey1)

    if entry.diagram_kind == "qfn40":
        counts = (10, 10, 10, 10)  # Left, Bottom, Right, Top (CCW from Pin 1)
    elif entry.diagram_kind == "qfn38":
        counts = (10, 9, 10, 9)
    else:
        counts = (20, 20, 20, 20)

    numbered_mapped = sum(1 for k in pin_map if k.isdigit())
    dense_mode = numbered_mapped > 12

    pad_len = 10
    pin_num = 1

    def _draw_pad(px0: int, py0: int, px1: int, py1: int, pnum_str: str, side_id: str) -> None:
        pinfo = pin_map.get(pnum_str)
        is_sel = (pnum_str == selected_pin)
        if pinfo:
            bg, _fg = PIN_TYPE_COLORS.get(pinfo.pin_type, ("#cbd5e1", "#0f172a"))
        else:
            bg = "#94a3b8"
        out_c = "#facc15" if is_sel else "#0f172a"
        c.create_rectangle(px0, py0, px1, py1, fill=bg, outline=out_c, width=3 if is_sel else 1)
        if pinfo:
            hit_rects[pnum_str] = (px0 - 3, py0 - 3, px1 + 3, py1 + 3)
            # In dense 80-pin mode, only draw callout pointer for the actively selected pin (zero overlap!)
            if is_sel or not dense_mode:
                tag = f"P{pnum_str}: {pinfo.name.split(' ')[0]}"
                tcol = "#b91c1c" if is_sel else "#0f172a"
                if side_id == "L":
                    c.create_text(px0 - 6, (py0 + py1) // 2, anchor="e", text=tag, font=("Consolas", 8 if is_sel else 7, "bold"), fill=tcol)
                elif side_id == "R":
                    c.create_text(px1 + 6, (py0 + py1) // 2, anchor="w", text=tag, font=("Consolas", 8 if is_sel else 7, "bold"), fill=tcol)
                elif side_id == "T":
                    c.create_text((px0 + px1) // 2, py0 - 8, text=tag, font=("Consolas", 8 if is_sel else 7, "bold"), fill=tcol)
                else:
                    c.create_text((px0 + px1) // 2, py1 + 9, text=tag, font=("Consolas", 8 if is_sel else 7, "bold"), fill=tcol)

    margin = 8
    span = side - 2 * margin

    # Left side (top -> bottom)
    n = counts[0]
    step = span / n
    pw = max(3, int(step * 0.62))
    for i in range(n):
        py = int(y0 + margin + (i + 0.5) * step)
        _draw_pad(x0 - pad_len, py - pw // 2, x0, py + pw // 2, str(pin_num), "L")
        pin_num += 1

    # Bottom side (left -> right)
    n = counts[1]
    step = span / n
    pw = max(3, int(step * 0.62))
    for i in range(n):
        px = int(x0 + margin + (i + 0.5) * step)
        _draw_pad(px - pw // 2, y1, px + pw // 2, y1 + pad_len, str(pin_num), "B")
        pin_num += 1

    # Right side (bottom -> top)
    n = counts[2]
    step = span / n
    pw = max(3, int(step * 0.62))
    for i in range(n):
        py = int(y1 - margin - (i + 0.5) * step)
        _draw_pad(x1, py - pw // 2, x1 + pad_len, py + pw // 2, str(pin_num), "R")
        pin_num += 1

    # Top side (right -> left)
    n = counts[3]
    step = span / n
    pw = max(3, int(step * 0.62))
    for i in range(n):
        px = int(x1 - margin - (i + 0.5) * step)
        _draw_pad(px - pw // 2, y0 - pad_len, px + pw // 2, y0, str(pin_num), "T")
        pin_num += 1

    # Clean corner pin-number guide markers (1 / N1, N1+1 / N2, etc.)
    c1_end = counts[0]
    c2_end = c1_end + counts[1]
    c3_end = c2_end + counts[2]
    c4_end = c3_end + counts[3]
    c.create_text(x0 - 14, y0 - 6, anchor="e", text="1", font=("Consolas", 7, "bold"), fill="#1d4ed8")
    c.create_text(x0 - 14, y1 + 8, anchor="e", text=f"{c1_end}/{c1_end + 1}", font=("Consolas", 7, "bold"), fill="#475569")
    c.create_text(x1 + 14, y1 + 8, anchor="w", text=f"{c2_end}/{c2_end + 1}", font=("Consolas", 7, "bold"), fill="#475569")
    c.create_text(x1 + 14, y0 - 6, anchor="w", text=f"{c3_end}/{c4_end}", font=("Consolas", 7, "bold"), fill="#475569")

    # Live selected-pin detail banner at bottom of canvas
    sel_info = pin_map.get(selected_pin)
    if sel_info is not None:
        banner = f"Selected Pin {sel_info.pin}: {sel_info.name}  |  {sel_info.expected}  |  {sel_info.notes}"
        c.create_text(w // 2, h - 10, text=banner[:96], font=("Consolas", 8, "bold"), fill="#1d4ed8")


def _draw_pmic_block(
    c: tk.Canvas,
    w: int,
    h: int,
    entry: IcReferenceEntry,
    selected_pin: str,
    hit_rects: dict[str, tuple[int, int, int, int]],
) -> None:
    cx, cy = w // 2, h // 2 + 12
    bw, bh = 160, 124
    x0, y0, x1, y1 = cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2
    c.create_rectangle(x0, y0, x1, y1, fill="#1e293b", outline="#0f172a", width=2)
    c.create_text(cx, cy - 10, text=entry.part_number, font=("Consolas", 10, "bold"), fill="#f8fafc")
    c.create_text(cx, cy + 10, text=entry.package[:22], font=("Segoe UI", 7), fill="#cbd5e1")

    left_pins = [p for p in entry.pins if p.pin_type in ("ctrl", "gnd") or "VIN" in p.pin.upper()]
    right_pins = [p for p in entry.pins if p not in left_pins]
    if not left_pins and len(right_pins) > 1:
        mid = len(right_pins) // 2
        left_pins, right_pins = right_pins[:mid], right_pins[mid:]

    for side, group in (("L", left_pins), ("R", right_pins)):
        if not group:
            continue
        step = max(24, min(34, (h - 56) // max(1, len(group))))
        start_y = cy - ((len(group) - 1) * step) // 2
        for idx, p in enumerate(group):
            py = start_y + idx * step
            bg, fg = PIN_TYPE_COLORS.get(p.pin_type, ("#cbd5e1", "#0f172a"))
            is_sel = (p.pin == selected_pin)
            out_c = "#facc15" if is_sel else "#334155"
            out_w = 3 if is_sel else 1
            if side == "L":
                bx0, by0, bx1, by1 = max(10, x0 - 150), py - 11, x0 - 14, py + 11
                c.create_line(bx1, py, x0, py, fill="#475569", width=2)
            else:
                bx0, by0, bx1, by1 = x1 + 14, py - 11, min(w - 10, x1 + 150), py + 11
                c.create_line(x1, py, bx0, py, fill="#475569", width=2)
            c.create_rectangle(bx0, by0, bx1, by1, fill=bg, outline=out_c, width=out_w)
            c.create_text((bx0 + bx1) // 2, py, text=p.pin[:16], font=("Consolas", 8, "bold"), fill=fg)
            hit_rects[p.pin] = (bx0, by0, bx1, by1)


# =============================================================================
# POP-OUT FLOATING WINDOW (KEEP PINOUT ON TOP WHILE PROBING)
# =============================================================================
_POPOUT_WINDOWS: dict[str, tk.Toplevel] = {}


def open_ic_popout_window(
    root: tk.Misc,
    entry: IcReferenceEntry,
    attachment_path: str = "",
    on_send_to_dmm=None,
) -> tk.Toplevel:
    """Open (or raise) a floating, optionally always-on-top pinout window for an IC."""
    existing = _POPOUT_WINDOWS.get(entry.ic_id)
    if existing is not None:
        try:
            if existing.winfo_exists():
                existing.lift()
                existing.focus_force()
                return existing
        except tk.TclError:
            pass

    win = tk.Toplevel(root)
    win.title(f"IC Pinout — {entry.part_number} ({entry.platform})")
    win.geometry("760x580")
    win.minsize(640, 480)
    topmost_var = tk.BooleanVar(value=True)
    win.attributes("-topmost", True)

    top = ttk.Frame(win, padding=(10, 8, 10, 4))
    top.pack(fill="x")
    ttk.Label(
        top,
        text=f"{entry.part_number}  —  {entry.title}",
        font=("Segoe UI", 10, "bold"),
    ).pack(side="left")

    def _toggle_topmost():
        win.attributes("-topmost", bool(topmost_var.get()))

    ttk.Checkbutton(top, text="Always on Top", variable=topmost_var, command=_toggle_topmost).pack(
        side="right", padx=(8, 0)
    )
    if on_send_to_dmm is not None and entry.pins:
        ttk.Button(
            top,
            text="Send to DMM Tab ->",
            command=lambda e=entry: on_send_to_dmm(e),
        ).pack(side="right", padx=(6, 0))
    if attachment_path and Path(attachment_path).exists():
        ttk.Button(
            top,
            text="Open Attached File",
            command=lambda p=attachment_path: os.startfile(p),  # type: ignore[attr-defined]
        ).pack(side="right")

    canvas = tk.Canvas(
        win,
        height=230,
        bg="#f8fafc",
        highlightthickness=1,
        highlightbackground="#cbd5e1",
    )
    canvas.pack(fill="x", padx=10, pady=(2, 6))

    selected_state = {"pin": entry.pins[0].pin if entry.pins else "", "rects": {}}

    def _redraw(_e=None):
        selected_state["rects"] = draw_ic_package_diagram(canvas, entry, selected_pin=selected_state["pin"])

    canvas.bind("<Configure>", _redraw)

    # Rails & faults quick strip
    info_txt = scrolledtext.ScrolledText(
        win, height=5, font=("Consolas", 8), wrap="word", bg="#f8f9fa"
    )
    info_txt.pack(fill="x", padx=10, pady=(0, 6))
    lines = [f"Package: {entry.package}  |  Replacements: {entry.replacements}"]
    if entry.power_rails:
        lines.append("Power Rails: " + "  ;  ".join(entry.power_rails))
    if entry.common_faults:
        lines.append("Common Faults:")
        lines.extend(f"  • {f}" for f in entry.common_faults)
    info_txt.insert("1.0", "\n".join(lines))
    info_txt.configure(state="disabled")

    # Pinout table
    tw = ttk.Frame(win, padding=(10, 0, 10, 8))
    tw.pack(fill="both", expand=True)
    cols = ("pin", "name", "type", "expected", "notes")
    tree = ttk.Treeview(tw, columns=cols, show="headings", selectmode="browse")
    for col, title, width, anchor in [
        ("pin", "Pin / Rail", 96, "center"),
        ("name", "Signal / Function", 180, "w"),
        ("type", "Type", 66, "center"),
        ("expected", "Expected Bench Value", 170, "center"),
        ("notes", "Notes", 220, "w"),
    ]:
        tree.heading(col, text=title)
        tree.column(col, width=width, minwidth=46, anchor=anchor, stretch=(col == "notes"))

    tree.tag_configure("power", background="#fee2e2")
    tree.tag_configure("gnd", background="#e2e8f0")
    tree.tag_configure("data", background="#dbeafe")
    tree.tag_configure("ctrl", background="#ede9fe")

    for idx, p in enumerate(entry.pins):
        tree.insert("", "end", iid=str(idx), values=(p.pin, p.name, p.pin_type.upper(), p.expected, p.notes), tags=(p.pin_type,))

    vsb = ttk.Scrollbar(tw, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=vsb.set)
    tree.pack(side="left", fill="both", expand=True)
    vsb.pack(side="right", fill="y")

    def _on_sel(_e=None):
        sel = tree.selection()
        if sel:
            idx = int(sel[0])
            if 0 <= idx < len(entry.pins):
                selected_state["pin"] = entry.pins[idx].pin
                _redraw()

    def _on_canvas_click(event):
        for pid, (x0, y0, x1, y1) in selected_state["rects"].items():
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                selected_state["pin"] = pid
                for idx, p in enumerate(entry.pins):
                    if p.pin == pid and tree.exists(str(idx)):
                        tree.selection_set(str(idx))
                        tree.see(str(idx))
                _redraw()
                return

    tree.bind("<<TreeviewSelect>>", _on_sel)
    canvas.bind("<Button-1>", _on_canvas_click)
    win.bind("<Escape>", lambda _e: win.destroy())
    win.after(40, _redraw)

    _POPOUT_WINDOWS[entry.ic_id] = win
    return win


# =============================================================================
# MAIN TAB 4: IC / DATASHEET REFERENCE PANEL
# =============================================================================
class IcReferencePanel:
    """Searchable IC / Datasheet Reference main tab with visual package view, attachments & pop-out windows."""

    def __init__(
        self,
        parent: ttk.Frame,
        root: tk.Tk,
        make_help_button,
        on_send_to_dmm,
    ) -> None:
        self.parent = parent
        self.root = root
        self._make_help_button = make_help_button
        self._on_send_to_dmm = on_send_to_dmm

        self.all_entries: list[IcReferenceEntry] = []
        self.filtered_entries: list[IcReferenceEntry] = []
        self.current_entry: IcReferenceEntry | None = None
        self.attachments: dict[str, str] = load_ic_attachments()
        self.selected_pin: str = ""
        self._hit_rects: dict[str, tuple[int, int, int, int]] = {}

        self.search_var = tk.StringVar()
        self.platform_var = tk.StringVar(value="All")
        self.pin_filter_type_var = tk.StringVar(value="All")
        self.pin_search_var = tk.StringVar()
        self.displayed_pins: list[IcPinEntry] = []
        self.header_title_var = tk.StringVar(value="Select an IC from the library")
        self.attach_label_var = tk.StringVar(value="Attached File: (none)")

        self._build_ui()
        self.reload_library()

    def _build_ui(self) -> None:
        paned = ttk.PanedWindow(self.parent, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10, pady=6)

        # LEFT SIDEBAR: Search + Platform Filter + IC List
        left = ttk.LabelFrame(paned, text="1. Component / IC Library", padding=8)
        paned.add(left, weight=1)

        srow = ttk.Frame(left)
        srow.pack(fill="x", pady=(0, 6))
        ttk.Label(srow, text="Search:").pack(side="left")
        ent = ttk.Entry(srow, textvariable=self.search_var)
        ent.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.search_var.trace_add("write", lambda *_: self._refresh_list())

        prow = ttk.Frame(left)
        prow.pack(fill="x", pady=(0, 6))
        ttk.Label(prow, text="Platform:").pack(side="left")
        for pf in PLATFORM_FILTERS:
            ttk.Radiobutton(
                prow,
                text=pf,
                value=pf,
                variable=self.platform_var,
                command=self._refresh_list,
            ).pack(side="left", padx=4)

        lwrap = ttk.Frame(left)
        lwrap.pack(fill="both", expand=True, pady=(0, 6))
        self.ic_tree = ttk.Treeview(lwrap, columns=("part", "plat", "pkg"), show="headings", selectmode="browse")
        self.ic_tree.heading("part", text="IC / Part #")
        self.ic_tree.heading("plat", text="Console")
        self.ic_tree.heading("pkg", text="Package")
        self.ic_tree.column("part", width=110, anchor="w")
        self.ic_tree.column("plat", width=62, anchor="center")
        self.ic_tree.column("pkg", width=105, anchor="w")
        vsb = ttk.Scrollbar(lwrap, orient="vertical", command=self.ic_tree.yview)
        self.ic_tree.configure(yscrollcommand=vsb.set)
        self.ic_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.ic_tree.bind("<<TreeviewSelect>>", self._on_ic_select)

        ttk.Button(left, text="+ Add Custom IC...", command=self._open_add_custom_ic_dialog).pack(fill="x")

        # RIGHT DETAIL PANE
        right = ttk.Frame(paned)
        paned.add(right, weight=3)

        # Action Header Bar
        hdr = ttk.LabelFrame(right, text="2. Selected Component Overview & Tools", padding=8)
        hdr.pack(fill="x", pady=(0, 6))

        h1 = ttk.Frame(hdr)
        h1.pack(fill="x", pady=(0, 5))
        ttk.Label(h1, textvariable=self.header_title_var, font=("Segoe UI", 10, "bold")).pack(side="left")

        self._make_help_button(
            h1,
            "ic_ref",
            "IC / Datasheet Reference Help (Pop-Out, Attachments & DMM Handoff)",
        ).pack(side="right", padx=(6, 0))

        tk.Button(
            h1,
            text="Pop Out Window",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            command=self.pop_out_current,
        ).pack(side="right", padx=(6, 0))

        tk.Button(
            h1,
            text="Send to DMM Tab ->",
            font=("Segoe UI", 9, "bold"),
            bg="#0f766e",
            fg="white",
            command=self._send_current_to_dmm,
        ).pack(side="right", padx=(6, 0))

        h2 = ttk.Frame(hdr)
        h2.pack(fill="x")
        ttk.Button(h2, text="Attach Local PDF / Pinout Image...", command=self._attach_local_file).pack(
            side="left", padx=(0, 6)
        )
        self.btn_open_attach = ttk.Button(
            h2, text="Open Attached File", command=self._open_attached_file, state="disabled"
        )
        self.btn_open_attach.pack(side="left", padx=(0, 8))
        ttk.Button(h2, text="Search / Web Datasheet", command=self._open_web_datasheet).pack(side="left", padx=(0, 10))
        ttk.Label(h2, textvariable=self.attach_label_var, font=("Consolas", 8), foreground="#4b5563").pack(
            side="left", fill="x", expand=True
        )

        # Visual Package Diagram + Bench Summary Split
        mid = ttk.PanedWindow(right, orient="vertical")
        mid.pack(fill="both", expand=True)

        top_box = ttk.Frame(mid)
        mid.add(top_box, weight=2)
        top_box.columnconfigure(0, weight=1)
        top_box.columnconfigure(1, weight=1)
        top_box.rowconfigure(0, weight=1)

        diag_frame = ttk.LabelFrame(top_box, text="Visual Package / Block Diagram (Click Pin)", padding=6)
        diag_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.canvas = tk.Canvas(
            diag_frame,
            height=220,
            bg="#f8fafc",
            highlightthickness=1,
            highlightbackground="#cbd5e1",
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._redraw_diagram())
        self.canvas.bind("<Button-1>", self._on_canvas_click)

        notes_frame = ttk.LabelFrame(top_box, text="Power Rails, Common Faults & Replacements", padding=6)
        notes_frame.grid(row=0, column=1, sticky="nsew")
        self.summary_box = scrolledtext.ScrolledText(
            notes_frame, height=11, font=("Consolas", 9), state="disabled", wrap="word", bg="#f8f9fa"
        )
        self.summary_box.pack(fill="both", expand=True)

        # Bottom: Key Pins & Bench Measurements Table
        pin_frame = ttk.LabelFrame(right, text="3. Full Pinout & Bench Test Checkpoints", padding=6)
        mid.add(pin_frame, weight=2)

        pf_bar = ttk.Frame(pin_frame)
        pf_bar.pack(fill="x", pady=(0, 5))
        ttk.Label(pf_bar, text="Filter Pins:").pack(side="left")
        p_ent = ttk.Entry(pf_bar, textvariable=self.pin_search_var, width=22)
        p_ent.pack(side="left", padx=(6, 10))
        self.pin_search_var.trace_add("write", lambda *_: self._refresh_pin_table())
        for lbl, val in [("All", "All"), ("Power", "power"), ("Data/HDMI", "data"), ("Ctrl/I2C/Clk", "ctrl"), ("GND", "gnd"), ("Test/NC", "nc")]:
            ttk.Radiobutton(
                pf_bar,
                text=lbl,
                value=val,
                variable=self.pin_filter_type_var,
                command=self._refresh_pin_table,
            ).pack(side="left", padx=4)

        pwrap = ttk.Frame(pin_frame)
        pwrap.pack(fill="both", expand=True)
        cols = ("pin", "name", "type", "expected", "notes")
        self.pin_tree = ttk.Treeview(pwrap, columns=cols, show="headings", selectmode="browse")
        for col, title, width, anchor in [
            ("pin", "Pin / Rail", 96, "center"),
            ("name", "Signal / Function", 200, "w"),
            ("type", "Type", 68, "center"),
            ("expected", "Expected Bench Value", 185, "center"),
            ("notes", "Troubleshooting Notes", 300, "w"),
        ]:
            self.pin_tree.heading(col, text=title)
            self.pin_tree.column(col, width=width, minwidth=46, anchor=anchor, stretch=(col == "notes"))

        self.pin_tree.tag_configure("power", background="#fee2e2")
        self.pin_tree.tag_configure("gnd", background="#e2e8f0")
        self.pin_tree.tag_configure("data", background="#dbeafe")
        self.pin_tree.tag_configure("ctrl", background="#ede9fe")

        pvsb = ttk.Scrollbar(pwrap, orient="vertical", command=self.pin_tree.yview)
        self.pin_tree.configure(yscrollcommand=pvsb.set)
        self.pin_tree.pack(side="left", fill="both", expand=True)
        pvsb.pack(side="right", fill="y")
        self.pin_tree.bind("<<TreeviewSelect>>", self._on_pin_select)

    def reload_library(self, select_ic_id: str | None = None) -> None:
        self.all_entries = get_builtin_ics() + load_custom_ics()
        self.attachments = load_ic_attachments()
        self._refresh_list(select_ic_id=select_ic_id)

    def _refresh_list(self, select_ic_id: str | None = None) -> None:
        for item in self.ic_tree.get_children():
            self.ic_tree.delete(item)
        q = self.search_var.get().strip().lower()
        pf = self.platform_var.get()

        filtered: list[IcReferenceEntry] = []
        for e in self.all_entries:
            if pf != "All" and e.platform != pf:
                continue
            if q:
                blob = f"{e.part_number} {e.title} {e.platform} {e.category} {e.package} {e.summary} {' '.join(e.power_rails)} {' '.join(e.common_faults)}".lower()
                if q not in blob:
                    continue
            filtered.append(e)

        self.filtered_entries = filtered
        target_iid = "0"
        for idx, e in enumerate(filtered):
            iid = str(idx)
            self.ic_tree.insert("", "end", iid=iid, values=(e.part_number, e.platform, e.package.split(" ")[0]))
            if select_ic_id and e.ic_id == select_ic_id:
                target_iid = iid

        if filtered:
            self.ic_tree.selection_set(target_iid)
            self._show_entry(filtered[int(target_iid)])

    def _on_ic_select(self, _e=None) -> None:
        sel = self.ic_tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.filtered_entries):
            self._show_entry(self.filtered_entries[idx])

    def _show_entry(self, entry: IcReferenceEntry) -> None:
        self.current_entry = entry
        self.selected_pin = entry.pins[0].pin if entry.pins else ""
        self.header_title_var.set(f"{entry.part_number}  —  {entry.title}  [{entry.platform} / {entry.category}]")

        att = self.attachments.get(entry.ic_id, "")
        if att and Path(att).exists():
            self.attach_label_var.set(f"Attached: {Path(att).name}")
            self.btn_open_attach.config(state="normal")
        else:
            self.attach_label_var.set("Attached File: (none)")
            self.btn_open_attach.config(state="disabled")

        lines = [entry.summary, ""]
        if entry.power_rails:
            lines.append("POWER RAILS:")
            lines.extend(f"  • {r}" for r in entry.power_rails)
            lines.append("")
        if entry.common_faults:
            lines.append("COMMON BENCH FAULTS:")
            lines.extend(f"  • {f}" for f in entry.common_faults)
            lines.append("")
        if entry.replacements:
            lines.append(f"REPLACEMENTS / NOTES:\n  {entry.replacements}")

        self.summary_box.config(state="normal")
        self.summary_box.delete("1.0", tk.END)
        self.summary_box.insert("1.0", "\n".join(lines))
        self.summary_box.config(state="disabled")

        self.pin_filter_type_var.set("All")
        self.pin_search_var.set("")
        self._refresh_pin_table()
        self._redraw_diagram()

    def _refresh_pin_table(self) -> None:
        for item in self.pin_tree.get_children():
            self.pin_tree.delete(item)
        if self.current_entry is None:
            self.displayed_pins = []
            return
        ftype = self.pin_filter_type_var.get()
        fq = self.pin_search_var.get().strip().lower()
        shown: list[IcPinEntry] = []
        for p in self.current_entry.pins:
            if ftype != "All" and p.pin_type != ftype:
                continue
            if fq:
                blob = f"{p.pin} {p.name} {p.pin_type} {p.expected} {p.notes}".lower()
                if fq not in blob:
                    continue
            shown.append(p)
        self.displayed_pins = shown
        for idx, p in enumerate(shown):
            self.pin_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(p.pin, p.name, p.pin_type.upper(), p.expected, p.notes),
                tags=(p.pin_type,),
            )
        if shown:
            self.pin_tree.selection_set("0")

    def _redraw_diagram(self) -> None:
        if self.current_entry is None:
            return
        self._hit_rects = draw_ic_package_diagram(self.canvas, self.current_entry, selected_pin=self.selected_pin)

    def _on_pin_select(self, _e=None) -> None:
        if self.current_entry is None:
            return
        sel = self.pin_tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.displayed_pins):
            self.selected_pin = self.displayed_pins[idx].pin
            self._redraw_diagram()

    def _on_canvas_click(self, event) -> None:
        if self.current_entry is None:
            return
        for pid, (x0, y0, x1, y1) in self._hit_rects.items():
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                self.selected_pin = pid
                for idx, p in enumerate(self.displayed_pins):
                    if p.pin == pid and self.pin_tree.exists(str(idx)):
                        self.pin_tree.selection_set(str(idx))
                        self.pin_tree.see(str(idx))
                self._redraw_diagram()
                return

    def pop_out_current(self) -> tk.Toplevel | None:
        if self.current_entry is None:
            return None
        att = self.attachments.get(self.current_entry.ic_id, "")
        return open_ic_popout_window(
            self.root,
            self.current_entry,
            attachment_path=att,
            on_send_to_dmm=self._send_entry_to_dmm,
        )

    def pop_out_by_id(self, ic_id: str) -> tk.Toplevel | None:
        """Open (or raise) a floating pop-out pinout window for any IC by its stable ic_id."""
        for entry in self.all_entries:
            if entry.ic_id == ic_id:
                att = self.attachments.get(entry.ic_id, "")
                return open_ic_popout_window(
                    self.root,
                    entry,
                    attachment_path=att,
                    on_send_to_dmm=self._send_entry_to_dmm,
                )
        return None

    def _send_current_to_dmm(self) -> None:
        if self.current_entry is not None:
            self._send_entry_to_dmm(self.current_entry)

    def _send_entry_to_dmm(self, entry: IcReferenceEntry) -> None:
        if not entry.pins:
            messagebox.showinfo("No Measurable Pins", f"{entry.part_number} has no pin checkpoints defined yet.")
            return
        tpl = ic_to_dmm_template(entry)
        self._on_send_to_dmm(tpl)

    def _attach_local_file(self) -> None:
        if self.current_entry is None:
            return
        path_str = filedialog.askopenfilename(
            title=f"Attach Local PDF Datasheet or Pinout Image for {self.current_entry.part_number}",
            filetypes=[
                ("Datasheets & Images", "*.pdf;*.png;*.jpg;*.jpeg;*.webp"),
                ("PDF Files", "*.pdf"),
                ("Images", "*.png;*.jpg;*.jpeg"),
                ("All Files", "*.*"),
            ],
        )
        if not path_str:
            return
        save_ic_attachment(self.current_entry.ic_id, path_str)
        self.attachments[self.current_entry.ic_id] = path_str
        self._show_entry(self.current_entry)

    def _open_attached_file(self) -> None:
        if self.current_entry is None:
            return
        att = self.attachments.get(self.current_entry.ic_id, "")
        if not att or not Path(att).exists():
            messagebox.showwarning("File Not Found", "Attached file is missing. Click 'Attach Local PDF / Pinout Image...' to relink it.")
            return
        os.startfile(att)  # type: ignore[attr-defined]

    def _open_web_datasheet(self) -> None:
        if self.current_entry is None:
            return
        url = self.current_entry.datasheet_url or f"https://www.google.com/search?q={self.current_entry.part_number}+datasheet+pinout"
        webbrowser.open(url)

    def _open_add_custom_ic_dialog(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Add Custom IC to Reference Library")
        dlg.geometry("560x500")
        dlg.transient(self.root)
        dlg.grab_set()

        frm = ttk.Frame(dlg, padding=12)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)

        v_part = tk.StringVar()
        v_title = tk.StringVar()
        v_plat = tk.StringVar(value="PS5")
        v_pkg = tk.StringVar(value="QFN-40")
        v_diag = tk.StringVar(value="pmic_block")

        for r, (lbl, var) in enumerate([
            ("Part Number (e.g. M92T36):", v_part),
            ("Short Title:", v_title),
            ("Package (e.g. QFN-40):", v_pkg),
        ]):
            ttk.Label(frm, text=lbl).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(frm, textvariable=var).grid(row=r, column=1, sticky="ew", padx=(8, 0), pady=3)

        ttk.Label(frm, text="Platform:").grid(row=3, column=0, sticky="w", pady=3)
        ttk.Combobox(frm, textvariable=v_plat, values=["PS5", "Xbox", "Shared"], state="readonly").grid(
            row=3, column=1, sticky="ew", padx=(8, 0), pady=3
        )
        ttk.Label(frm, text="Diagram Style:").grid(row=4, column=0, sticky="w", pady=3)
        ttk.Combobox(
            frm, textvariable=v_diag, values=["pmic_block", "soic8", "qfn38", "qfn40", "qfn80"], state="readonly"
        ).grid(row=4, column=1, sticky="ew", padx=(8, 0), pady=3)

        ttk.Label(frm, text="Summary / Fault Notes:").grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 2))
        txt_sum = tk.Text(frm, height=4, font=("Segoe UI", 9), wrap="word")
        txt_sum.grid(row=6, column=0, columnspan=2, sticky="ew")

        ttk.Label(
            frm,
            text="Key Pins (one per line:  Pin | Name | power/gnd/data/ctrl | Expected | Notes):",
        ).grid(row=7, column=0, columnspan=2, sticky="w", pady=(8, 2))
        txt_pins = tk.Text(frm, height=7, font=("Consolas", 9), wrap="none")
        txt_pins.insert("1.0", "1 | VCC 3.3V | power | 3.3V | Check decoupling cap\n4 | GND | gnd | <=0.025V | Ground")
        txt_pins.grid(row=8, column=0, columnspan=2, sticky="nsew")
        frm.rowconfigure(8, weight=1)

        def _save():
            pn = v_part.get().strip()
            if not pn:
                messagebox.showwarning("Missing Part Number", "Enter a part number (e.g., M92T36).", parent=dlg)
                return
            pins: list[IcPinEntry] = []
            for raw_ln in txt_pins.get("1.0", tk.END).splitlines():
                ln = raw_ln.strip()
                if not ln:
                    continue
                parts = [x.strip() for x in ln.split("|")]
                pin_id = parts[0]
                pname = parts[1] if len(parts) > 1 else pin_id
                ptype = parts[2].lower() if len(parts) > 2 and parts[2].lower() in PIN_TYPE_COLORS else "ctrl"
                pexp = parts[3] if len(parts) > 3 else "-"
                pnote = parts[4] if len(parts) > 4 else ""
                pins.append(IcPinEntry(pin_id, pname, ptype, pexp, "DIOD", None, None, pnote))

            slug = re.sub(r"[^A-Za-z0-9]+", "_", pn.lower()).strip("_") or "ic"
            entry = IcReferenceEntry(
                ic_id=f"custom_{slug}",
                part_number=pn,
                title=v_title.get().strip() or f"Custom {pn} IC",
                platform=v_plat.get(),
                category="Custom",
                package=v_pkg.get().strip() or "QFN",
                diagram_kind=v_diag.get(),
                pin_count=len(pins),
                summary=txt_sum.get("1.0", tk.END).strip() or "Custom bench reference entry.",
                pins=pins,
                is_custom=True,
            )
            save_custom_ic(entry)
            dlg.destroy()
            self.reload_library(select_ic_id=entry.ic_id)

        btns = ttk.Frame(frm)
        btns.grid(row=9, column=0, columnspan=2, sticky="e", pady=(8, 0))
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="right", padx=(6, 0))
        tk.Button(btns, text="Save Custom IC", bg="#0f766e", fg="white", font=("Segoe UI", 9, "bold"), command=_save).pack(
            side="right"
        )
