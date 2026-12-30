"""Main Tab 4: IC / Datasheet Reference Library with Visual Pinouts, Pop-Out Floating Windows & DMM Handoff."""

from __future__ import annotations

import os
import re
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

from ic_reference_db import (
    IcPinEntry,
    IcReferenceEntry,
    get_bundled_ic_photo,
    get_builtin_ics,
    ic_to_dmm_template,
    load_custom_ics,
    load_ic_attachments,
    save_custom_ic,
    save_ic_attachment,
)

_REF_PIL_CACHE: dict[str, object] = {}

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
def _bind_frame_wraplength(
    container: tk.Misc,
    label: ttk.Label,
    sibling_widgets: list[tk.Widget],
    extra_pad: int = 20,
    min_wrap: int = 120,
) -> None:
    """Dynamically wrap a ttk.Label to fit remaining horizontal space inside its container."""
    state = {"last": 0}

    def _update(event=None) -> None:
        cw = event.width if event is not None else container.winfo_width()
        if cw <= 1:
            return
        used = sum(w.winfo_reqwidth() + 8 for w in sibling_widgets if w.winfo_exists())
        avail = max(min_wrap, cw - used - extra_pad)
        if abs(avail - state["last"]) > 4:
            state["last"] = avail
            label.configure(wraplength=avail)

    container.bind("<Configure>", _update, add="+")


def _fit_single_line(text: str, max_px: int, font_size: int) -> str:
    """Trim a short label cleanly with an ellipsis only when it cannot fit on one line."""
    char_px = max(4.2, font_size * 0.64)
    max_chars = max(3, int(max_px / char_px))
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def _draw_diagram_header(
    canvas: tk.Canvas,
    w: int,
    entry: IcReferenceEntry,
) -> int:
    """Draw wrapped diagram title and color legend without overlap; return bottom Y coordinate."""
    legend_items = [("Power", "power"), ("GND", "gnd"), ("Data", "data"), ("Ctrl/I2C", "ctrl")]
    gap = 4
    pill_h = 14
    pill_w = min(54, max(36, (w - 16 - 3 * gap) // 4))
    legend_fs = 7 if pill_w >= 46 else 6
    legend_w = 4 * pill_w + 3 * gap

    title_text = f"{entry.part_number} — {entry.package} (Top View)"
    title_fs = 9 if w >= 360 else 8
    single_row = w >= (legend_w + 260)

    if single_row:
        title_max_w = max(120, w - legend_w - 24)
        tid = canvas.create_text(
            8,
            6,
            anchor="nw",
            width=title_max_w,
            text=title_text,
            font=("Segoe UI", title_fs, "bold"),
            fill="#0f172a",
        )
        lx = w - 8
        ly0 = 6
        for lbl, ptype in reversed(legend_items):
            bg, fg = PIN_TYPE_COLORS[ptype]
            canvas.create_rectangle(lx - pill_w, ly0, lx, ly0 + pill_h, fill=bg, outline="#334155")
            canvas.create_text(
                lx - pill_w // 2,
                ly0 + pill_h // 2,
                text=lbl if pill_w >= 44 else lbl.split("/")[0],
                font=("Segoe UI", legend_fs, "bold"),
                fill=fg,
            )
            lx -= pill_w + gap
        tb = canvas.bbox(tid)
        title_bot = tb[3] if tb else (6 + 16)
        legend_bot = ly0 + pill_h
        return max(title_bot, legend_bot) + 6

    # Stacked header for narrow canvases: full-width wrapped title above legend row
    tid = canvas.create_text(
        8,
        5,
        anchor="nw",
        width=max(80, w - 16),
        text=title_text,
        font=("Segoe UI", title_fs, "bold"),
        fill="#0f172a",
    )
    tb = canvas.bbox(tid)
    ly0 = (tb[3] if tb else 22) + 4
    lx = 8
    for lbl, ptype in legend_items:
        bg, fg = PIN_TYPE_COLORS[ptype]
        canvas.create_rectangle(lx, ly0, lx + pill_w, ly0 + pill_h, fill=bg, outline="#334155")
        canvas.create_text(
            lx + pill_w // 2,
            ly0 + pill_h // 2,
            text=lbl if pill_w >= 44 else lbl.split("/")[0],
            font=("Segoe UI", legend_fs, "bold"),
            fill=fg,
        )
        lx += pill_w + gap
    return ly0 + pill_h + 6


def _draw_selected_banner(
    canvas: tk.Canvas,
    w: int,
    h: int,
    header_bottom: int,
    sel_info: IcPinEntry | None,
) -> int:
    """Draw a wrapped selected-pin summary banner at the bottom and return available Y bottom."""
    if sel_info is None or (h - header_bottom) < 105:
        return h - 4

    fs = 8 if w >= 420 else 7
    parts = [f"Selected Pin {sel_info.pin}: {sel_info.name}"]
    if sel_info.expected:
        parts.append(sel_info.expected)
    if sel_info.notes and w >= 300 and (h - header_bottom) >= 132:
        parts.append(sel_info.notes)
    banner = "  |  ".join(parts)

    # Keep wrapped banner within ~2 lines so it never crowds out the package drawing
    chars_per_line = max(24, int((w - 16) / max(4.5, fs * 0.64)))
    max_lines = 2 if (h - header_bottom) >= 145 else 1
    max_chars = chars_per_line * max_lines
    if len(banner) > max_chars:
        banner = banner[: max_chars - 1].rstrip() + "…"

    tid = canvas.create_text(
        w // 2,
        h - 4,
        anchor="s",
        justify="center",
        width=max(100, w - 16),
        text=banner,
        font=("Consolas", fs, "bold"),
        fill="#1d4ed8",
    )
    bb = canvas.bbox(tid)
    return (bb[1] - 4) if bb else (h - 18)


def draw_ic_package_diagram(
    canvas: tk.Canvas,
    entry: IcReferenceEntry,
    selected_pin: str = "",
    *,
    zoom: float = 1.0,
    pan_x: float = 0.0,
    pan_y: float = 0.0,
) -> dict[str, tuple[int, int, int, int]]:
    """Render an auto-scaling interactive top-view IC package, photo overlay, or power-block diagram."""
    canvas.delete("all")
    hit_rects: dict[str, tuple[int, int, int, int]] = {}

    raw_w = canvas.winfo_width()
    raw_h = canvas.winfo_height()
    if raw_w <= 1:
        try:
            raw_w = int(float(canvas.cget("width")))
        except (tk.TclError, ValueError):
            raw_w = 420
    if raw_h <= 1:
        try:
            raw_h = int(float(canvas.cget("height")))
        except (tk.TclError, ValueError):
            raw_h = 220

    w = max(180, raw_w)
    h = max(140, raw_h)
    zoom = max(1.0, min(8.0, float(zoom)))
    if zoom <= 1.001:
        zoom = 1.0
        pan_x = 0.0
        pan_y = 0.0

    header_bottom = _draw_diagram_header(canvas, w, entry)
    pin_map = {p.pin: p for p in entry.pins}
    content_bottom = _draw_selected_banner(canvas, w, h, header_bottom, pin_map.get(selected_pin))

    ref_photo = get_bundled_ic_photo(entry)
    if ref_photo is not None and PIL_AVAILABLE and Image is not None and ImageTk is not None:
        if _draw_reference_photo_overlay(
            canvas,
            w,
            header_bottom,
            content_bottom,
            entry,
            ref_photo,
            pin_map,
            selected_pin,
            hit_rects,
            zoom=zoom,
            pan_x=pan_x,
            pan_y=pan_y,
        ):
            return hit_rects

    chrome_ids = set(canvas.find_all())
    if entry.diagram_kind == "soic8":
        _draw_soic8(canvas, w, header_bottom, content_bottom, entry, pin_map, selected_pin, hit_rects)
    elif entry.diagram_kind in ("qfn40", "qfn38", "qfn80"):
        _draw_qfn(canvas, w, header_bottom, content_bottom, entry, pin_map, selected_pin, hit_rects)
    else:
        _draw_pmic_block(canvas, w, header_bottom, content_bottom, entry, selected_pin, hit_rects)

    if zoom > 1.001 or abs(pan_x) > 0.5 or abs(pan_y) > 0.5:
        cx = w / 2.0
        cy = (header_bottom + content_bottom) / 2.0
        body_ids = [iid for iid in canvas.find_all() if iid not in chrome_ids]
        for iid in body_ids:
            canvas.scale(iid, cx, cy, zoom, zoom)
            canvas.move(iid, pan_x, pan_y)
            if canvas.type(iid) == "text":
                try:
                    fspec = canvas.itemcget(iid, "font")
                    parts = canvas.tk.splitlist(fspec)
                    if len(parts) >= 2:
                        base_sz = abs(int(parts[1]))
                        new_sz = max(6, min(24, int(round(base_sz * min(zoom, 2.5)))))
                        new_font = (parts[0], new_sz, *parts[2:])
                        canvas.itemconfigure(iid, font=new_font)
                except Exception:
                    pass
        # Transform clickable hit boxes to match zoomed/panned vector diagram
        transformed: dict[str, tuple[int, int, int, int]] = {}
        for pid, (x0, y0, x1, y1) in hit_rects.items():
            nx0 = int(round((x0 - cx) * zoom + cx + pan_x))
            ny0 = int(round((y0 - cy) * zoom + cy + pan_y))
            nx1 = int(round((x1 - cx) * zoom + cx + pan_x))
            ny1 = int(round((y1 - cy) * zoom + cy + pan_y))
            if ny1 >= header_bottom and ny0 <= content_bottom:
                transformed[pid] = (nx0, max(header_bottom, ny0), nx1, min(content_bottom, ny1))
        hit_rects = transformed

        # Mask header & bottom banner strips so zoomed vector elements never overlap fixed chrome
        bg_col = canvas.cget("bg") or "#f8fafc"
        top_mask = canvas.create_rectangle(0, 0, w, header_bottom, fill=bg_col, outline="")
        bot_mask = canvas.create_rectangle(0, content_bottom, w, h, fill=bg_col, outline="")
        canvas.tag_raise(top_mask)
        canvas.tag_raise(bot_mask)
        for cid in chrome_ids:
            canvas.tag_raise(cid)

    return hit_rects


def _draw_reference_photo_overlay(
    c: tk.Canvas,
    w: int,
    y_top: int,
    y_bot: int,
    entry: IcReferenceEntry,
    photo_path: Path,
    pin_map: dict[str, IcPinEntry],
    selected_pin: str,
    hit_rects: dict[str, tuple[int, int, int, int]],
    *,
    zoom: float = 1.0,
    pan_x: float = 0.0,
    pan_y: float = 0.0,
) -> bool:
    """Render an auto-scaling (and zoomable/pannable) reference macro photo with clickable test-point overlays."""
    vp_x0 = 6
    vp_y0 = y_top + 2
    vp_x1 = max(vp_x0 + 80, w - 6)
    vp_y1 = max(vp_y0 + 60, y_bot - 2)
    vp_w = vp_x1 - vp_x0
    vp_h = vp_y1 - vp_y0

    key = str(photo_path)
    pil_im = _REF_PIL_CACHE.get(key)
    if pil_im is None:
        try:
            pil_im = Image.open(photo_path).convert("RGB")
            _REF_PIL_CACHE[key] = pil_im
        except Exception:
            return False

    iw, ih = pil_im.size
    base_scale = min(vp_w / max(1, iw), vp_h / max(1, ih))
    scale = base_scale * max(1.0, zoom)
    full_w = max(40.0, iw * scale)
    full_h = max(30.0, ih * scale)

    if zoom <= 1.001:
        pan_x = 0.0
        pan_y = 0.0
    else:
        max_px = max(0.0, (full_w - vp_w) / 2.0 + vp_w * 0.25)
        max_py = max(0.0, (full_h - vp_h) / 2.0 + vp_h * 0.25)
        pan_x = max(-max_px, min(max_px, pan_x))
        pan_y = max(-max_py, min(max_py, pan_y))

    img_x0 = vp_x0 + (vp_w - full_w) / 2.0 + pan_x
    img_y0 = vp_y0 + (vp_h - full_h) / 2.0 + pan_y

    # Viewport crop so zooming up to 800% stays fast & crisp
    vis_x0 = max(float(vp_x0), img_x0)
    vis_y0 = max(float(vp_y0), img_y0)
    vis_x1 = min(float(vp_x1), img_x0 + full_w)
    vis_y1 = min(float(vp_y1), img_y0 + full_h)
    if vis_x1 > vis_x0 + 1 and vis_y1 > vis_y0 + 1:
        src_x0 = max(0, int((vis_x0 - img_x0) / scale))
        src_y0 = max(0, int((vis_y0 - img_y0) / scale))
        src_x1 = min(iw, int((vis_x1 - img_x0) / scale) + 1)
        src_y1 = min(ih, int((vis_y1 - img_y0) / scale) + 1)
        if src_x1 > src_x0 and src_y1 > src_y0:
            cropped = pil_im.crop((src_x0, src_y0, src_x1, src_y1))
            out_w = max(1, int(round((src_x1 - src_x0) * scale)))
            out_h = max(1, int(round((src_y1 - src_y0) * scale)))
            resample = Image.Resampling.BILINEAR if zoom > 1.8 else Image.Resampling.LANCZOS
            resized = cropped.resize((out_w, out_h), resample)
            tk_photo = ImageTk.PhotoImage(resized)
            c._ref_tk_img = tk_photo  # type: ignore[attr-defined]  # prevent GC
            draw_x = img_x0 + src_x0 * scale
            draw_y = img_y0 + src_y0 * scale
            c.create_image(draw_x, draw_y, anchor="nw", image=tk_photo)
            c.create_rectangle(vis_x0, vis_y0, vis_x1, vis_y1, outline="#334155", width=1)

    if not entry.reference_pins:
        return True

    vis_dw = max(1.0, vis_x1 - vis_x0)
    vis_dh = max(1.0, vis_y1 - vis_y0)
    r_base = max(4, min(9, int(min(vis_dw, vis_dh) * 0.032)))
    show_all_badges = (zoom > 1.05) or (vis_dw >= 260 and vis_dh >= 135)
    badge_fs = 9 if (zoom >= 1.5 and vis_dw >= 360) else (8 if vis_dw >= 420 else 7)
    placed_boxes: list[tuple[int, int, int, int]] = []

    def _overlaps_any(box: tuple[int, int, int, int]) -> bool:
        bx0, by0, bx1, by1 = box
        for ax0, ay0, ax1, ay1 in placed_boxes:
            if bx0 < ax1 + 2 and ax0 < bx1 + 2 and by0 < ay1 + 2 and ay0 < by1 + 2:
                return True
        return False

    # Draw unselected pins first, then selected pin on top so active callout always wins placement
    ordered_pins = sorted(
        entry.reference_pins.items(),
        key=lambda kv: (1 if kv[0] == selected_pin else 0),
    )

    # First pass: draw all visible pin dots & base hit rects
    pin_centers: dict[str, tuple[int, int, int, str]] = {}
    for pid, (nx, ny) in ordered_pins:
        px = int(round(img_x0 + nx * full_w))
        py = int(round(img_y0 + ny * full_h))
        if not (vp_x0 + 2 <= px <= vp_x1 - 2 and vp_y0 + 2 <= py <= vp_y1 - 2):
            continue
        pinfo = pin_map.get(pid)
        ptype = pinfo.pin_type if pinfo else "power"
        bg, _fg = PIN_TYPE_COLORS.get(ptype, ("#ef4444", "#ffffff"))
        is_sel = (pid == selected_pin)
        r = (r_base + 2) if is_sel else r_base
        out_c = "#facc15" if is_sel else "#ffffff"
        c.create_oval(px - r, py - r, px + r, py + r, fill=bg, outline=out_c, width=3 if is_sel else 1.5)
        hit_rects[pid] = (px - r - 4, py - r - 4, px + r + 4, py + r + 4)
        pin_centers[pid] = (px, py, r, bg)

    # Second pass: place non-overlapping pill badges (selected pin prioritized first!)
    badge_order = sorted(
        pin_centers.keys(),
        key=lambda pid: (0 if pid == selected_pin else 1),
    )
    for pid in badge_order:
        is_sel = (pid == selected_pin)
        if not is_sel and not show_all_badges:
            continue
        px, py, r, bg = pin_centers[pid]
        pinfo = pin_map.get(pid)
        # Concise badge text: pin_id + nominal voltage/role
        if pinfo and "->" in pinfo.name:
            short_v = pinfo.name.split("->")[0].strip()
            lbl = f"{pid} ({short_v})" if short_v not in pid else pid
        else:
            lbl = pid
        if vis_dw < 360 and zoom <= 1.2:
            lbl = pid

        fs = badge_fs + (1 if is_sel else 0)
        est_w = max(34, int(len(lbl) * max(4.8, fs * 0.72)) + 10)
        est_h = fs + 7

        # Candidate anchor placements around (px, py): Right, Left, Above, Below
        candidates = [
            (px + r + 5, py - est_h // 2),
            (px - r - 5 - est_w, py - est_h // 2),
            (px - est_w // 2, py - r - 4 - est_h),
            (px - est_w // 2, py + r + 4),
        ]
        # Prefer Left when dot is on right third of viewport so labels stay inside bounds
        if px > vp_x0 + vp_w * 0.64:
            candidates = [candidates[1], candidates[0], candidates[2], candidates[3]]

        chosen_box: tuple[int, int, int, int] | None = None
        for cx0, cy0 in candidates:
            cx0 = max(vp_x0 + 2, min(vp_x1 - 2 - est_w, cx0))
            cy0 = max(vp_y0 + 2, min(vp_y1 - 2 - est_h, cy0))
            box = (cx0, cy0, cx0 + est_w, cy0 + est_h)
            if not _overlaps_any(box):
                chosen_box = box
                break

        if chosen_box is None:
            continue  # Skip overlapping secondary badge rather than colliding!

        bx0, by0, bx1, by1 = chosen_box
        placed_boxes.append(chosen_box)
        c.create_rectangle(
            bx0, by0, bx1, by1,
            fill="#0f172a",
            outline="#facc15" if is_sel else bg,
            width=2 if is_sel else 1,
        )
        c.create_text(
            (bx0 + bx1) // 2,
            (by0 + by1) // 2,
            text=lbl,
            font=("Consolas", fs, "bold"),
            fill="#facc15" if is_sel else "#f8fafc",
        )
        # Expand clickable hit box to include badge
        hx0, hy0, hx1, hy1 = hit_rects[pid]
        hit_rects[pid] = (min(hx0, bx0), min(hy0, by0), max(hx1, bx1), max(hy1, by1))

    return True


def _draw_soic8(
    c: tk.Canvas,
    w: int,
    y_top: int,
    y_bot: int,
    entry: IcReferenceEntry,
    pin_map: dict[str, IcPinEntry],
    selected_pin: str,
    hit_rects: dict[str, tuple[int, int, int, int]],
) -> None:
    avail_h = max(60, y_bot - y_top)
    cx = w // 2
    cy = y_top + avail_h // 2

    pad_w = max(18, min(30, int(w * 0.075)))
    bw = max(62, min(132, int(w * 0.28)))
    bh = max(56, min(156, int(avail_h * 0.88)))
    x0, y0, x1, y1 = cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2

    c.create_rectangle(x0, y0, x1, y1, fill="#1e293b", outline="#0f172a", width=2)
    notch_r = max(6, min(14, bw // 9))
    c.create_arc(cx - notch_r, y0 - notch_r + 2, cx + notch_r, y0 + notch_r - 2, start=180, extent=180, fill="#f8fafc", outline="#94a3b8")
    dot_d = max(5, min(10, bw // 13))
    c.create_oval(x0 + 8, y0 + 8, x0 + 8 + dot_d, y0 + 8 + dot_d, fill="#f8fafc", outline="")

    body_fs = 10 if bw >= 110 else (8 if bw >= 82 else 7)
    sub_fs = 8 if bw >= 96 else 7
    pid_txt = c.create_text(
        cx,
        cy - (6 if bh >= 74 else 0),
        width=max(44, bw - 10),
        justify="center",
        text=entry.part_number,
        font=("Consolas", body_fs, "bold"),
        fill="#f8fafc",
    )
    if bh >= 74:
        pb = c.bbox(pid_txt)
        sub_y = (pb[3] + 2) if pb else (cy + 6)
        if sub_y + 10 <= y1:
            c.create_text(cx, sub_y, anchor="n", text="SOIC-8", font=("Segoe UI", sub_fs), fill="#cbd5e1")

    step = bh / 4.0
    pad_half_h = max(6, min(11, int(step * 0.36)))
    pin_num_fs = 9 if (pad_w >= 24 and pad_half_h >= 9) else 7
    left_label_w = max(36, (x0 - pad_w) - 10)
    right_label_w = max(36, w - (x1 + pad_w) - 10)
    lbl_fs = 8 if min(left_label_w, right_label_w) >= 105 else (7 if min(left_label_w, right_label_w) >= 64 else 6)
    line_h = max(10, int(lbl_fs * 1.55))
    max_lbl_lines = 1 if step < (line_h * 2 + 2) else 2

    def _fit_soic_label(text: str, avail_w: int) -> str:
        cpl = max(5, int(avail_w / max(4.2, lbl_fs * 0.64)))
        cap = cpl * max_lbl_lines
        if len(text) <= cap:
            return text
        return text[: cap - 1].rstrip() + "…"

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
                rx0, ry0, rx1, ry1 = x0 - pad_w, py - pad_half_h, x0, py + pad_half_h
                c.create_rectangle(rx0, ry0, rx1, ry1, fill=bg, outline=out_col, width=out_w)
                c.create_text((rx0 + rx1) // 2, py, text=pnum, font=("Consolas", pin_num_fs, "bold"), fill=fg)
                if pinfo:
                    c.create_text(
                        rx0 - 5,
                        py,
                        anchor="e",
                        justify="right",
                        width=left_label_w,
                        text=_fit_soic_label(pinfo.name, left_label_w),
                        font=("Consolas", lbl_fs, "bold"),
                        fill="#b91c1c" if is_sel else "#0f172a",
                    )
                hit_rects[pnum] = (4, ry0 - 2, rx1, ry1 + 2)
            else:
                rx0, ry0, rx1, ry1 = x1, py - pad_half_h, x1 + pad_w, py + pad_half_h
                c.create_rectangle(rx0, ry0, rx1, ry1, fill=bg, outline=out_col, width=out_w)
                c.create_text((rx0 + rx1) // 2, py, text=pnum, font=("Consolas", pin_num_fs, "bold"), fill=fg)
                if pinfo:
                    c.create_text(
                        rx1 + 5,
                        py,
                        anchor="w",
                        justify="left",
                        width=right_label_w,
                        text=_fit_soic_label(pinfo.name, right_label_w),
                        font=("Consolas", lbl_fs, "bold"),
                        fill="#b91c1c" if is_sel else "#0f172a",
                    )
                hit_rects[pnum] = (rx0, ry0 - 2, w - 4, ry1 + 2)


def _draw_qfn(
    c: tk.Canvas,
    w: int,
    y_top: int,
    y_bot: int,
    entry: IcReferenceEntry,
    pin_map: dict[str, IcPinEntry],
    selected_pin: str,
    hit_rects: dict[str, tuple[int, int, int, int]],
) -> None:
    avail_h = max(60, y_bot - y_top)

    if entry.diagram_kind == "qfn40":
        counts = (10, 10, 10, 10)  # Left, Bottom, Right, Top (CCW from Pin 1)
    elif entry.diagram_kind == "qfn38":
        counts = (10, 9, 10, 9)
    else:
        counts = (20, 20, 20, 20)

    c1_end = counts[0]
    c2_end = c1_end + counts[1]
    c3_end = c2_end + counts[2]
    c4_end = c3_end + counts[3]

    numbered_mapped = sum(1 for k in pin_map if k.isdigit())
    dense_mode = (numbered_mapped > 12) or (w < 320) or (avail_h < 130)

    def _callout_visible(pnum_str: str) -> bool:
        return (pnum_str in pin_map) and (pnum_str == selected_pin or not dense_mode)

    # Also auto-switch to selected-only callouts if any single side has too many mapped pins to fit cleanly
    if not dense_mode:
        side_counts = [
            sum(1 for n in range(1, c1_end + 1) if str(n) in pin_map),
            sum(1 for n in range(c1_end + 1, c2_end + 1) if str(n) in pin_map),
            sum(1 for n in range(c2_end + 1, c3_end + 1) if str(n) in pin_map),
            sum(1 for n in range(c3_end + 1, c4_end + 1) if str(n) in pin_map),
        ]
        if max(side_counts[0], side_counts[2]) * 16 > avail_h:
            dense_mode = True
        elif max(side_counts[1], side_counts[3]) * 82 > (w - 16):
            dense_mode = True

    has_top_callout = any(_callout_visible(str(n)) for n in range(c3_end + 1, c4_end + 1))
    has_bot_callout = any(_callout_visible(str(n)) for n in range(c1_end + 1, c2_end + 1))

    pad_len = max(5, min(11, int(min(w, avail_h) * 0.045)))
    top_res = pad_len + (26 if has_top_callout else 16)
    bot_res = pad_len + (26 if has_bot_callout else 16)
    side_res = pad_len + max(58, min(126, int(w * 0.27)))

    max_side_h = max(48, avail_h - top_res - bot_res)
    max_side_w = max(48, w - 2 * side_res)
    side = max(48, min(200, max_side_h, max_side_w))

    cx = w // 2
    cy = y_top + top_res + max_side_h // 2
    x0, y0, x1, y1 = cx - side // 2, cy - side // 2, cx + side // 2, cy + side // 2

    # Package body
    c.create_rectangle(x0, y0, x1, y1, fill="#1e293b", outline="#0f172a", width=2)
    # Pin 1 dot (top-left corner; pins run counter-clockwise: L -> B -> R -> T)
    dot_s = max(4, min(8, side // 18))
    c.create_oval(x0 + 5, y0 + 5, x0 + 5 + dot_s, y0 + 5 + dot_s, fill="#f8fafc", outline="")

    # Exposed center thermal GND pad
    ep_s = max(26, int(side * 0.48))
    ex0, ey0, ex1, ey1 = cx - ep_s // 2, cy - ep_s // 2, cx + ep_s // 2, cy + ep_s // 2
    ep_sel = (selected_pin == "E-Pad")
    c.create_rectangle(
        ex0, ey0, ex1, ey1,
        fill="#334155",
        outline="#facc15" if ep_sel else "#94a3b8",
        width=3 if ep_sel else 1,
    )
    ep_fs = 8 if ep_s >= 64 else (7 if ep_s >= 46 else 6)
    ep_sub_fs = 7 if ep_s >= 62 else 6
    if ep_s >= 44:
        pn_id = c.create_text(
            cx,
            cy - 6,
            width=max(24, ep_s - 6),
            justify="center",
            text=entry.part_number,
            font=("Consolas", ep_fs, "bold"),
            fill="#f8fafc",
        )
        pb = c.bbox(pn_id)
        sub_y = (pb[3] + 2) if pb else (cy + 4)
        if sub_y + 10 <= ey1:
            c.create_text(
                cx,
                sub_y,
                anchor="n",
                text="E-Pad (GND)" if ep_s >= 62 else "E-Pad",
                font=("Segoe UI", ep_sub_fs),
                fill="#cbd5e1",
            )
    else:
        c.create_text(
            cx,
            cy,
            width=max(20, ep_s - 4),
            justify="center",
            text=_fit_single_line(entry.part_number, ep_s - 4, ep_fs),
            font=("Consolas", ep_fs, "bold"),
            fill="#f8fafc",
        )
    hit_rects["E-Pad"] = (ex0, ey0, ex1, ey1)

    callouts: dict[str, list[tuple[int, int, str, IcPinEntry, bool]]] = {"L": [], "R": [], "T": [], "B": []}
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
            if is_sel or not dense_mode:
                callouts[side_id].append(((px0 + px1) // 2, (py0 + py1) // 2, pnum_str, pinfo, is_sel))

    margin = max(4, min(8, int(side * 0.055)))
    span = max(20, side - 2 * margin)

    # Left side (top -> bottom)
    n = counts[0]
    step = span / n
    pw = max(2, int(step * 0.62))
    for i in range(n):
        py = int(y0 + margin + (i + 0.5) * step)
        _draw_pad(x0 - pad_len, py - pw // 2, x0, py + pw // 2, str(pin_num), "L")
        pin_num += 1

    # Bottom side (left -> right)
    n = counts[1]
    step = span / n
    pw = max(2, int(step * 0.62))
    for i in range(n):
        px = int(x0 + margin + (i + 0.5) * step)
        _draw_pad(px - pw // 2, y1, px + pw // 2, y1 + pad_len, str(pin_num), "B")
        pin_num += 1

    # Right side (bottom -> top)
    n = counts[2]
    step = span / n
    pw = max(2, int(step * 0.62))
    for i in range(n):
        py = int(y1 - margin - (i + 0.5) * step)
        _draw_pad(x1, py - pw // 2, x1 + pad_len, py + pw // 2, str(pin_num), "R")
        pin_num += 1

    # Top side (right -> left)
    n = counts[3]
    step = span / n
    pw = max(2, int(step * 0.62))
    for i in range(n):
        px = int(x1 - margin - (i + 0.5) * step)
        _draw_pad(px - pw // 2, y0 - pad_len, px + pw // 2, y0, str(pin_num), "T")
        pin_num += 1

    # Draw collision-avoiding callouts for Left & Right sides
    left_avail = max(40, (x0 - pad_len) - 10)
    right_avail = max(40, w - (x1 + pad_len) - 10)
    base_fs = 7 if min(left_avail, right_avail) >= 72 else 6
    min_dy = 15 if base_fs >= 7 else 13

    for side_id, avail_side_w in (("L", left_avail), ("R", right_avail)):
        items = sorted(callouts[side_id], key=lambda item: item[1])
        if not items:
            continue
        ys = [float(item[1]) for item in items]
        y_min = float(max(y_top + 8, y0 + 2))
        y_max = float(min(y_bot - 8, y1 - 2))
        if y_max < y_min:
            y_min, y_max = float(y_top + 8), float(y_bot - 8)
        # Forward push-down pass
        for idx in range(len(ys)):
            if idx == 0:
                ys[idx] = max(y_min, ys[idx])
            else:
                ys[idx] = max(ys[idx], ys[idx - 1] + min_dy)
        # Backward pull-up pass if pushed past bottom
        if ys[-1] > y_max:
            ys[-1] = y_max
            for idx in range(len(ys) - 2, -1, -1):
                ys[idx] = min(ys[idx], ys[idx + 1] - min_dy)
        for idx in range(len(ys)):
            ys[idx] = max(y_min, min(y_max, ys[idx]))

        for (pad_x, pad_y, pnum_str, pinfo, is_sel), adj_y in zip(items, ys):
            fs = min(8, base_fs + 1) if is_sel else base_fs
            raw_tag = f"P{pnum_str}: {pinfo.name.split(' ')[0]}"
            tag = _fit_single_line(raw_tag, avail_side_w, fs)
            tcol = "#b91c1c" if is_sel else "#0f172a"
            iy = int(adj_y)
            if side_id == "L":
                tx = x0 - pad_len - 7
                if abs(iy - pad_y) > 1:
                    c.create_line(x0 - pad_len - 1, pad_y, tx + 2, iy, fill="#94a3b8", width=1)
                c.create_text(tx, iy, anchor="e", text=tag, font=("Consolas", fs, "bold"), fill=tcol)
            else:
                tx = x1 + pad_len + 7
                if abs(iy - pad_y) > 1:
                    c.create_line(x1 + pad_len + 1, pad_y, tx - 2, iy, fill="#94a3b8", width=1)
                c.create_text(tx, iy, anchor="w", text=tag, font=("Consolas", fs, "bold"), fill=tcol)

    # Draw horizontally-spaced callouts for Top & Bottom sides with leader lines
    for side_id in ("T", "B"):
        items = sorted(callouts[side_id], key=lambda item: item[0])
        if not items:
            continue
        per_item_max_w = max(48, min(116, (w - 16) // max(1, len(items)) - 6))
        entries_tb = []
        for pad_x, pad_y, pnum_str, pinfo, is_sel in items:
            fs = min(8, base_fs + 1) if is_sel else base_fs
            raw_tag = f"P{pnum_str}: {pinfo.name.split(' ')[0]}"
            tag = _fit_single_line(raw_tag, per_item_max_w, fs)
            est_w = max(36, int(len(tag) * max(4.8, fs * 0.68)) + 8)
            entries_tb.append([float(pad_x), est_w, pad_x, pad_y, tag, fs, is_sel])

        # Forward + backward horizontal separation across [6, w - 6]
        for idx, row in enumerate(entries_tb):
            half_w = row[1] / 2.0
            if idx == 0:
                row[0] = max(6.0 + half_w, row[0])
            else:
                prev = entries_tb[idx - 1]
                min_x = prev[0] + prev[1] / 2.0 + half_w + 4.0
                row[0] = max(row[0], min_x)
        last = entries_tb[-1]
        if last[0] + last[1] / 2.0 > w - 6:
            last[0] = (w - 6) - last[1] / 2.0
            for idx in range(len(entries_tb) - 2, -1, -1):
                cur = entries_tb[idx]
                nxt = entries_tb[idx + 1]
                max_x = nxt[0] - nxt[1] / 2.0 - cur[1] / 2.0 - 4.0
                cur[0] = min(cur[0], max_x)

        for adj_x, est_w, pad_x, pad_y, tag, fs, is_sel in entries_tb:
            tx = int(max(6 + est_w // 2, min(w - 6 - est_w // 2, adj_x)))
            tcol = "#b91c1c" if is_sel else "#0f172a"
            if side_id == "T":
                ty = max(y_top + 7, y0 - pad_len - 13)
                c.create_line(pad_x, y0 - pad_len - 1, tx, ty + 6, fill="#94a3b8", width=1)
                c.create_text(tx, ty, anchor="center", text=tag, font=("Consolas", fs, "bold"), fill=tcol)
            else:
                ty = min(y_bot - 7, y1 + pad_len + 13)
                c.create_line(pad_x, y1 + pad_len + 1, tx, ty - 6, fill="#94a3b8", width=1)
                c.create_text(tx, ty, anchor="center", text=tag, font=("Consolas", fs, "bold"), fill=tcol)

    # Clean corner pin-number guide markers (placed neatly inside package corners if room, else outside pads)
    corner_fs = 7 if min(w, avail_h) >= 165 else 6
    off_x = pad_len + 3
    top_corner_y = max(y_top + 10, y0 - 2)
    bot_corner_y = min(y_bot - 10, y1 + 2)
    c.create_text(max(8, x0 - off_x), top_corner_y, anchor="se", text="1", font=("Consolas", corner_fs, "bold"), fill="#1d4ed8")
    c.create_text(max(8, x0 - off_x), bot_corner_y, anchor="ne", text=f"{c1_end}/{c1_end + 1}", font=("Consolas", corner_fs, "bold"), fill="#475569")
    c.create_text(min(w - 8, x1 + off_x), bot_corner_y, anchor="nw", text=f"{c2_end}/{c2_end + 1}", font=("Consolas", corner_fs, "bold"), fill="#475569")
    c.create_text(min(w - 8, x1 + off_x), top_corner_y, anchor="sw", text=f"{c3_end}/{c4_end}", font=("Consolas", corner_fs, "bold"), fill="#475569")


def _draw_pmic_block(
    c: tk.Canvas,
    w: int,
    y_top: int,
    y_bot: int,
    entry: IcReferenceEntry,
    selected_pin: str,
    hit_rects: dict[str, tuple[int, int, int, int]],
) -> None:
    avail_h = max(60, y_bot - y_top)
    cx = w // 2
    cy = y_top + avail_h // 2

    lead_len = max(8, min(14, int(w * 0.03)))
    bw = max(68, min(168, int(w * 0.28)))
    bh = max(54, min(142, int(avail_h * 0.80)))
    x0, y0, x1, y1 = cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2

    c.create_rectangle(x0, y0, x1, y1, fill="#1e293b", outline="#0f172a", width=2)
    part_fs = 10 if bw >= 120 else (8 if bw >= 86 else 7)
    pkg_fs = 7 if bw >= 104 else 6
    pn_id = c.create_text(
        cx,
        cy - (10 if bh >= 74 else 0),
        width=max(48, bw - 10),
        justify="center",
        text=entry.part_number,
        font=("Consolas", part_fs, "bold"),
        fill="#f8fafc",
    )
    if bh >= 70:
        pb = c.bbox(pn_id)
        pkg_y = (pb[3] + 4) if pb else (cy + 8)
        avail_pkg_h = (y1 - 4) - pkg_y
        if avail_pkg_h >= 12:
            pkg_str = entry.package if avail_pkg_h >= 24 else _fit_single_line(entry.package, bw - 10, pkg_fs)
            c.create_text(
                cx,
                pkg_y,
                anchor="n",
                width=max(48, bw - 10),
                justify="center",
                text=pkg_str,
                font=("Segoe UI", pkg_fs),
                fill="#cbd5e1",
            )

    left_pins = [p for p in entry.pins if p.pin_type in ("ctrl", "gnd") or "VIN" in p.pin.upper()]
    right_pins = [p for p in entry.pins if p not in left_pins]
    if not left_pins and len(right_pins) > 1:
        mid = len(right_pins) // 2
        left_pins, right_pins = right_pins[:mid], right_pins[mid:]

    left_max_w = max(44, min(156, (x0 - lead_len) - 6))
    right_max_w = max(44, min(156, (w - 6) - (x1 + lead_len)))

    for side, group, pill_w in (("L", left_pins, left_max_w), ("R", right_pins, right_max_w)):
        if not group:
            continue
        k = len(group)
        step = min(34.0, avail_h / max(1, k))
        pill_h = max(13, min(24, int(step * 0.80)))
        start_y = cy - ((k - 1) * step) / 2.0
        pill_fs = 8 if (pill_w >= 96 and pill_h >= 19) else (7 if (pill_w >= 68 and pill_h >= 16) else 6)

        for idx, p in enumerate(group):
            py = int(start_y + idx * step)
            bg, fg = PIN_TYPE_COLORS.get(p.pin_type, ("#cbd5e1", "#0f172a"))
            is_sel = (p.pin == selected_pin)
            out_c = "#facc15" if is_sel else "#334155"
            out_w = 3 if is_sel else 1
            half_h = pill_h // 2
            if side == "L":
                bx1 = x0 - lead_len
                bx0 = max(6, bx1 - pill_w)
                c.create_line(bx1, py, x0, py, fill="#475569", width=2)
            else:
                bx0 = x1 + lead_len
                bx1 = min(w - 6, bx0 + pill_w)
                c.create_line(x1, py, bx0, py, fill="#475569", width=2)
            by0, by1 = py - half_h, py + half_h
            c.create_rectangle(bx0, by0, bx1, by1, fill=bg, outline=out_c, width=out_w)
            inner_w = max(24, (bx1 - bx0) - 6)
            lbl_text = _fit_single_line(p.pin, inner_w, pill_fs)
            c.create_text((bx0 + bx1) // 2, py, text=lbl_text, font=("Consolas", pill_fs, "bold"), fill=fg)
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
    win.geometry("760x600")
    win.minsize(420, 380)
    topmost_var = tk.BooleanVar(value=True)
    win.attributes("-topmost", True)

    top = ttk.Frame(win, padding=(10, 8, 10, 4))
    top.pack(fill="x")

    def _toggle_topmost():
        win.attributes("-topmost", bool(topmost_var.get()))

    top_btns: list[tk.Widget] = []
    chk_top = ttk.Checkbutton(top, text="Always on Top", variable=topmost_var, command=_toggle_topmost)
    chk_top.pack(side="right", padx=(8, 0))
    top_btns.append(chk_top)
    if on_send_to_dmm is not None and entry.pins:
        btn_dmm = ttk.Button(
            top,
            text="Send to DMM Tab ->",
            command=lambda e=entry: on_send_to_dmm(e),
        )
        btn_dmm.pack(side="right", padx=(6, 0))
        top_btns.append(btn_dmm)
    if attachment_path and Path(attachment_path).exists():
        btn_att = ttk.Button(
            top,
            text="Open Attached File",
            command=lambda p=attachment_path: os.startfile(p),  # type: ignore[attr-defined]
        )
        btn_att.pack(side="right")
        top_btns.append(btn_att)

    title_lbl = ttk.Label(
        top,
        text=f"{entry.part_number}  —  {entry.title}",
        font=("Segoe UI", 10, "bold"),
        justify="left",
        anchor="w",
    )
    title_lbl.pack(side="left", fill="x", expand=True)
    _bind_frame_wraplength(top, title_lbl, top_btns, extra_pad=24, min_wrap=120)

    # Resizable vertical split so diagram auto-scales cleanly as user resizes pop-out
    v_paned = ttk.PanedWindow(win, orient="vertical")
    v_paned.pack(fill="both", expand=True, padx=10, pady=(2, 8))

    canvas_wrap = ttk.Frame(v_paned)
    v_paned.add(canvas_wrap, weight=3)

    # Compact Zoom & Pan toolbar for inspecting pins/capacitors closely in Pop-Out view
    zoom_bar = ttk.Frame(canvas_wrap)
    zoom_bar.pack(fill="x", pady=(0, 3))
    zoom_state: dict[str, float] = {"zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0}
    zoom_lbl_var = tk.StringVar(value="100%")

    canvas = tk.Canvas(
        canvas_wrap,
        width=1,
        height=230,
        bg="#f8fafc",
        highlightthickness=1,
        highlightbackground="#cbd5e1",
    )
    canvas.pack(fill="both", expand=True, pady=(0, 4))

    selected_state = {"pin": entry.pins[0].pin if entry.pins else "", "rects": {}}
    drag_state: dict[str, object] = {"down": False, "moved": False, "x": 0, "y": 0}

    def _redraw(_e=None):
        zoom_lbl_var.set(f"{int(round(zoom_state['zoom'] * 100))}%")
        selected_state["rects"] = draw_ic_package_diagram(
            canvas,
            entry,
            selected_pin=selected_state["pin"],
            zoom=zoom_state["zoom"],
            pan_x=zoom_state["pan_x"],
            pan_y=zoom_state["pan_y"],
        )

    def _apply_zoom(factor: float, anchor_x: float | None = None, anchor_y: float | None = None) -> None:
        old_z = zoom_state["zoom"]
        new_z = max(1.0, min(8.0, old_z * factor))
        if abs(new_z - old_z) < 1e-4:
            return
        if new_z <= 1.01:
            zoom_state["zoom"] = 1.0
            zoom_state["pan_x"] = 0.0
            zoom_state["pan_y"] = 0.0
        else:
            ratio = new_z / old_z
            cw = max(180, canvas.winfo_width())
            ch = max(140, canvas.winfo_height())
            cx = cw / 2.0
            cy = ch / 2.0
            ax = cx if anchor_x is None else anchor_x
            ay = cy if anchor_y is None else anchor_y
            zoom_state["pan_x"] = (ax - cx) * (1.0 - ratio) + zoom_state["pan_x"] * ratio
            zoom_state["pan_y"] = (ay - cy) * (1.0 - ratio) + zoom_state["pan_y"] * ratio
            zoom_state["zoom"] = new_z
        _redraw()

    def _zoom_in(_e=None) -> None:
        _apply_zoom(1.25)

    def _zoom_out(_e=None) -> None:
        _apply_zoom(1.0 / 1.25)

    def _zoom_fit(_e=None) -> None:
        zoom_state["zoom"] = 1.0
        zoom_state["pan_x"] = 0.0
        zoom_state["pan_y"] = 0.0
        _redraw()

    ttk.Label(zoom_bar, text="Zoom:", font=("Segoe UI", 8, "bold")).pack(side="left")
    ttk.Button(zoom_bar, text="−", width=3, command=_zoom_out).pack(side="left", padx=(4, 2))
    ttk.Label(zoom_bar, textvariable=zoom_lbl_var, width=5, anchor="center", font=("Consolas", 8, "bold")).pack(side="left")
    ttk.Button(zoom_bar, text="+", width=3, command=_zoom_in).pack(side="left", padx=(2, 4))
    ttk.Button(zoom_bar, text="Fit", width=4, command=_zoom_fit).pack(side="left")
    ttk.Label(
        zoom_bar,
        text="Scroll to zoom · Drag to pan · Click pin to highlight",
        foreground="#64748b",
        font=("Segoe UI", 8),
    ).pack(side="right")

    canvas.bind("<Configure>", _redraw)

    # Rails & faults quick strip
    info_wrap = ttk.Frame(v_paned)
    v_paned.add(info_wrap, weight=1)
    info_txt = scrolledtext.ScrolledText(
        info_wrap, height=5, font=("Consolas", 8), wrap="word", bg="#f8f9fa"
    )
    info_txt.pack(fill="both", expand=True, pady=(0, 4))
    lines = [f"Package: {entry.package}  |  Replacements: {entry.replacements}"]
    if entry.power_rails:
        lines.append("Power Rails: " + "  ;  ".join(entry.power_rails))
    if entry.common_faults:
        lines.append("Common Faults:")
        lines.extend(f"  • {f}" for f in entry.common_faults)
    info_txt.insert("1.0", "\n".join(lines))
    info_txt.configure(state="disabled")

    # Pinout table
    tw = ttk.Frame(v_paned)
    v_paned.add(tw, weight=3)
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

    def _on_canvas_press(event):
        drag_state["down"] = True
        drag_state["moved"] = False
        drag_state["x"] = event.x
        drag_state["y"] = event.y

    def _on_canvas_drag(event):
        if not drag_state["down"] or zoom_state["zoom"] <= 1.01:
            return
        dx = event.x - int(drag_state["x"])
        dy = event.y - int(drag_state["y"])
        if not drag_state["moved"] and (abs(dx) >= 4 or abs(dy) >= 4):
            drag_state["moved"] = True
            canvas.configure(cursor="fleur")
        if drag_state["moved"]:
            drag_state["x"] = event.x
            drag_state["y"] = event.y
            zoom_state["pan_x"] += dx
            zoom_state["pan_y"] += dy
            _redraw()

    def _on_canvas_release(event):
        was_drag = bool(drag_state["moved"])
        drag_state["down"] = False
        drag_state["moved"] = False
        canvas.configure(cursor="")
        if was_drag:
            return
        for pid, (x0, y0, x1, y1) in selected_state["rects"].items():
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                selected_state["pin"] = pid
                for idx, p in enumerate(entry.pins):
                    if p.pin == pid and tree.exists(str(idx)):
                        tree.selection_set(str(idx))
                        tree.see(str(idx))
                _redraw()
                return

    def _on_canvas_wheel(event):
        delta = getattr(event, "delta", 0)
        if delta > 0:
            _apply_zoom(1.20, anchor_x=float(event.x), anchor_y=float(event.y))
        elif delta < 0:
            _apply_zoom(1.0 / 1.20, anchor_x=float(event.x), anchor_y=float(event.y))

    tree.bind("<<TreeviewSelect>>", _on_sel)
    canvas.bind("<ButtonPress-1>", _on_canvas_press)
    canvas.bind("<B1-Motion>", _on_canvas_drag)
    canvas.bind("<ButtonRelease-1>", _on_canvas_release)
    canvas.bind("<MouseWheel>", _on_canvas_wheel)
    win.bind("<KeyPress-plus>", _zoom_in)
    win.bind("<KeyPress-equal>", _zoom_in)
    win.bind("<KeyPress-minus>", _zoom_out)
    win.bind("<KeyPress-0>", _zoom_fit)
    win.bind("<Escape>", lambda _e: win.destroy())
    win.after(40, _redraw)

    # Expose zoom controls for programmatic inspection/testing
    win.zoom_state = zoom_state  # type: ignore[attr-defined]
    win.zoom_in = _zoom_in  # type: ignore[attr-defined]
    win.zoom_out = _zoom_out  # type: ignore[attr-defined]
    win.zoom_fit = _zoom_fit  # type: ignore[attr-defined]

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

        btn_help = self._make_help_button(
            h1,
            "ic_ref",
            "IC / Datasheet Reference Help (Pop-Out, Attachments & DMM Handoff)",
        )
        btn_help.pack(side="right", padx=(6, 0))

        btn_pop = tk.Button(
            h1,
            text="Pop Out Window",
            font=("Segoe UI", 9, "bold"),
            bg="#1a73e8",
            fg="white",
            command=self.pop_out_current,
        )
        btn_pop.pack(side="right", padx=(6, 0))

        btn_dmm = tk.Button(
            h1,
            text="Send to DMM Tab ->",
            font=("Segoe UI", 9, "bold"),
            bg="#0f766e",
            fg="white",
            command=self._send_current_to_dmm,
        )
        btn_dmm.pack(side="right", padx=(6, 0))

        header_lbl = ttk.Label(
            h1,
            textvariable=self.header_title_var,
            font=("Segoe UI", 10, "bold"),
            justify="left",
            anchor="w",
        )
        header_lbl.pack(side="left", fill="x", expand=True)
        _bind_frame_wraplength(h1, header_lbl, [btn_help, btn_pop, btn_dmm], extra_pad=22, min_wrap=120)

        h2 = ttk.Frame(hdr)
        h2.pack(fill="x")
        btn_att = ttk.Button(h2, text="Attach Local PDF / Pinout Image...", command=self._attach_local_file)
        btn_att.pack(side="left", padx=(0, 6))
        self.btn_open_attach = ttk.Button(
            h2, text="Open Attached File", command=self._open_attached_file, state="disabled"
        )
        self.btn_open_attach.pack(side="left", padx=(0, 8))
        btn_web = ttk.Button(h2, text="Search / Web Datasheet", command=self._open_web_datasheet)
        btn_web.pack(side="left", padx=(0, 10))
        attach_lbl = ttk.Label(
            h2,
            textvariable=self.attach_label_var,
            font=("Consolas", 8),
            foreground="#4b5563",
            justify="left",
            anchor="w",
        )
        attach_lbl.pack(side="left", fill="x", expand=True)
        _bind_frame_wraplength(h2, attach_lbl, [btn_att, self.btn_open_attach, btn_web], extra_pad=24, min_wrap=80)

        # Visual Package Diagram + Bench Summary Split (resizable horizontal sash)
        mid = ttk.PanedWindow(right, orient="vertical")
        mid.pack(fill="both", expand=True)

        top_box = ttk.PanedWindow(mid, orient="horizontal")
        mid.add(top_box, weight=2)

        diag_frame = ttk.LabelFrame(top_box, text="Visual Package / Block Diagram (Click Pin)", padding=6)
        top_box.add(diag_frame, weight=3)
        self.canvas = tk.Canvas(
            diag_frame,
            width=1,
            height=220,
            bg="#f8fafc",
            highlightthickness=1,
            highlightbackground="#cbd5e1",
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._redraw_diagram())
        self.canvas.bind("<Button-1>", self._on_canvas_click)

        notes_frame = ttk.LabelFrame(top_box, text="Power Rails, Common Faults & Replacements", padding=6)
        top_box.add(notes_frame, weight=2)
        self.summary_box = scrolledtext.ScrolledText(
            notes_frame, width=1, height=11, font=("Consolas", 9), state="disabled", wrap="word", bg="#f8f9fa"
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
