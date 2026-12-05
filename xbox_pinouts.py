"""Visual Raspberry Pi Pico / Pico 2 & Xbox POST (I2C / SMBUS) wiring diagrams."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

# Unified bench wire color key (matches ACE / XboxResearch standard photo):
COLOR_DAT = "#f97316"   # Orange -> I2C DAT (SDA) -> Pico Pin 1 (GP0)
COLOR_CLK = "#eab308"   # Yellow -> I2C CLK (SCL) -> Pico Pin 2 (GP1)
COLOR_GND = "#111827"   # Black  -> GND           -> Pico Pin 3 (GND)
COLOR_PAD = "#cbd5e1"   # Silver -> Unused SMD pad


def build_xbox_pinout_notebook(parent: tk.Misc) -> ttk.Notebook:
    """Build reusable 4-tab Xbox + Pico / Pico 2 visual pinout notebook (embeddable or popup)."""
    nb = ttk.Notebook(parent)
    nb.pack(fill="both", expand=True)

    tab_pico = ttk.Frame(nb, padding=8)
    tab_series_s = ttk.Frame(nb, padding=8)
    tab_series_x = ttk.Frame(nb, padding=8)
    tab_one = ttk.Frame(nb, padding=8)

    nb.add(tab_pico, text="  Raspberry Pi Pico / Pico 2  ")
    nb.add(tab_series_s, text="  Xbox Series S (J404 DEBUG SMBUS)  ")
    nb.add(tab_series_x, text="  Xbox Series X (J8 I2C)  ")
    nb.add(tab_one, text="  Xbox One OG / S / X (J403)  ")

    _draw_pico2_tab(tab_pico)
    _draw_series_s_tab(tab_series_s)
    _draw_series_x_tab(tab_series_x)
    _draw_xbox_one_tab(tab_one)
    return nb


def _draw_legend(c: tk.Canvas, x: int = 12, y: int = 14) -> None:
    items = [
        ("I2C DAT (SDA) -> GP0 (Pin 1)", COLOR_DAT, "#ffffff"),
        ("I2C CLK (SCL) -> GP1 (Pin 2)", COLOR_CLK, "#111827"),
        ("GND -> Pin 3", COLOR_GND, "#ffffff"),
    ]
    cx = x
    for lbl, bg, fg in items:
        w = max(92, len(lbl) * 6 + 18)
        c.create_rectangle(cx, y - 9, cx + w, y + 9, fill=bg, outline="#334155")
        c.create_text(cx + w // 2, y, text=lbl, font=("Consolas", 8, "bold"), fill=fg)
        cx += w + 8


def _draw_pico2_tab(parent: ttk.Frame) -> None:
    ttk.Label(
        parent,
        text="Raspberry Pi Pico / Pico 2 (RP2350) — PicoDurangoPOST Wiring (3 Wires Only)",
        font=("Segoe UI", 10, "bold"),
    ).pack(anchor="w", pady=(0, 6))

    c = tk.Canvas(parent, width=680, height=235, bg="#f8fafc", highlightthickness=1, highlightbackground="#cbd5e1")
    c.pack(fill="x", pady=(0, 6))

    _draw_legend(c, 12, 16)

    # PCB outline (USB on left, Pins 1..20 along top edge left-to-right)
    c.create_rectangle(145, 42, 545, 198, fill="#15803d", outline="#14532d", width=2)
    c.create_rectangle(122, 94, 156, 146, fill="#94a3b8", outline="#475569", width=2)
    c.create_text(139, 120, text="USB", font=("Consolas", 8, "bold"), fill="#0f172a")
    c.create_rectangle(305, 92, 383, 148, fill="#1e293b", outline="#64748b", width=2)
    c.create_text(344, 113, text="RP2350", font=("Consolas", 9, "bold"), fill="#f8fafc")
    c.create_text(344, 129, text="Pico / 2", font=("Segoe UI", 8), fill="#cbd5e1")
    c.create_rectangle(210, 94, 256, 122, fill="#f8fafc", outline="#334155", width=2)
    c.create_text(233, 108, text="BOOTSEL", font=("Segoe UI", 7, "bold"), fill="#0f172a")

    for i in range(20):
        px = 170 + i * 18
        py = 56
        fill = "#fde047"
        if i == 0:
            fill = COLOR_DAT   # Pin 1 GP0 = I2C DAT (Orange)
        elif i == 1:
            fill = COLOR_CLK   # Pin 2 GP1 = I2C CLK (Yellow)
        elif i == 2:
            fill = COLOR_GND   # Pin 3 GND = Ground  (Black)
        c.create_oval(px - 5, py - 5, px + 5, py + 5, fill=fill, outline="#ffffff", width=1)
        c.create_oval(px - 5, 184 - 5, px + 5, 184 + 5, fill="#fde047", outline="#ffffff", width=1)

    c.create_line(170, 50, 170, 34, 138, 34, fill=COLOR_DAT, width=2)
    c.create_text(12, 54, anchor="w", text="Pin 1 (GP0)\nI2C DAT (SDA)", font=("Consolas", 8, "bold"), fill="#c2410c")
    c.create_line(110, 56, 164, 56, fill=COLOR_DAT, width=2)

    c.create_line(188, 62, 188, 82, 558, 82, fill=COLOR_CLK, width=2)
    c.create_text(562, 82, anchor="w", text="Pin 2 (GP1) -> I2C CLK", font=("Consolas", 8, "bold"), fill="#a16207")

    c.create_line(206, 62, 206, 158, 558, 158, fill=COLOR_GND, width=2)
    c.create_text(562, 158, anchor="w", text="Pin 3 -> GND", font=("Consolas", 8, "bold"), fill="#111827")

    c.create_text(
        345,
        218,
        text="Hold BOOTSEL while plugging into PC to flash PicoDurangoPOST (*_pico2.uf2). Normal run = USB COM @ 115200 baud.",
        font=("Segoe UI", 8, "bold"),
        fill="#334155",
    )

    notes = (
        "• I2C Slave Emulation: PicoDurangoPOST emulates a MAX6958 7-segment display at I2C address 0x38.\n"
        "• Logic Level: Pico / Pico 2 GPIOs are 3.3V native — do NOT connect 5V or 12V console rails to any Pico pin.\n"
        "• Safety: Always unplug Xbox AC power before soldering/desoldering I2C DAT, I2C CLK, and GND wires."
    )
    ttk.Label(parent, text=notes, justify="left", font=("Segoe UI", 9)).pack(anchor="w")


def _draw_2x2_series_smd(
    c: tk.Canvas,
    board_title: str,
    silk_top: str,
    silk_ref: str,
    loc_label: str,
    box_x: int,
    box_y: int,
) -> None:
    """Shared accurate 2x2 SMD pad renderer for Series S (J404 DEBUG SMBUS) & Series X (J8 I2C)."""
    _draw_legend(c, 12, 16)

    # Left: Mini PCB locator map
    c.create_rectangle(18, 42, 212, 188, fill="#166534", outline="#b45309", width=3)
    c.create_text(115, 58, text=board_title, font=("Segoe UI", 8, "bold"), fill="#f8fafc")
    c.create_rectangle(42, 74, 118, 148, fill="#14532d", outline="#86efac", width=1)
    c.create_text(80, 111, text="APU / Back", font=("Segoe UI", 7), fill="#bbf7d0")
    # Highlighted red locator box on board edge
    c.create_rectangle(box_x, box_y, box_x + 34, box_y + 20, outline="#ef4444", width=3)
    c.create_line(box_x + 34, box_y + 10, 268, 112, fill="#ef4444", width=2, dash=(4, 2))
    c.create_text(115, 204, text=loc_label, font=("Segoe UI", 8, "bold"), fill="#334155")

    # Right: Zoomed-in 2x2 SMD Pad Cluster (matches exact PCB orientation!)
    c.create_rectangle(268, 40, 520, 190, fill="#0f3d2e", outline="#ef4444", width=2)
    c.create_text(394, 56, text=silk_top, font=("Consolas", 10, "bold"), fill="#e2e8f0")
    c.create_text(286, 152, anchor="w", text=silk_ref, font=("Consolas", 8, "bold"), fill="#94a3b8")

    # 4 rectangular horizontal SMD pads:
    # Pad 1 (Top-Left)     = YELLOW  I2C CLK (SCL)
    # Pad 2 (Top-Right)    = BLACK   GND
    # Pad 3 (Bottom-Left)  = ORANGE  I2C DAT (SDA)
    # Pad 4 (Bottom-Right) = SILVER  Unconnected (NC — DO NOT CONNECT)
    pads = [
        ("1", 342, 96, COLOR_CLK, "#111827", "1"),
        ("2", 442, 96, COLOR_GND, "#ffffff", "2"),
        ("3", 342, 144, COLOR_DAT, "#ffffff", "3"),
        ("4", 442, 144, COLOR_PAD, "#334155", "4 (NC)"),
    ]
    for _pid, px, py, fill, fg, lbl in pads:
        c.create_rectangle(px - 32, py - 12, px + 32, py + 12, fill=fill, outline="#ffffff", width=2)
        c.create_text(px, py, text=lbl, font=("Consolas", 9, "bold"), fill=fg)

    # Clear right-side callouts
    c.create_text(534, 68, anchor="w", text="Pad 1 (Top-Left):", font=("Consolas", 8, "bold"), fill="#a16207")
    c.create_text(534, 82, anchor="w", text="  I2C CLK -> Pico GP1 (Pin 2)", font=("Consolas", 8), fill="#0f172a")

    c.create_text(534, 106, anchor="w", text="Pad 2 (Top-Right):", font=("Consolas", 8, "bold"), fill="#111827")
    c.create_text(534, 120, anchor="w", text="  GND -> Pico GND (Pin 3)", font=("Consolas", 8), fill="#0f172a")

    c.create_text(534, 144, anchor="w", text="Pad 3 (Bottom-Left):", font=("Consolas", 8, "bold"), fill="#c2410c")
    c.create_text(534, 158, anchor="w", text="  I2C DAT -> Pico GP0 (Pin 1)", font=("Consolas", 8), fill="#0f172a")

    c.create_text(534, 180, anchor="w", text="Pad 4 (Bottom-Right): LEAVE OPEN", font=("Consolas", 8, "bold"), fill="#64748b")


def _draw_series_s_tab(parent: ttk.Frame) -> None:
    ttk.Label(
        parent,
        text="Xbox Series S — 4-Pad (2×2) SMD 'DEBUG SMBUS' Header (J404)",
        font=("Segoe UI", 10, "bold"),
    ).pack(anchor="w", pady=(0, 6))

    c = tk.Canvas(parent, width=710, height=220, bg="#f8fafc", highlightthickness=1, highlightbackground="#cbd5e1")
    c.pack(fill="x", pady=(0, 6))

    _draw_2x2_series_smd(
        c,
        board_title="XBOX SERIES S (Back)",
        silk_top="DEBUG SMBUS  (J404)",
        silk_ref="J404",
        loc_label="Bottom-right edge of Series S PCB",
        box_x=148,
        box_y=164,
    )

    notes = (
        "• Location: Bottom-right copper border on the back of the Xbox Series S motherboard, labeled 'DEBUG SMBUS' (J404).\n"
        "• Orientation: With silkscreen 'DEBUG SMBUS' above the 4 pads — Pad 1 (Top-Left) = CLK, Pad 2 (Top-Right) = GND, Pad 3 (Bottom-Left) = DAT.\n"
        "• Pad 4 (Bottom-Right): Do NOT connect. Verify Pad 2 has continuity to ground shield with a multimeter before soldering."
    )
    ttk.Label(parent, text=notes, justify="left", font=("Segoe UI", 9)).pack(anchor="w")


def _draw_series_x_tab(parent: ttk.Frame) -> None:
    ttk.Label(
        parent,
        text="Xbox Series X — 4-Pad (2×2) SMD 'I2C' Header (J8 on Southbridge PCB)",
        font=("Segoe UI", 10, "bold"),
    ).pack(anchor="w", pady=(0, 6))

    c = tk.Canvas(parent, width=710, height=220, bg="#f8fafc", highlightthickness=1, highlightbackground="#cbd5e1")
    c.pack(fill="x", pady=(0, 6))

    _draw_2x2_series_smd(
        c,
        board_title="XBOX SERIES X (SB PCB)",
        silk_top="J8   I2C",
        silk_ref="J8",
        loc_label="Lower edge of Series X Southbridge PCB",
        box_x=96,
        box_y=162,
    )

    notes = (
        "• Location: Lower edge of the Xbox Series X Southbridge board (labeled 'J8' / 'I2C'), right beside the hatched test area.\n"
        "• Same 2×2 Pad Layout as Series S: Pad 1 (Top-Left) = I2C CLK (Yellow -> GP1), Pad 2 (Top-Right) = GND (Black -> Pin 3), Pad 3 (Bottom-Left) = I2C DAT (Orange -> GP0).\n"
        "• Pad 4 (Bottom-Right): Leave unconnected. Always unplug AC power before soldering wires."
    )
    ttk.Label(parent, text=notes, justify="left", font=("Segoe UI", 9)).pack(anchor="w")


def _draw_xbox_one_tab(parent: ttk.Frame) -> None:
    ttk.Label(
        parent,
        text="Xbox One OG / One S / One X — 26-Pin SMD Header J403 / FT32 (Pins 12, 25 & 26)",
        font=("Segoe UI", 10, "bold"),
    ).pack(anchor="w", pady=(0, 6))

    c = tk.Canvas(parent, width=710, height=220, bg="#f8fafc", highlightthickness=1, highlightbackground="#cbd5e1")
    c.pack(fill="x", pady=(0, 6))

    _draw_legend(c, 12, 16)

    # Full 2x13 (26-pin) J403 header matching the actual PCB photo!
    # Top row = even pins 2..26 (left to right): Pin 12 (idx 5) = GND (Black), Pin 26 (idx 12) = I2C DAT (Orange)
    # Bottom row = odd pins 1..25 (left to right): Pin 25 (idx 12) = I2C CLK (Yellow)
    hx0, hy0, hx1, hy1 = 70, 56, 640, 166
    c.create_rectangle(hx0, hy0, hx1, hy1, fill="#14532d", outline="#0f172a", width=2)
    c.create_text(hx0 + 14, hy0 - 10, anchor="w", text="J403  (Pin 2 Top-Left  --->  Pin 26 Top-Right)", font=("Consolas", 8, "bold"), fill="#334155")

    # Alignment holes on left and right of J403
    c.create_oval(hx0 + 10, 105, hx0 + 22, 117, fill="#f8fafc", outline="#94a3b8", width=1)
    c.create_oval(hx1 - 22, 105, hx1 - 10, 117, fill="#f8fafc", outline="#94a3b8", width=1)

    start_x = hx0 + 46
    step_x = 40
    for idx in range(13):
        px = start_x + idx * step_x
        top_pin = (idx + 1) * 2        # 2, 4, ..., 12, ..., 26
        bot_pin = idx * 2 + 1          # 1, 3, ..., 11, ..., 25

        # Top row pad (vertical SMD pad)
        if top_pin == 12:
            t_fill, t_fg = COLOR_GND, "#ffffff"
        elif top_pin == 26:
            t_fill, t_fg = COLOR_DAT, "#ffffff"
        else:
            t_fill, t_fg = COLOR_PAD, "#0f172a"
        c.create_rectangle(px - 10, 70, px + 10, 102, fill=t_fill, outline="#ffffff", width=1)
        c.create_text(px, 86, text=str(top_pin), font=("Consolas", 7, "bold"), fill=t_fg)

        # Bottom row pad
        if bot_pin == 25:
            b_fill, b_fg = COLOR_CLK, "#111827"
        else:
            b_fill, b_fg = COLOR_PAD, "#0f172a"
        c.create_rectangle(px - 10, 120, px + 10, 152, fill=b_fill, outline="#ffffff", width=1)
        c.create_text(px, 136, text=str(bot_pin), font=("Consolas", 7, "bold"), fill=b_fg)

    # Callout labels below J403
    pin12_x = start_x + 5 * step_x
    pin26_x = start_x + 12 * step_x
    c.create_line(pin12_x, 70, pin12_x, 42, fill=COLOR_GND, width=2)
    c.create_text(pin12_x, 36, text="Pin 12 = GND (or board shield)", font=("Consolas", 8, "bold"), fill="#111827")

    c.create_line(pin26_x, 70, pin26_x, 42, fill=COLOR_DAT, width=2)
    c.create_text(pin26_x - 24, 36, text="Pin 26 = I2C DAT (GP0)", font=("Consolas", 8, "bold"), fill="#c2410c")

    c.create_line(pin26_x, 152, pin26_x, 184, fill=COLOR_CLK, width=2)
    c.create_text(pin26_x - 36, 198, text="Pin 25 (Bottom-Right) = I2C CLK (GP1)", font=("Consolas", 8, "bold"), fill="#a16207")

    notes = (
        "• Xbox One OG, One S, and One X share the same 26-pin SMD J403 / FT32 debug pad strip.\n"
        "• Far-right pair: Top-Right Pin 26 = I2C DAT (Orange -> Pico GP0), Bottom-Right Pin 25 = I2C CLK (Yellow -> Pico GP1).\n"
        "• Ground: Pin 12 (6th pad from left on top row) or any nearby board ground plane / RF shield."
    )
    ttk.Label(parent, text=notes, justify="left", font=("Segoe UI", 9)).pack(anchor="w")


_XBOX_PINOUT_WIN: tk.Toplevel | None = None


def open_xbox_pinout_window(parent: tk.Misc) -> tk.Toplevel:
    """Open (or focus) the Xbox + Pico / Pico 2 wiring & pinout popup window."""
    global _XBOX_PINOUT_WIN
    if _XBOX_PINOUT_WIN is not None:
        try:
            if _XBOX_PINOUT_WIN.winfo_exists():
                _XBOX_PINOUT_WIN.lift()
                _XBOX_PINOUT_WIN.focus_force()
                return _XBOX_PINOUT_WIN
        except tk.TclError:
            pass
    win = tk.Toplevel(parent)
    win.title("Xbox & Raspberry Pi Pico / Pico 2 — POST I2C Wiring & Pinouts")
    win.geometry("780x490")
    win.minsize(730, 440)
    wrap = ttk.Frame(win, padding=10)
    wrap.pack(fill="both", expand=True)
    build_xbox_pinout_notebook(wrap)
    ttk.Button(win, text="Close", width=12, command=win.destroy).pack(anchor="e", padx=10, pady=(0, 10))
    win.bind("<Escape>", lambda _e: win.destroy())
    _XBOX_PINOUT_WIN = win
    return win
