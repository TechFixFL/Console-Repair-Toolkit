"""PS5 UART & SPI NOR Pinout Reference Popup Window (per board revision)."""

from __future__ import annotations

import tkinter as tk
import webbrowser
from tkinter import ttk


def open_uart_pinout_window(parent: tk.Misc) -> tk.Toplevel:
    """Open (or focus) the PS5 Board Revision UART & NOR Pinout Reference window."""
    existing = getattr(parent, "_pinout_window", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_force()
        return existing

    win = tk.Toplevel(parent)
    win.title("PS5 UART & SPI NOR Pinouts by Board Revision")
    win.geometry("880x690")
    win.minsize(780, 600)
    setattr(parent, "_pinout_window", win)

    # Top safety banner
    banner = tk.Frame(win, bg="#fef3c7", bd=1, relief="solid", padx=10, pady=7)
    banner.pack(fill="x", padx=10, pady=(10, 6))
    tk.Label(
        banner,
        text=(
            "SAFETY: 3.3V TTL LOGIC ONLY (Never 5V!)   |   Cross TX <-> RX (PS5 TX -> Adapter RX, PS5 RX -> Adapter TX)   |   "
            "Leave Adapter VCC Disconnected   |   Console on AC Standby (115200 8N1)"
        ),
        bg="#fef3c7",
        fg="#7c2d12",
        font=("Segoe UI", 9, "bold"),
        wraplength=830,
        justify="left",
    ).pack(anchor="w")

    nb = ttk.Notebook(win)
    nb.pack(fill="both", expand=True, padx=10, pady=(0, 8))

    tab_010 = ttk.Frame(nb)
    tab_030 = ttk.Frame(nb)
    tab_040 = ttk.Frame(nb)
    tab_052 = ttk.Frame(nb)
    tab_nor = ttk.Frame(nb)

    nb.add(tab_010, text="  EDM-010 / 020 (Launch)  ")
    nb.add(tab_030, text="  EDM-030 / 031 / 033  ")
    nb.add(tab_040, text="  EDM-040 / 041 / 044 (Slim)  ")
    nb.add(tab_052, text="  VSM-010 (Pro) / EDM-052  ")
    nb.add(tab_nor, text="  SOIC-8 NOR / CH341A  ")

    _build_edm010_tab(tab_010)
    _build_edm030_tab(tab_030)
    _build_edm040_tab(tab_040)
    _build_edm052_pro_tab(tab_052)
    _build_nor_wiring_tab(tab_nor)

    # Bottom footer with reference links & close button
    footer = ttk.Frame(win)
    footer.pack(fill="x", padx=10, pady=(0, 10))

    ttk.Label(footer, text="Always confirm TX (~3.3V idle in standby) & GND (continuity) with a multimeter before soldering.").pack(
        side="left"
    )
    ttk.Button(footer, text="Close", command=win.destroy).pack(side="right")

    return win


def _draw_pad(
    canvas: tk.Canvas,
    x: int,
    y: int,
    r: int,
    fill: str,
    outline: str,
    label: str = "",
    sublabel: str = "",
    text_color: str = "white",
) -> None:
    canvas.create_oval(x - r, y - r, x + r, y + r, fill=fill, outline=outline, width=2)
    if label:
        canvas.create_text(x, y, text=label, fill=text_color, font=("Segoe UI", 8, "bold"))
    if sublabel:
        canvas.create_text(x, y + r + 12, text=sublabel, fill="#e5e7eb", font=("Consolas", 8))


def _make_link(parent: tk.Misc, text: str, url: str) -> tk.Label:
    lbl = tk.Label(parent, text=text, fg="#1a73e8", cursor="hand2", font=("Segoe UI", 9, "underline"))
    lbl.bind("<Button-1>", lambda _e: webbrowser.open(url))
    return lbl


def _build_edm010_tab(parent: ttk.Frame) -> None:
    ttk.Label(
        parent,
        text="EDM-010 / EDM-020 (Launch PS5: CFI-10xx / CFI-11xx) — Pads JL5101–JL5110",
        font=("Segoe UI", 10, "bold"),
    ).pack(anchor="w", padx=10, pady=(10, 2))
    ttk.Label(
        parent,
        text="Location: Underside (Side B) of motherboard, directly below the metal shield can (black ribbon connector on left, white 3-pin connector on right).",
        wraplength=820,
    ).pack(anchor="w", padx=10, pady=(0, 8))

    canvas = tk.Canvas(parent, width=820, height=275, bg="#14532d", highlightthickness=1, highlightbackground="#052e16")
    canvas.pack(padx=10, pady=4)

    # Landmarks
    canvas.create_rectangle(190, 14, 630, 56, fill="#9ca3af", outline="#d1d5db", width=2)
    canvas.create_text(410, 35, text="METAL SHIELD CAN (above UART pads)", fill="#111827", font=("Segoe UI", 9, "bold"))

    canvas.create_rectangle(24, 95, 115, 225, fill="#1f2937", outline="#6b7280", width=2)
    canvas.create_text(70, 160, text="Black\nRibbon\nConn", fill="#d1d5db", font=("Segoe UI", 8, "bold"))

    canvas.create_rectangle(695, 95, 795, 225, fill="#f3f4f6", outline="#9ca3af", width=2)
    canvas.create_text(745, 160, text="White\n3-Pin\nConn", fill="#111827", font=("Segoe UI", 8, "bold"))

    # Pad matrix (right column top->bottom: GND / TX / RX)
    # Row 1: JL5106 (3.3V FC), JL5101 (3.3V STBY), JL5109 (GND)
    _draw_pad(canvas, 290, 100, 17, "#64748b", "#cbd5e1", "FC3V", "JL5106")
    _draw_pad(canvas, 420, 100, 19, "#eab308", "#fef08a", "3.3V!", "JL5101 (NO SHORT)", text_color="#111827")
    _draw_pad(canvas, 560, 100, 20, "#111827", "#f8fafc", "GND", "JL5109 -> GND")

    # Row 2: JL5102 (NC), JL5108 (FC TX), JL5110 (/SSB_RESET), JL5105 (PS5 TX)
    _draw_pad(canvas, 180, 165, 14, "#64748b", "#cbd5e1", "NC", "JL5102")
    _draw_pad(canvas, 290, 165, 17, "#64748b", "#cbd5e1", "FCTX", "JL5108")
    _draw_pad(canvas, 420, 165, 19, "#7c3aed", "#ddd6fe", "RST", "JL5110 (/SSB_RST)")
    _draw_pad(canvas, 560, 165, 20, "#dc2626", "#fecaca", "TX", "JL5105 -> Adp RX")

    # Row 3: JL5107 (FC RX), JL5103 (Strap), JL5104 (PS5 RX)
    _draw_pad(canvas, 290, 230, 17, "#64748b", "#cbd5e1", "FCRX", "JL5107")
    _draw_pad(canvas, 420, 230, 17, "#64748b", "#cbd5e1", "STRP", "JL5103")
    _draw_pad(canvas, 560, 230, 20, "#2563eb", "#bfdbfe", "RX", "JL5104 -> Adp TX")

    # Wiring table
    info = tk.Text(parent, height=9, font=("Consolas", 9), bg="#f8f9fa", relief="solid", bd=1)
    info.pack(fill="both", expand=True, padx=10, pady=(6, 10))
    info.insert(
        "1.0",
        "Right-hand column top-to-bottom = GND / TX / RX (verified from Sony CFI-1000/1100 schematics & CST):\n"
        "  • JL5109  (Top Right)     ->  USB-TTL GND   (Verify 0 ohm continuity to board ground)\n"
        "  • JL5105  (Middle Right)  ->  USB-TTL RX    (PS5 SSB_UART0_TX — idles ~3.3V in standby)\n"
        "  • JL5104  (Bottom Right)  ->  USB-TTL TX    (PS5 SSB_UART0_RX)\n\n"
        "Important Neighbor Pads:\n"
        "  • JL5101  (Left of GND)   = 3.3V_SS_PG1 standby rail! DO NOT bridge to JL5109 (GND).\n"
        "  • JL5110  (Left of TX)    = /SSB_RESET. Ground this pad ONLY if in-circuit NOR reads are unstable.\n"
        "  • JL5106–JL5108           = SSD Flash Controller UART (NOT the EMC error log).",
    )
    info.config(state="disabled")


def _build_edm030_tab(parent: ttk.Frame) -> None:
    ttk.Label(
        parent,
        text="EDM-030 / EDM-031 / EDM-033 (CFI-12xx Fat Revisions)",
        font=("Segoe UI", 10, "bold"),
    ).pack(anchor="w", padx=10, pady=(10, 2))
    ttk.Label(
        parent,
        text="Location: 2-row test pad cluster near the board edge, below a black connector, with fuse F5402 directly to the right.",
        wraplength=820,
    ).pack(anchor="w", padx=10, pady=(0, 8))

    canvas = tk.Canvas(parent, width=820, height=265, bg="#14532d", highlightthickness=1, highlightbackground="#052e16")
    canvas.pack(padx=10, pady=4)

    # Landmarks
    canvas.create_rectangle(170, 14, 590, 56, fill="#1f2937", outline="#6b7280", width=2)
    canvas.create_text(380, 35, text="BLACK CONNECTOR (above UART pad cluster)", fill="#e5e7eb", font=("Segoe UI", 9, "bold"))

    canvas.create_rectangle(645, 110, 775, 180, fill="#334155", outline="#cbd5e1", width=2)
    canvas.create_text(710, 145, text="Fuse F5402\n(landmark to right)", fill="#f8fafc", font=("Segoe UI", 9, "bold"))

    # Top row: GND, ·, TX, ·
    _draw_pad(canvas, 210, 115, 21, "#111827", "#f8fafc", "GND", "Row 1, Pad 1 -> GND")
    _draw_pad(canvas, 330, 115, 16, "#64748b", "#cbd5e1", "·", "Unused")
    _draw_pad(canvas, 450, 115, 21, "#dc2626", "#fecaca", "TX", "Row 1, Pad 3 -> Adp RX")
    _draw_pad(canvas, 565, 115, 16, "#64748b", "#cbd5e1", "·", "Unused")

    # Second row: ·, ·, RX, ·
    _draw_pad(canvas, 210, 200, 16, "#64748b", "#cbd5e1", "·", "Unused")
    _draw_pad(canvas, 330, 200, 16, "#64748b", "#cbd5e1", "·", "Unused")
    _draw_pad(canvas, 450, 200, 21, "#2563eb", "#bfdbfe", "RX", "Row 2, Pad 3 -> Adp TX")
    _draw_pad(canvas, 565, 200, 16, "#64748b", "#cbd5e1", "·", "Unused")

    info = tk.Text(parent, height=9, font=("Consolas", 9), bg="#f8f9fa", relief="solid", bd=1)
    info.pack(fill="both", expand=True, padx=10, pady=(6, 10))
    info.insert(
        "1.0",
        "EDM-030 / EDM-031 / EDM-033 UART Pad Mapping (verified against CST EDM_03x reference):\n"
        "  • Top Row, 1st Pad     ->  USB-TTL GND   (Confirm 0 ohm continuity to ground plane)\n"
        "  • Top Row, 3rd Pad     ->  USB-TTL RX    (PS5 TX — confirm ~3.3V idle in standby)\n"
        "  • Second Row, 3rd Pad  ->  USB-TTL TX    (PS5 RX — directly below PS5 TX)\n\n"
        "Tips:\n"
        "  • Fuse F5402 sits to the right of the cluster as your orientation landmark.\n"
        "  • If you get no response in Live UART Reader, try swapping TX/RX first and verify AC standby power.\n"
        "  • You can also ground your USB-TTL adapter to any large board ground pad or screw hole.",
    )
    info.config(state="disabled")


def _draw_edm040_pad_canvas(parent: ttk.Frame) -> None:
    canvas = tk.Canvas(parent, width=820, height=280, bg="#14532d", highlightthickness=1, highlightbackground="#052e16")
    canvas.pack(padx=10, pady=4)

    # Landmarks
    canvas.create_oval(580, 14, 795, 76, fill="#9ca3af", outline="#e5e7eb", width=2)
    canvas.create_text(688, 45, text="Metal Bracket +\nWi-Fi Cables (Blue/White)", fill="#111827", font=("Segoe UI", 8, "bold"))

    canvas.create_rectangle(140, 236, 680, 268, fill="#1f2937", outline="#6b7280", width=2)
    canvas.create_text(410, 252, text="LONG RIBBON CONNECTOR (below pad cluster)", fill="#e5e7eb", font=("Segoe UI", 8, "bold"))

    # Top row (2 pads, aligned with cols 2 & 3)
    _draw_pad(canvas, 330, 56, 15, "#64748b", "#cbd5e1", "·", "")
    _draw_pad(canvas, 455, 56, 15, "#64748b", "#cbd5e1", "·", "")

    # Middle row (4 pads): TX, RX, ·, ·
    _draw_pad(canvas, 205, 118, 20, "#dc2626", "#fecaca", "TX", "Mid 1 -> Adp RX")
    _draw_pad(canvas, 330, 118, 20, "#2563eb", "#bfdbfe", "RX", "Mid 2 -> Adp TX")
    _draw_pad(canvas, 455, 118, 15, "#64748b", "#cbd5e1", "·", "")
    _draw_pad(canvas, 575, 118, 15, "#64748b", "#cbd5e1", "·", "")

    # Bottom row (4 pads): ·, ·, GND, ·
    _draw_pad(canvas, 205, 188, 15, "#64748b", "#cbd5e1", "·", "")
    _draw_pad(canvas, 330, 188, 15, "#64748b", "#cbd5e1", "·", "")
    _draw_pad(canvas, 455, 188, 20, "#111827", "#f8fafc", "GND", "Bot 3 -> GND")
    _draw_pad(canvas, 575, 188, 15, "#64748b", "#cbd5e1", "·", "")


def _build_edm040_tab(parent: ttk.Frame) -> None:
    ttk.Label(
        parent,
        text="EDM-040 / EDM-041 / EDM-044 (PS5 Slim: CFI-20xx) — Also VSM-010 (PS5 Pro)",
        font=("Segoe UI", 10, "bold"),
    ).pack(anchor="w", padx=10, pady=(10, 2))
    ttk.Label(
        parent,
        text="Location: 10-pad cluster (2 / 4 / 4 rows) near curved fan cutout. Metal screw bracket & blue/white Wi-Fi cables above-right; long ribbon connector below.",
        wraplength=820,
    ).pack(anchor="w", padx=10, pady=(0, 8))

    _draw_edm040_pad_canvas(parent)

    info = tk.Text(parent, height=8, font=("Consolas", 9), bg="#f8f9fa", relief="solid", bd=1)
    info.pack(fill="both", expand=True, padx=10, pady=(6, 10))
    info.insert(
        "1.0",
        "PS5 Slim (EDM-040 / EDM-041 / EDM-044) & PS5 Pro (VSM-010) UART Pad Mapping:\n"
        "  • Middle Row, 1st Pad  ->  USB-TTL RX    (PS5 TX — confirm ~3.3V idle in standby)\n"
        "  • Middle Row, 2nd Pad  ->  USB-TTL TX    (PS5 RX — immediately right of PS5 TX)\n"
        "  • Bottom Row, 3rd Pad  ->  USB-TTL GND   (Or any nearby board ground / screw pad)\n\n"
        "Bench Notes:\n"
        "  • Pads are very small — use thin enameled magnet wire (30–34 AWG) and tape down strain relief.\n"
        "  • If TX/RX voltage drops sharply when connecting your adapter, stop and verify 3.3V logic level.",
    )
    info.config(state="disabled")


def _build_edm052_pro_tab(parent: ttk.Frame) -> None:
    ttk.Label(
        parent,
        text="VSM-010 (PS5 Pro: CFI-70xx — Same Layout as EDM-040) & Late Slim (EDM-050 / EDM-052)",
        font=("Segoe UI", 10, "bold"),
    ).pack(anchor="w", padx=10, pady=(10, 2))
    ttk.Label(
        parent,
        text="VSM-010 (PS5 Pro) uses the exact same 10-pad UART cluster layout as EDM-040 below (Middle 1 = TX, Middle 2 = RX, Bottom 3 = GND).",
        wraplength=820,
    ).pack(anchor="w", padx=10, pady=(0, 6))

    _draw_edm040_pad_canvas(parent)

    info = tk.Text(parent, height=7, font=("Consolas", 9), bg="#f8f9fa", relief="solid", bd=1, wrap="word")
    info.pack(fill="both", expand=True, padx=10, pady=(4, 6))
    info.insert(
        "1.0",
        "VSM-010 (PS5 Pro) Pad Mapping (Bench-Verified Same as EDM-040):\n"
        "  • Middle Row, 1st Pad  ->  USB-TTL RX    (PS5 TX — confirm ~3.3V idle in standby)\n"
        "  • Middle Row, 2nd Pad  ->  USB-TTL TX    (PS5 RX — immediately right of PS5 TX)\n"
        "  • Bottom Row, 3rd Pad  ->  USB-TTL GND   (Or any nearby board ground / screw pad)\n\n"
        "Late Slim (EDM-050 / EDM-052) & NOR Tip:\n"
        "  • Protocol is identical (3.3V TTL, 115200 8N1). Always verify TX (~3.3V idle) & GND with a multimeter.\n"
        "  • Check SOIC-8 NOR marking: W25Q16JV = 3.3V; W25Q16JW / 25U / GD25LQ = 1.8V (requires 1.8V adapter).",
    )
    info.config(state="disabled")

    links = ttk.LabelFrame(parent, text="Online High-Res Board Photos & Interactive UART Maps", padding=6)
    links.pack(fill="x", padx=10, pady=(0, 8))
    _make_link(links, "Forterfix Interactive PS5 UART Board Maps (EDM-010 through VSM-010)", "https://forterfix.com/tools/ps5-uart").pack(anchor="w", pady=1)
    _make_link(links, "Repair.wiki — PlayStation 5 Hardware & UART Guide", "https://repair.wiki/w/PlayStation_5").pack(anchor="w", pady=1)


def _build_nor_wiring_tab(parent: ttk.Frame) -> None:
    ttk.Label(
        parent,
        text="PS5 2 MB SPI NOR Flash (Winbond W25Q16JV SOIC-8) <-> CH341A Wiring",
        font=("Segoe UI", 10, "bold"),
    ).pack(anchor="w", padx=10, pady=(10, 2))
    ttk.Label(
        parent,
        text="All PS5 boards (EDM-010 through EDM-044) use a 3.3V SOIC-8 16 Mbit (2 MB) NOR chip next to the Southbridge (JEDEC ID: EF 40 15).",
        wraplength=820,
    ).pack(anchor="w", padx=10, pady=(0, 6))

    canvas = tk.Canvas(parent, width=820, height=230, bg="#1e293b", highlightthickness=1, highlightbackground="#0f172a")
    canvas.pack(padx=10, pady=4)

    # Draw SOIC-8 chip body
    x1, y1, x2, y2 = 250, 62, 570, 168
    canvas.create_rectangle(x1, y1, x2, y2, fill="#111827", outline="#94a3b8", width=2)
    canvas.create_text(410, 105, text="Winbond 25Q16JVNIM", fill="#f8fafc", font=("Consolas", 11, "bold"))
    canvas.create_text(410, 128, text="2 MB (3.3V)  |  JEDEC: EF 40 15", fill="#94a3b8", font=("Consolas", 9))
    # Pin 1 dot at bottom-left
    canvas.create_oval(x1 + 14, y2 - 26, x1 + 28, y2 - 12, fill="#e2e8f0", outline="#ffffff")

    # Bottom pins 1..4 (left to right)
    bot_pins = [
        (1, "/CS", "CH341 CS", "#f59e0b"),
        (2, "DO", "CH341 MISO", "#3b82f6"),
        (3, "/WP", "Pull-up 3.3V", "#64748b"),
        (4, "GND", "CH341 GND", "#111827"),
    ]
    for idx, (pnum, pname, target, col) in enumerate(bot_pins):
        px = 290 + idx * 80
        canvas.create_rectangle(px - 10, y2, px + 10, y2 + 18, fill="#cbd5e1", outline="#64748b")
        canvas.create_text(px, y2 - 12, text=f"{pnum}:{pname}", fill="#f8fafc", font=("Consolas", 8, "bold"))
        canvas.create_text(px, y2 + 34, text=target, fill="#fbbf24" if col != "#64748b" else "#94a3b8", font=("Segoe UI", 8, "bold"))

    # Top pins 8..5 (left to right -> pin 8 is top-left, pin 5 is top-right)
    top_pins = [
        (8, "VCC", "CH341 3.3V", "#ef4444"),
        (7, "/HOLD", "Pull-up 3.3V", "#64748b"),
        (6, "CLK", "CH341 CLK", "#10b981"),
        (5, "DI", "CH341 MOSI", "#a855f7"),
    ]
    for idx, (pnum, pname, target, col) in enumerate(top_pins):
        px = 290 + idx * 80
        canvas.create_rectangle(px - 10, y1 - 18, px + 10, y1, fill="#cbd5e1", outline="#64748b")
        canvas.create_text(px, y1 + 12, text=f"{pnum}:{pname}", fill="#f8fafc", font=("Consolas", 8, "bold"))
        canvas.create_text(px, y1 - 32, text=target, fill="#f87171" if pnum == 8 else "#e2e8f0", font=("Segoe UI", 8, "bold"))

    info = tk.Text(parent, height=10, font=("Consolas", 9), bg="#f8f9fa", relief="solid", bd=1)
    info.pack(fill="both", expand=True, padx=10, pady=(6, 10))
    info.insert(
        "1.0",
        "CH341A SPI Wiring Rules (Unplugged PS5 Board or Chip-Off SOP8 Adapter):\n"
        "  • Pin 1 (/CS)  <-> CH341A CS      |  Pin 8 (VCC)   <-> CH341A 3.3V (board UNPLUGGED only!)\n"
        "  • Pin 2 (DO)   <-> CH341A MISO    |  Pin 7 (/HOLD) <-> Pulled up on board (tie to 3.3V chip-off)\n"
        "  • Pin 3 (/WP)  <-> Pulled up      |  Pin 6 (CLK)   <-> CH341A CLK / SCK\n"
        "  • Pin 4 (GND)  <-> CH341A GND     |  Pin 5 (DI)    <-> CH341A MOSI\n\n"
        "Important Tips:\n"
        "  • Unlike UART, do NOT cross SPI lines: MISO goes to DO (pin 2), MOSI goes to DI (pin 5).\n"
        "  • CH341A jumper must be on pins 1-2 (SPI/EPP mode) — and use a 3.3V-modded CH341A.\n"
        "  • Always keep 'Double-Read & Compare' enabled on your first backup before erasing or writing!",
    )
    info.config(state="disabled")
