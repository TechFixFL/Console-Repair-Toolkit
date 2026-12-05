"""PS5 Per-Revision Standby / Power-On Voltage Rails, Fuses, DCPS Hints & Local Photo Pin-Map Storage."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bench_dmm_core import DiagnosticChartTemplate, TestPointSpec

REPAIR_WIKI_PS5_URL = "https://repair.wiki/w/PlayStation_5"
REPAIR_WIKI_SLIM_URL = "https://repair.wiki/w/PlayStation_5_Slim"
RETROSIX_PS5_URL = "https://retrosix.wiki/wiki/standby-power-checks-ps5"
PSDEVWIKI_PS5_URL = "https://www.psdevwiki.com/ps5/Hardware"


@dataclass(frozen=True)
class BoardRailSpec:
    point_id: str
    signal: str
    state: str            # "standby", "power_on", "fuse"
    mode: str             # "VOLT_DC", "CONT", "DIOD"
    expected_label: str
    min_val: float | None
    max_val: float | None
    location_hint: str
    fault_hint: str


@dataclass(frozen=True)
class Ps5BoardRevisionSpec:
    rev_id: str
    title: str
    models: str
    board_notes: str
    dcps_hints: tuple[str, ...]
    points: tuple[BoardRailSpec, ...]


def _common_ps5_points(
    rev_label: str,
    stby_5v_loc: str,
    stby_3v3_loc: str,
    stby_2v0_loc: str,
    stby_1v8_loc: str,
    ssd_note: str,
    extra_points: list[BoardRailSpec] | None = None,
) -> tuple[BoardRailSpec, ...]:
    pts: list[BoardRailSpec] = [
        # --- STANDBY RAILS (AC Plugged In, Before Pressing Power) ---
        BoardRailSpec(
            "12V_MAIN",
            "+12V Main / Standby Input",
            "standby",
            "VOLT_DC",
            "11.5–12.5 V (STBY)",
            11.4,
            12.6,
            "PSU connector prongs & row of large SMD filter caps along bottom 12V edge",
            "Missing 12V = dead PSU; shorted 12V = shorted DrMOS/buck MOSFET or large ceramic cap",
        ),
        BoardRailSpec(
            "5V_STBY",
            "+5V Standby Rail",
            "standby",
            "VOLT_DC",
            "4.80–5.25 V (STBY)",
            4.75,
            5.25,
            stby_5v_loc,
            "Check F7002, 5V standby buck IC, and rear USB VBUS shorts",
        ),
        BoardRailSpec(
            "3V3_STBY",
            "+3.3V Standby Rail (NOR / SB / Wi-Fi)",
            "standby",
            "VOLT_DC",
            "3.15–3.45 V (STBY)",
            3.15,
            3.45,
            stby_3v3_loc,
            "Classic no-beep fault: check 3.3V buck coil, F7001/F7003, Wi-Fi/BT IC, Southbridge, or NOR",
        ),
        BoardRailSpec(
            "2V0_STBY",
            "+2.0V Standby Rail",
            "standby",
            "VOLT_DC",
            "1.90–2.10 V (STBY)",
            1.88,
            2.12,
            stby_2v0_loc,
            "~35 mA DCPS standby spike often indicates a short on the 1.9V / 2.0V rail",
        ),
        BoardRailSpec(
            "1V8_STBY",
            "+1.8V Standby Rail (Southbridge / USB)",
            "standby",
            "VOLT_DC",
            "1.70–1.90 V (STBY)",
            1.68,
            1.92,
            stby_1v8_loc,
            "Check 1.8V standby regulator, Southbridge decoupling caps, and UART/USB area",
        ),
        BoardRailSpec(
            "0V9_HDMI_SB",
            "+0.9V HDMI Standby (MN864739 Pin 24)",
            "standby",
            "VOLT_DC",
            "0.85–0.98 V (STBY)",
            0.84,
            1.00,
            "Decoupling cap beside HDMI encoder (MN864739 Pin 24 / VDD09STB)",
            "Missing/shorted 0.9V HDMI standby rail = failed HDMI encoder or 0.9V LDO",
        ),
        # --- POWER-ON / SWITCHED RAILS (After Pressing Power Button) ---
        BoardRailSpec(
            "1V1_PWRON",
            "+1.1V Power-On Switched Rail",
            "power_on",
            "VOLT_DC",
            "0V STBY -> 1.05–1.18 V (ON)",
            1.02,
            1.18,
            "Southbridge / PMIC switched 1.1V inductor (pulses immediately on beep)",
            "Stays 0V after beep = Dialog PMIC (DA9081/etc.) fault, missing enable, or Southbridge failure",
        ),
        BoardRailSpec(
            "1V8_MAIN",
            "+1.8V Main Switched Rail",
            "power_on",
            "VOLT_DC",
            "1.72–1.88 V (ON)",
            1.70,
            1.90,
            "Main 1.8V buck inductor (active after power button press)",
            "Shorted 1.8V main rail causes instant beep-and-off (check UART 8080xxxx / 8081xxxx)",
        ),
        BoardRailSpec(
            "1V35_GDDR6",
            "+1.35V GDDR6 Memory Rail",
            "power_on",
            "VOLT_DC",
            "1.28–1.42 V (ON)",
            1.25,
            1.45,
            "GDDR6 memory VRM inductor(s) surrounding APU",
            "Short/missing 1.35V triggers BLOD or UART GDDR6 errors (808011xx / 80810001)",
        ),
        BoardRailSpec(
            "APU_CORE",
            "APU Core VRM Coils (Multi-Phase)",
            "power_on",
            "VOLT_DC",
            "0.75–1.15 V (ON)",
            0.65,
            1.25,
            "Large multi-phase VRM chokes around APU (very low ohms to GND is normal!)",
            "Missing APU core = VRM controller, shorted DrMOS phase, or liquid-metal spill",
        ),
        BoardRailSpec(
            "SSD_PWR",
            "SSD Controller / NAND Rails (3.3V / 1.8V)",
            "power_on",
            "VOLT_DC",
            "3.15–3.45 V / 1.7–1.9 V (ON)",
            1.65,
            3.50,
            ssd_note,
            "175–225 mA DCPS draw or UART 8080002x/808940xx = check F7520 / F7501 & SSD controller caps",
        ),
        BoardRailSpec(
            "HDMI_5V",
            "+5V HDMI Port Pin 18 (Boost / '71' Diode)",
            "power_on",
            "VOLT_DC",
            "4.75–5.25 V (ON)",
            4.70,
            5.30,
            "HDMI port rear Pin 18 and adjacent '71' ESD/boost diode",
            "Missing 5V causes no TV signal even with clean white LED — inspect '71' diode & boost IC",
        ),
        # --- KEY SMD FUSES (UNPOWERED CONTINUITY / 0 OHM) ---
        BoardRailSpec(
            "F7001",
            "Fuse F7001 (Standby / Peripheral 5V–3.3V)",
            "fuse",
            "CONT",
            "<= 2.0 Ω (Continuity)",
            0.0,
            2.5,
            f"{rev_label}: Near 5V/3.3V standby & rear port cluster (verify silkscreen)",
            "Open fuse = check downstream rail for short before replacing fuse!",
        ),
        BoardRailSpec(
            "F7002",
            "Fuse F7002 (5V STBY / Wi-Fi-BT Feed)",
            "fuse",
            "CONT",
            "<= 2.0 Ω (Continuity)",
            0.0,
            2.5,
            f"{rev_label}: Near 5V standby regulator / Wi-Fi module power feed",
            "Frequently blows when Wi-Fi/BT IC or nearby ceramic cap shorts to GND",
        ),
        BoardRailSpec(
            "F7003",
            "Fuse F7003 (3.3V / Optical Drive / Sub-Rail)",
            "fuse",
            "CONT",
            "<= 2.0 Ω (Continuity)",
            0.0,
            2.5,
            f"{rev_label}: Near disc drive / 3.3V standby distribution area",
            "Open fuse kills disc drive detection or sub-rail power — clear downstream short first",
        ),
        BoardRailSpec(
            "F7501",
            "Fuse F7501 (SSD / Storage Power Path)",
            "fuse",
            "CONT",
            "<= 2.0 Ω (Continuity)",
            0.0,
            2.5,
            f"{rev_label}: Adjacent to internal SSD NAND / controller power rail",
            "Blown F7501 = check SSD PMIC & tantalum/ceramic caps around NAND",
        ),
        BoardRailSpec(
            "F7520",
            "Fuse F7520 (SSD Controller Sub-Rail)",
            "fuse",
            "CONT",
            "<= 2.0 Ω (Continuity)",
            0.0,
            2.5,
            f"{rev_label}: Near SSD controller / storage buck area",
            "Often associated with 175–225 mA standby/power short on SSD controller",
        ),
        BoardRailSpec(
            "F3501",
            "Fuse F3501 (12V / Aux Protection Fuse)",
            "fuse",
            "CONT",
            "<= 2.0 Ω (Continuity)",
            0.0,
            2.5,
            f"{rev_label}: Aux / fan / peripheral protection fuse",
            "Check continuity with console UNPOWERED; trace downstream short if open",
        ),
        BoardRailSpec(
            "F5401",
            "Fuse F5401 (USB / Aux Protection Fuse 1)",
            "fuse",
            "CONT",
            "<= 2.0 Ω (Continuity)",
            0.0,
            2.5,
            f"{rev_label}: Upper SMD fuse beside F5401 silkscreen & copper mounting hole",
            "Blown after damaged USB port pins short VBUS to ground",
        ),
        BoardRailSpec(
            "F5402",
            "Fuse F5402 (USB / Aux Protection Fuse 2)",
            "fuse",
            "CONT",
            "<= 2.0 Ω (Continuity)",
            0.0,
            2.5,
            f"{rev_label}: Lower SMD fuse right above F5402 silkscreen & mounting hole",
            "Blown after damaged USB / peripheral short to ground",
        ),
    ]
    if extra_points:
        pts.extend(extra_points)
    return tuple(pts)


COMMON_DCPS_HINTS = (
    "Healthy 12V DCPS Standby: Brief ~320 mA startup pulse -> drops to ~7 mA resting standby.",
    "0.000 A (No Pulse): Open 12V input, bad PSU, blown primary fuse, or dead 5V/3.3V standby buck.",
    "Stuck ~7 mA (No Beep on Power): Check Dialog PMIC, 25 MHz / 32 kHz clocks, Southbridge, & NOR SPI comms.",
    "~35 mA Resting Draw: Suspect shorted 1.9V / 2.0V standby rail.",
    "175–225 mA Resting Draw: Suspect shorted SSD Controller / NAND rail or F7520 / F7501 circuit.",
)


def get_ps5_board_revisions() -> list[Ps5BoardRevisionSpec]:
    return [
        Ps5BoardRevisionSpec(
            rev_id="EDM-010",
            title="EDM-010 — PS5 Launch (CFI-10xx)",
            models="CFI-1000 / CFI-1015 / CFI-1016 (Disc & Digital)",
            board_notes=(
                "Original full-size PS5 PCB with Dialog DA9081 PMIC, CXD90061GG Southbridge, "
                "and Panasonic/Nuvoton MN864739 HDMI encoder. Extensive public diagrams available on Repair.wiki & RetroSix."
            ),
            dcps_hints=COMMON_DCPS_HINTS,
            points=_common_ps5_points(
                "EDM-010",
                stby_5v_loc="Top pin of primary 5V standby buck/FET near rear USB ports & F7002",
                stby_3v3_loc="3.3V standby buck inductor (bottom-left of rear USB area, near F7001/F7003)",
                stby_2v0_loc="2.0V standby inductor under Blu-ray FFC ribbon area toward fan side",
                stby_1v8_loc="Ceramic filter caps beside rear USB ports & CXD90061GG Southbridge",
                ssd_note="SSD controller (CXD90062/Custom) & 3x NAND packages on back side near F7501/F7520",
            ),
        ),
        Ps5BoardRevisionSpec(
            rev_id="EDM-020",
            title="EDM-020 — PS5 Rev 2 (CFI-11xx)",
            models="CFI-1100 / CFI-1115 / CFI-1116 (Disc & Digital)",
            board_notes=(
                "Second launch revision with revised heatsink & Wi-Fi/BT board area. Shares almost the same "
                "standby rail sequence, Dialog PMIC, and fuse layout as EDM-010 with minor component shifts."
            ),
            dcps_hints=COMMON_DCPS_HINTS,
            points=_common_ps5_points(
                "EDM-020",
                stby_5v_loc="5V standby regulator near rear USB ports & F7002 (similar to EDM-010)",
                stby_3v3_loc="3.3V standby buck inductor (bottom-left of rear USB cluster)",
                stby_2v0_loc="2.0V standby inductor near disc-drive FFC / fan side",
                stby_1v8_loc="Ceramic caps surrounding rear USB & Southbridge IC",
                ssd_note="Internal SSD controller & NAND caps near F7501 / F7520",
            ),
        ),
        Ps5BoardRevisionSpec(
            rev_id="EDM-030",
            title="EDM-030 / 031 / 032 / 033 — PS5 Rev 3 (CFI-12xx)",
            models="CFI-1200 / CFI-1215 / CFI-1216 (6 nm Oberon Plus)",
            board_notes=(
                "Significantly smaller motherboard with relocated CMOS battery (under heatsink), updated "
                "Southbridge, and condensed standby buck cluster. Some EDM-03x boards use Realtek RTD2175P HDMI IC."
            ),
            dcps_hints=COMMON_DCPS_HINTS,
            points=_common_ps5_points(
                "EDM-030",
                stby_5v_loc="Compact 5V standby buck near rear USB-A / Ethernet cluster & F7002",
                stby_3v3_loc="3.3V standby coil adjacent to Southbridge / NOR flash cluster",
                stby_2v0_loc="2.0V standby coil near fan/optical-drive ribbon corner",
                stby_1v8_loc="1.8V standby caps next to Southbridge & relocated UART header",
                ssd_note="Condensed SSD controller + 3-package NAND array along upper/rear edge",
            ),
        ),
        Ps5BoardRevisionSpec(
            rev_id="EDM-040",
            title="EDM-040 / 041 / 042 / 043 — PS5 Slim (CFI-20xx)",
            models="CFI-2000 / CFI-2015 / CFI-2016 (Slim Disc & Digital)",
            board_notes=(
                "PS5 Slim compact motherboard with snap-in detachable disc-drive header, 1 TB SSD layout, "
                "and 10-pad UART cluster (Mid 1=TX, Mid 2=RX, Bot 3=GND). Attach your own board photo for exact pin markers."
            ),
            dcps_hints=COMMON_DCPS_HINTS,
            points=_common_ps5_points(
                "EDM-040 (Slim)",
                stby_5v_loc="Slim 5V standby buck near rear USB ports & power input",
                stby_3v3_loc="Slim 3.3V standby inductor near Southbridge / NOR IC",
                stby_2v0_loc="Slim 2.0V standby regulator near fan / detachable disc-drive header",
                stby_1v8_loc="Slim 1.8V standby caps next to Southbridge & 10-pad UART cluster",
                ssd_note="Slim 1 TB internal SSD controller + NAND rails along storage edge",
            ),
        ),
        Ps5BoardRevisionSpec(
            rev_id="EDM-052",
            title="EDM-052 / 05x — PS5 Slim Late Revision",
            models="Late CFI-20xx / CFI-21xx Slim Revisions",
            board_notes=(
                "Updated Slim motherboard revision. Uses the same 10-pad UART cluster as EDM-040/VSM-010. "
                "Attach your bench board photo below to save custom pin callouts for this exact revision."
            ),
            dcps_hints=COMMON_DCPS_HINTS,
            points=_common_ps5_points(
                "EDM-052",
                stby_5v_loc="5V standby buck inductor near rear I/O & PSU connector",
                stby_3v3_loc="3.3V standby buck inductor feeding NOR / Southbridge / Wi-Fi",
                stby_2v0_loc="2.0V standby rail near fan / optical drive connector",
                stby_1v8_loc="1.8V standby caps beside Southbridge IC",
                ssd_note="Internal 1 TB SSD controller & NAND power decoupling caps",
            ),
        ),
        Ps5BoardRevisionSpec(
            rev_id="VSM-010",
            title="VSM-010 — PS5 Pro (CFI-70xx)",
            models="CFI-7000 / CFI-7019 / CFI-7021 (PS5 Pro 2 TB)",
            board_notes=(
                "PS5 Pro motherboard featuring higher-current multi-phase APU VRM, 2 TB internal SSD, "
                "extra 2 GB DDR5 OS memory alongside 16 GB GDDR6, and the same 10-pad UART cluster as EDM-040."
            ),
            dcps_hints=(
                "PS5 Pro Standby: Same core 12V -> 5V/3.3V/2.0V/1.8V standby progression as Slim before power-on.",
                "Higher peak power-on current draw (390W PSU) — use a 12V/5A+ bench supply if testing past standby.",
                "Extra 2 GB DDR5 OS RAM has its own dedicated low-voltage VRM rail (verify after power button press).",
                "UART Pinout: Identical 10-pad cluster to EDM-040 (Mid 1 = TX, Mid 2 = RX, Bot 3 = GND).",
            ),
            points=_common_ps5_points(
                "VSM-010 (Pro)",
                stby_5v_loc="Pro 5V standby buck near PSU input / rear I/O cluster",
                stby_3v3_loc="Pro 3.3V standby coil feeding NOR, Southbridge, & Wi-Fi 7 module",
                stby_2v0_loc="Pro 2.0V standby regulator near fan / detachable disc connector",
                stby_1v8_loc="Pro 1.8V standby caps adjacent to Southbridge & 10-pad UART",
                ssd_note="Pro 2 TB internal SSD controller + NAND rail caps",
                extra_points=[
                    BoardRailSpec(
                        "DDR5_1V1",
                        "+1.1V Dedicated DDR5 OS RAM Rail (Pro Only)",
                        "power_on",
                        "VOLT_DC",
                        "1.05–1.15 V (ON)",
                        1.02,
                        1.18,
                        "Dedicated 2 GB DDR5 package & local 1.1V buck inductor (PS5 Pro specific)",
                        "Missing/shorted 1.1V DDR5 rail prevents Horizon/Orbis OS boot on PS5 Pro",
                    )
                ],
            ),
        ),
    ]


def revision_rails_to_dmm_template(
    rev: Ps5BoardRevisionSpec,
    filter_state: str = "all",
    board_image_path: str = "",
    board_pins: dict[str, tuple[float, float]] | None = None,
) -> DiagnosticChartTemplate:
    """Convert a PS5 board revision's Standby/Power-On/Fuse points into a live Bench DMM chart."""
    pts: list[TestPointSpec] = []
    for p in rev.points:
        if filter_state != "all" and p.state != filter_state:
            continue
        pts.append(
            TestPointSpec(
                pin_id=p.point_id,
                signal=f"[{p.state.upper()}] {p.signal}",
                mode=p.mode,
                expected_type="range" if (p.min_val is not None or p.max_val is not None) else "any",
                min_val=p.min_val,
                max_val=p.max_val,
                fault_short=p.fault_hint,
                fault_open=p.fault_hint,
                notes=p.location_hint,
            )
        )
    if not pts:
        pts = [
            TestPointSpec(p.point_id, p.signal, p.mode, "range", p.min_val, p.max_val, notes=p.location_hint)
            for p in rev.points
        ]

    default_mode = "CONT" if filter_state == "fuse" else "VOLT_DC"
    suffix = {
        "all": "Standby + Power-On + Fuses",
        "standby": "Standby Rails (DC Volts)",
        "power_on": "Power-On Rails (DC Volts)",
        "fuse": "SMD Fuses (Continuity)",
    }.get(filter_state, "Rails")
    probe_note = (
        f"PS5 {rev.rev_id} ({suffix}): "
        "Fuses/Continuity = UNPOWERED. Standby DC Volts = AC plugged in (Black on GND, Red on test point). "
        "Power-On DC Volts = after pressing Power button."
    )
    return DiagnosticChartTemplate(
        template_id=f"ps5_board_{rev.rev_id.lower().replace('-', '_')}_{filter_state}",
        name=f"PS5 {rev.rev_id} — {suffix}",
        platform="PS5",
        default_mode=default_mode,
        visual_type="rails",
        probe_instructions=probe_note,
        points=pts,
        is_custom=False,
        board_image_path=board_image_path,
        board_pins=dict(board_pins) if board_pins else {},
    )


# =============================================================================
# LOCAL USER BOARD PHOTO & NORMALIZED PIN-MARKER PERSISTENCE (%LOCALAPPDATA%)
# =============================================================================
def get_board_maps_path() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(local_app) / "PS5_Repair_Toolkit" / "board_maps.json"


def _map_key(rev_id: str, side: str) -> str:
    return f"{rev_id.upper()}__{side.lower()}"


@dataclass
class BoardPhotoMapData:
    image_path: str = ""
    pins: dict[str, tuple[float, float]] = field(default_factory=dict)  # point_id -> (norm_x, norm_y)


def load_all_board_maps(store_path: Path | None = None) -> dict[str, BoardPhotoMapData]:
    p = store_path or get_board_maps_path()
    out: dict[str, BoardPhotoMapData] = {}
    if not p.exists():
        return out
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return out
        for k, v in raw.items():
            if not isinstance(v, dict):
                continue
            img = str(v.get("image_path") or "")
            pins_raw = v.get("pins") or {}
            pins: dict[str, tuple[float, float]] = {}
            if isinstance(pins_raw, dict):
                for pid, coord in pins_raw.items():
                    if isinstance(coord, (list, tuple)) and len(coord) == 2:
                        pins[str(pid)] = (float(coord[0]), float(coord[1]))
            out[str(k)] = BoardPhotoMapData(image_path=img, pins=pins)
    except Exception:
        return {}
    return out


def save_all_board_maps(maps: dict[str, BoardPhotoMapData], store_path: Path | None = None) -> Path:
    p = store_path or get_board_maps_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        k: {
            "image_path": v.image_path,
            "pins": {pid: [round(xy[0], 5), round(xy[1], 5)] for pid, xy in v.pins.items()},
        }
        for k, v in maps.items()
    }
    p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return p


def get_board_map_entry(
    maps: dict[str, BoardPhotoMapData],
    rev_id: str,
    side: str,
) -> BoardPhotoMapData:
    key = _map_key(rev_id, side)
    if key not in maps:
        maps[key] = BoardPhotoMapData()
    return maps[key]


# =============================================================================
# BUNDLED CC0 BOARD PHOTOS & VERIFIED STARTER PIN COORDINATES
# =============================================================================
BUNDLED_BOARD_PHOTOS: dict[tuple[str, str], str] = {
    ("EDM-010", "front"): "ps5_edm010_front.jpg",
    ("EDM-010", "back"): "ps5_edm010_back.jpg",
}

# Visually verified component-pad coordinates on the bundled 2400x2100 Wikimedia CC0 EDM-010 photos
# (Cross-checked pixel-by-pixel against RetroSix PS5 Standby Power Checks macro diagrams)
DEFAULT_BOARD_PINS: dict[tuple[str, str], dict[str, tuple[float, float]]] = {
    ("EDM-010", "front"): {
        "12V_MAIN": (0.104, 0.855),   # PSU 12V input prongs (bottom-left)
        "F7001": (0.200, 0.288),      # Exact black SMD fuse directly above F7001 silkscreen
        "F5401": (0.774, 0.220),      # Exact upper black SMD fuse beside F5401 silkscreen
        "F5402": (0.774, 0.250),      # Exact lower black SMD fuse above F5402 silkscreen
        "F7003": (0.707, 0.381),      # Exact vertical black SMD fuse beside F7003 silkscreen
        "F3501": (0.313, 0.735),      # Exact tiny SMD fuse/eFuse input beside 4x3 via block left of F3501
        "F7501": (0.196, 0.824),      # Exact tiny SMD fuse beside 3x3 via block left of F7501 / 2R2 SSD buck
    },
    ("EDM-010", "back"): {
        "12V_MAIN": (0.892, 0.525),   # Exact positive tab on row of 8 circular 220uF 12V Standby caps
        "5V_STBY": (0.445, 0.223),    # Exact 5V Input MLCC capacitor pad below-left of 3.3V SBV regulator
        "3V3_STBY": (0.456, 0.192),   # Exact 3.3V Standby gray inductor above SBV regulator
        "2V0_STBY": (0.276, 0.369),   # Exact 2V Standby gray inductor beside second SBV regulator (DVD/fan side)
        "1V8_STBY": (0.380, 0.166),   # Exact vertical 1.8V Standby MLCC capacitor below FFC footprint
        "1V1_PWRON": (0.358, 0.240),  # Exact vertical 1.1V Powered-On MLCC capacitor below via array
        "F7002": (0.459, 0.233),      # Exact tiny black SMD fuse directly above F7002 silkscreen
    },
}


def get_bundled_assets_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "assets" / "boards"


def get_bundled_board_photo(rev_id: str, side: str) -> Path | None:
    fname = BUNDLED_BOARD_PHOTOS.get((rev_id.upper(), side.lower()))
    if not fname:
        return None
    candidate = get_bundled_assets_dir() / fname
    return candidate if candidate.is_file() else None


def get_default_board_pins(rev_id: str, side: str) -> dict[str, tuple[float, float]]:
    return dict(DEFAULT_BOARD_PINS.get((rev_id.upper(), side.lower()), {}))
