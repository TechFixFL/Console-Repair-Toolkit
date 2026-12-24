"""Xbox Per-Console Standby / Power-On Voltage Rails, Liquid-Damage Triage, DCPS Hints & Bundled CC0 Board Photos."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from bench_dmm_core import DiagnosticChartTemplate, TestPointSpec
from ps5_board_rails import (
    BoardRailSpec,
    get_bundled_assets_dir,
)

REPAIR_WIKI_SERIES_S_URL = "https://repair.wiki/w/Xbox_Series_S"
REPAIR_WIKI_SERIES_X_URL = "https://repair.wiki/w/Xbox_Series_X"
RETROSIX_SERIES_S_URL = "https://retrosix.wiki/wiki/xbox-series-s-initial-power-up"
WIKIMEDIA_XBOX_ONE_X_URL = "https://commons.wikimedia.org/wiki/File:XBOX_ONE_X_Motherboard_Front_and_Back.jpg"


@dataclass(frozen=True)
class XboxBoardRevisionSpec:
    rev_id: str
    title: str
    models: str
    board_notes: str
    dcps_hints: tuple[str, ...]
    points: tuple[BoardRailSpec, ...]


def get_xbox_board_revisions() -> list[XboxBoardRevisionSpec]:
    """Return Xbox board revision rail & diagnostic specs (Xbox Series S first for immediate bench triage)."""
    series_s_points = (
        # --- STANDBY RAILS (12V Applied, Before Pressing Power Button) ---
        BoardRailSpec(
            "12V_MAIN",
            "+12V Main Input (2-Pin PSU Block)",
            "standby",
            "VOLT_DC",
            "11.5–12.5 V (STBY)",
            11.4,
            12.6,
            "2-pin PSU connector & positive pad of nearest bulk electrolytic cap along 12V input edge",
            "Missing 12V = dead internal PSU; shorted 12V = blown MP86910 DrMOS, 12V MLCC, or U55 area. Check ohms BEFORE applying 12V!",
        ),
        BoardRailSpec(
            "V_5P0STBY",
            "+5.0V Standby Rail (QL=8E / QL=7F Buck)",
            "standby",
            "VOLT_DC",
            "4.80–5.25 V (STBY)",
            4.75,
            5.25,
            "5V buck IC (marked QL=8E J50 / QL=7F J20) & output inductor lower-left of 3.3V reg / near Southbridge",
            "First rail generated from 12V. Liquid damage under buck pins or shorted USB VBUS collapses 5V and blocks all downstream standby rails.",
        ),
        BoardRailSpec(
            "V_1P1STBY",
            "+1.1V Standby Rail (SB / SMC Core)",
            "standby",
            "VOLT_DC",
            "1.04–1.16 V (STBY)",
            1.02,
            1.18,
            "1.1V standby buck coil & decoupling caps beside Southbridge / SMC area",
            "Powered from 5V/3.3V chain; its Power-Good enables 1.8V_STBY -> 3.3V_STBY. Check coil ohms for dead short (MLCC or Southbridge).",
        ),
        BoardRailSpec(
            "V_1P8STBY",
            "+1.8V Standby Rail (U34 Buck / SB)",
            "standby",
            "VOLT_DC",
            "1.72–1.88 V (STBY)",
            1.68,
            1.92,
            "1.8V standby regulator (U34 area) & adjacent inductor/caps near Southbridge",
            "CLASSIC Series S no-power / liquid-damage fault: corroded U34 or shorted Southbridge kills 1.8V_STBY (which also disables 3.3V TPS56C215 EN!). Always check ohms before replacing U34.",
        ),
        BoardRailSpec(
            "V_3P3STBY",
            "+3.3V Standby Rail (TPS56C215 / U54)",
            "standby",
            "VOLT_DC",
            "3.15–3.45 V (STBY)",
            3.15,
            3.45,
            "TI TPS56C215 ('56C215 TI') near 12V input / SB: VIN=12V, EN=~1.8V (round pad left of IC), VOUT=3.3V on large coil to its right",
            "If sagging to ~1.0–1.2 V, regulator is in current-limit foldback from a partial short (liquid-damaged MLCC, front panel board, or Southbridge). If 0 V with no short, check 1.8V EN pad!",
        ),
        BoardRailSpec(
            "V_3P3_PWRBTN",
            "+3.3V Front Power / RF Board Supply",
            "standby",
            "VOLT_DC",
            "3.10–3.45 V (STBY)",
            3.05,
            3.48,
            "Front power-button / sync / RF board ribbon header & pull-up resistor",
            "Liquid spills often enter the front/top grille and corrode the power-button header, pulling 3.3V or PWR_BTN low. Disconnect Wi-Fi/RF boards during triage.",
        ),
        # --- POWER-ON / SWITCHED RAILS (After Pressing Power Button) ---
        BoardRailSpec(
            "V_5P0_SW",
            "+5.0V Switched (USB / HDMI 5V / Gate Drivers)",
            "power_on",
            "VOLT_DC",
            "4.80–5.25 V (ON)",
            4.75,
            5.25,
            "Switched 5V bus feeding rear/front USB VBUS, HDMI Pin 18 5V switch, and NCP81253 gate drivers",
            "Missing switched 5V prevents APU VRM gate drivers (NCP81253) from firing -> instant power-on then shutoff.",
        ),
        BoardRailSpec(
            "V_SSD_3P3",
            "+3.3V Internal M.2 2230 NVMe SSD Rail",
            "power_on",
            "VOLT_DC",
            "3.15–3.45 V (ON)",
            3.15,
            3.45,
            "M.2 2230 SSD connector 3.3V supply pins & adjacent filter capacitors",
            "Liquid under the NVMe shield or a shorted WD CH SN530 drags down 3.3V -> instant shutoff. Always test bare board with SSD removed first (expect chime + steady power/POST).",
        ),
        BoardRailSpec(
            "V_HDMI_3P3",
            "+3.3V HDMI 2.1 Redriver (NB7NQ621M)",
            "power_on",
            "VOLT_DC",
            "3.15–3.45 V (ON)",
            3.15,
            3.45,
            "Decoupling caps around onsemi NB7NQ621M directly behind rear HDMI port",
            "Liquid near rear I/O frequently shorts NB7NQ621M or rear ESD diode arrays (EGxxx), causing no video or pulling down 3.3V.",
        ),
        BoardRailSpec(
            "V_MEMIO",
            "+1.25–1.35V GDDR6 Memory I/O",
            "power_on",
            "VOLT_DC",
            "1.18–1.40 V (ON)",
            1.15,
            1.42,
            "GDDR6 power inductor (R47 / R15 coil) & bulk caps adjacent to GDDR6 memory banks",
            "Shorted GDDR6 decoupling cap or liquid under RAM balls triggers instant shutoff (POST 0xE0xx). Check diode mode to GND.",
        ),
        BoardRailSpec(
            "V_SOC",
            "+0.75–0.95V APU SoC Core Rail",
            "power_on",
            "VOLT_DC",
            "0.65–1.05 V (ON)",
            0.60,
            1.10,
            "APU SoC VRM choke (R15 inductor) next to APU",
            "Naturally low impedance (~3–15 Ω to GND), never dead 0.00 Ω. Missing V_SOC after power-on -> check PWM controller & DrMOS enable.",
        ),
        BoardRailSpec(
            "V_CPUCORE",
            "+0.70–1.15V APU CPU Core",
            "power_on",
            "VOLT_DC",
            "0.60–1.25 V (ON)",
            0.55,
            1.30,
            "CPU phase R15 power inductor(s) beside APU driven by MP86910 / NCP81253",
            "Check high-side MOSFETs for 12V-to-CPUCORE short BEFORE applying 12V (a shorted high-side FET sends 12V straight into the APU!).",
        ),
        BoardRailSpec(
            "V_GFXCORE",
            "+0.70–1.10V APU GPU Core (Multi-Phase)",
            "power_on",
            "VOLT_DC",
            "0.60–1.20 V (ON)",
            0.55,
            1.25,
            "Row of multi-phase R15 GPU VRM inductors & MP86910 DrMOS power stages along APU edge",
            "Very low normal resistance (~1–5 Ω). Check continuity between 12V_MAIN and V_GFXCORE (must be open/high-Z) to rule out shorted DrMOS.",
        ),
        # --- UNPOWERED SHORT / LIQUID-DAMAGE PROTECTION CHECKS ---
        BoardRailSpec(
            "CHK_12V_DIODE",
            "12V Input Short Check (Unpowered Diode)",
            "fuse",
            "DIOD",
            "0.350–0.650 V (DIOD)",
            0.32,
            0.80,
            "Unpowered: Red probe on GND, Black probe on 12V input cap (+) — check BEFORE plugging in PSU/DCPS!",
            "0.000 V = dead short on 12V rail (MP86910 DrMOS or 12V bulk cap). Inject MAX 1.0–1.5 V @ 2 A with thermal cam / IPA to find hot part.",
        ),
        BoardRailSpec(
            "CHK_3V3_DIODE",
            "3.3V STBY Coil Short Check (Unpowered)",
            "fuse",
            "DIOD",
            "0.300–0.550 V (DIOD)",
            0.25,
            0.65,
            "Unpowered: Red on GND, Black on TPS56C215 output inductor (to right of '56C215 TI' IC)",
            "<0.050 V = hard short on 3.3V_STBY. Inject MAX 1.0–3.0 V @ 1.5 A (NEVER >3.3V!) to locate shorted cap, Southbridge, or corroded reg.",
        ),
        BoardRailSpec(
            "CHK_1V8_DIODE",
            "1.8V STBY Coil Short Check (Unpowered)",
            "fuse",
            "DIOD",
            "0.250–0.500 V (DIOD)",
            0.20,
            0.60,
            "Unpowered: Red on GND, Black on U34 / 1.8V standby inductor near Southbridge",
            "<0.030 V = shorted 1.8V_STBY (frequently shorted Southbridge or liquid-bridged cap under U34). Inject MAX 1.0–1.5 V @ 1.5 A.",
        ),
        BoardRailSpec(
            "CHK_5V_DIODE",
            "5V STBY Coil Short Check (Unpowered)",
            "fuse",
            "DIOD",
            "0.300–0.600 V (DIOD)",
            0.25,
            0.70,
            "Unpowered: Red on GND, Black on 5V standby inductor (near QL=8E / QL=7F regulator)",
            "<0.050 V = shorted 5V rail (check USB ports, HDMI 5V switch, and decoupling caps around 5V buck).",
        ),
    )

    series_x_points = (
        BoardRailSpec(
            "12V_MAIN",
            "+12V Main Input (PSU -> Southbridge & Mainboard)",
            "standby",
            "VOLT_DC",
            "11.5–12.5 V (STBY)",
            11.4,
            12.6,
            "2-pin 12V PSU busbar & large input filter caps on Southbridge board + mainboard bridge",
            "Series X splits SB & APU onto two boards! Separate the boards to isolate whether a 12V short is on the Southbridge board or APU Mainboard.",
        ),
        BoardRailSpec(
            "V_5P0STBY",
            "+5.0V Standby Rail (SB Board)",
            "standby",
            "VOLT_DC",
            "4.80–5.25 V (STBY)",
            4.75,
            5.25,
            "5V standby buck inductor on the Southbridge PCB (near PSU input & USB/HDMI side)",
            "Missing 5V standby kills all downstream 3.3V/1.8V/1.1V rails. Check Southbridge board standalone with 12V DCPS.",
        ),
        BoardRailSpec(
            "V_1P1STBY",
            "+1.1V Standby Rail (SB Board)",
            "standby",
            "VOLT_DC",
            "1.04–1.16 V (STBY)",
            1.02,
            1.18,
            "1.1V standby inductor/caps adjacent to Southbridge IC",
            "Feeds Southbridge standby core & enables 1.8V_STBY.",
        ),
        BoardRailSpec(
            "V_1P8STBY",
            "+1.8V Standby Rail (SB Board — U34)",
            "standby",
            "VOLT_DC",
            "1.72–1.88 V (STBY)",
            1.68,
            1.92,
            "1.8V standby buck (U34 area) & coil beside Southbridge",
            "Very common Series X failure: shorted Southbridge burns out 1.8V buck regulator; check diode mode before replacing IC.",
        ),
        BoardRailSpec(
            "V_3P3STBY",
            "+3.3V Standby Rail (TPS56C215 — SB Board)",
            "standby",
            "VOLT_DC",
            "3.15–3.45 V (STBY)",
            3.15,
            3.45,
            "TPS56C215 buck coil on Southbridge board; powers SMC, Nexus/Power board, and board-to-board logic",
            "Check for sagging voltage (~1.1V = foldback short) or missing 1.8V enable.",
        ),
        BoardRailSpec(
            "V_SSD_3P3",
            "+3.3V Internal M.2 2230 NVMe SSD (SB Board)",
            "power_on",
            "VOLT_DC",
            "3.15–3.45 V (ON)",
            3.15,
            3.45,
            "M.2 2230 SSD connector on Southbridge board",
            "Faulty or missing SFBX boot partition on WD CH SN530 causes power-on -> immediate shutoff (check Pico 2 on J8 I2C).",
        ),
        BoardRailSpec(
            "V_HDMI_3P3",
            "+3.3V HDMI 2.1 Redriver (NB7NQ621M)",
            "power_on",
            "VOLT_DC",
            "3.15–3.45 V (ON)",
            3.15,
            3.45,
            "Caps around NB7NQ621M behind HDMI port on Southbridge board",
            "Shorted redriver or ESD diode causes no video / 640x480 / power rail drag.",
        ),
        BoardRailSpec(
            "V_MEMIO",
            "+1.25–1.35V GDDR6 Memory I/O (APU Board)",
            "power_on",
            "VOLT_DC",
            "1.18–1.40 V (ON)",
            1.15,
            1.42,
            "GDDR6 buck coils around 10x GDDR6 chips on APU Mainboard",
            "Check diode mode for shorted GDDR6 MLCCs.",
        ),
        BoardRailSpec(
            "V_SOC",
            "+0.75–0.95V APU SoC Rail (APU Board)",
            "power_on",
            "VOLT_DC",
            "0.65–1.05 V (ON)",
            0.60,
            1.10,
            "SoC VRM choke on APU Mainboard",
            "Missing V_SOC -> check inter-board connector pins & PWM controller.",
        ),
        BoardRailSpec(
            "V_CPUCORE",
            "+0.70–1.15V APU CPU Core (APU Board)",
            "power_on",
            "VOLT_DC",
            "0.60–1.25 V (ON)",
            0.55,
            1.30,
            "CPU VRM chokes beside APU",
            "Check 12V-to-CPU MOSFET isolation before power-up.",
        ),
        BoardRailSpec(
            "V_GFXCORE",
            "+0.70–1.10V APU GPU Core (APU Board)",
            "power_on",
            "VOLT_DC",
            "0.60–1.20 V (ON)",
            0.55,
            1.25,
            "Multi-phase GPU VRM chokes & DrMOS array along APU Mainboard",
            "Shorted high-side DrMOS pulls 12V straight to GND on APU board.",
        ),
        BoardRailSpec(
            "CHK_12V_DIODE",
            "12V Short Check — SB vs APU Board (Unpowered)",
            "fuse",
            "DIOD",
            "0.350–0.650 V (DIOD)",
            0.32,
            0.80,
            "Unpowered diode check on 12V pads with SB board & APU board separated",
            "Instantly proves which of the two stacked PCBs has the 12V short!",
        ),
        BoardRailSpec(
            "CHK_3V3_DIODE",
            "3.3V STBY Short Check (Unpowered)",
            "fuse",
            "DIOD",
            "0.300–0.550 V (DIOD)",
            0.25,
            0.65,
            "Unpowered diode check on TPS56C215 coil (SB board)",
            "<0.050 V = hard short on 3.3V_STBY.",
        ),
        BoardRailSpec(
            "CHK_1V8_DIODE",
            "1.8V STBY Short Check (Unpowered)",
            "fuse",
            "DIOD",
            "0.250–0.500 V (DIOD)",
            0.20,
            0.60,
            "Unpowered diode check on U34 1.8V coil (SB board)",
            "<0.030 V = shorted Southbridge or 1.8V MLCC.",
        ),
    )

    one_x_points = (
        BoardRailSpec(
            "12V_MAIN",
            "+12V Main Input (J13 PSU Header)",
            "standby",
            "VOLT_DC",
            "11.5–12.5 V (STBY)",
            11.4,
            12.6,
            "Front: J13 2-pin PSU header & red/blue 16V bulk electrolytic caps (center-right)",
            "Shorted 12V on One X is very commonly a blown APU DrMOS MOSFET or 12V MLCC.",
        ),
        BoardRailSpec(
            "V_5P0STBY",
            "+5.0V Standby Rail (L10 / DR124-2R2)",
            "standby",
            "VOLT_DC",
            "4.80–5.25 V (STBY)",
            4.75,
            5.25,
            "Front (lower-right): Large black DR124-2R2 inductor (L10) & V_5P0 test pad",
            "Feeds 3.3V/1.8V/1.1V standby regs, USB, and HDMI 5V boost.",
        ),
        BoardRailSpec(
            "V_3P3STBY",
            "+3.3V Standby Rail (TP10 / L11 DR124-1R5)",
            "standby",
            "VOLT_DC",
            "3.15–3.45 V (STBY)",
            3.15,
            3.45,
            "Front (lower-right): Silkscreened TP10 (V_3P3STBY) directly above DR124-1R5 inductor (L11)",
            "Missing 3.3V_STBY = dead U4B3/standby buck or shorted Southbridge/NAND/front RF board.",
        ),
        BoardRailSpec(
            "V_1P8STBY",
            "+1.8V Standby Rail (V_1P8STBY Pad)",
            "standby",
            "VOLT_DC",
            "1.72–1.88 V (STBY)",
            1.68,
            1.92,
            "Front (upper-right, left of barcode): Silkscreened V_1P8STBY test point & regulator U33/U34",
            "Required by Southbridge (Back side) & eMMC/NAND standby logic.",
        ),
        BoardRailSpec(
            "V_1P1STBY",
            "+1.1V Standby Rail (SB Standby Core)",
            "standby",
            "VOLT_DC",
            "1.04–1.16 V (STBY)",
            1.02,
            1.18,
            "Front (upper-right): V_1P1STBY regulator/pad near Southbridge via cluster",
            "Missing 1.1V_STBY stops standby sequencing before 1.8V/3.3V.",
        ),
        BoardRailSpec(
            "V_MEMIO",
            "+1.35V GDDR5 Memory I/O (TP4)",
            "power_on",
            "VOLT_DC",
            "1.28–1.42 V (ON)",
            1.25,
            1.45,
            "Front (bottom-left below GDDR5): Silkscreened TP4 (V_MEMIO) & R47 coil",
            "Check diode mode to GND for shorted GDDR5 bank.",
        ),
        BoardRailSpec(
            "V_MEMPHY",
            "+1.35V Memory PHY (TP14)",
            "power_on",
            "VOLT_DC",
            "1.28–1.42 V (ON)",
            1.25,
            1.45,
            "Front (bottom-left near speaker): Silkscreened TP14 (V_MEMPHY) & L17 R47 coil",
            "Powers APU memory PHY interface.",
        ),
        BoardRailSpec(
            "V_SOC1P8",
            "+1.8V APU SoC Rail (TP15)",
            "power_on",
            "VOLT_DC",
            "1.72–1.88 V (ON)",
            1.68,
            1.92,
            "Front (bottom-center below RAM): Silkscreened V_SOC1P8 / TP15 & R47 coil",
            "Must come up cleanly right after power button press.",
        ),
        BoardRailSpec(
            "V_CPUCORE",
            "+0.80–1.15V CPU Core (CPU PH)",
            "power_on",
            "VOLT_DC",
            "0.70–1.25 V (ON)",
            0.65,
            1.30,
            "Front (right of APU): Silkscreened CPU PH gray choke & R15 inductor",
            "Shorted DrMOS causes instant 1-sec shutoff (classic One X symptom).",
        ),
        BoardRailSpec(
            "V_GFXCORE",
            "+0.80–1.10V GPU Core (GFX PH1–PH4)",
            "power_on",
            "VOLT_DC",
            "0.70–1.20 V (ON)",
            0.65,
            1.25,
            "Front (right of APU): Row of 4 gray GFX PH1/PH2/PH3/PH4 inductors",
            "Check each phase DrMOS for 12V short; replace failed NCP/DrMOS stage.",
        ),
        BoardRailSpec(
            "V_HDMI_TDP",
            "+3.3V / +5V TDP158 HDMI Retimer",
            "power_on",
            "VOLT_DC",
            "3.15–3.45 V / 5.0 V",
            3.10,
            5.25,
            "Front (top-left behind HDMI OUT port): TI TDP158 retimer & ESD boost diode",
            "Classic One X 'Black Screen / E106 / No Signal' failure: check TDP158 VCC (3.3V) & Pin 18 5V boost.",
        ),
        BoardRailSpec(
            "CHK_12V_DIODE",
            "12V Input Short Check (Unpowered)",
            "fuse",
            "DIOD",
            "0.350–0.650 V (DIOD)",
            0.32,
            0.80,
            "Unpowered diode check across J13 12V pins / 16V bulk caps",
            "0.000 V = shorted VRM MOSFET or 12V ceramic cap.",
        ),
        BoardRailSpec(
            "CHK_STBY_COILS",
            "3.3V & 5V STBY Coils (L11 / L10 Unpowered)",
            "fuse",
            "DIOD",
            "0.300–0.600 V (DIOD)",
            0.25,
            0.70,
            "Unpowered diode check on L11 (DR124-1R5) & L10 (DR124-2R2)",
            "<0.050 V = hard short on standby rail.",
        ),
    )

    one_s_points = (
        BoardRailSpec(
            "12V_MAIN",
            "+12V Main Input (Internal PSU 2-Pin)",
            "standby",
            "VOLT_DC",
            "11.5–12.5 V (STBY)",
            11.4,
            12.6,
            "2-pin PSU connector & row of 16V bulk caps beside APU VRM",
            "Check MOSFETs Q9E1/Q9E2/Q9F1/Q9F2 (classic One S 12V short culprits!).",
        ),
        BoardRailSpec(
            "V_5P0STBY",
            "+5.0V Standby Rail (L5B1 / U5B1)",
            "standby",
            "VOLT_DC",
            "4.80–5.25 V (STBY)",
            4.75,
            5.25,
            "5V standby inductor L5B1 & regulator near Southbridge",
            "Feeds 3.3V/1.8V/1.1V standby chain and USB ports.",
        ),
        BoardRailSpec(
            "V_3P3STBY",
            "+3.3V Standby Rail (L5B2 / U5B2)",
            "standby",
            "VOLT_DC",
            "3.15–3.45 V (STBY)",
            3.15,
            3.45,
            "3.3V standby coil L5B2 & U4B3/U4B4/U4B5 logic area",
            "No chime / no power = check 3.3V_STBY short (often Southbridge, eMMC, or front RF board).",
        ),
        BoardRailSpec(
            "V_1P8STBY",
            "+1.8V Standby Rail (U4B4 / SB)",
            "standby",
            "VOLT_DC",
            "1.72–1.88 V (STBY)",
            1.68,
            1.92,
            "1.8V standby LDO/buck near Southbridge & J403 debug header",
            "Required by Southbridge SMC to register power button.",
        ),
        BoardRailSpec(
            "V_1P1STBY",
            "+1.1V Standby Rail (U4B5 / SB Core)",
            "standby",
            "VOLT_DC",
            "1.04–1.16 V (STBY)",
            1.02,
            1.18,
            "1.1V standby rail caps beside Southbridge",
            "Check for Southbridge internal short if <0.030 V diode mode.",
        ),
        BoardRailSpec(
            "V_MEMIO",
            "+1.5V DDR3 Memory Rail",
            "power_on",
            "VOLT_DC",
            "1.42–1.58 V (ON)",
            1.40,
            1.60,
            "DDR3 buck inductor beside RAM banks",
            "Powers DDR3 chips after power-on.",
        ),
        BoardRailSpec(
            "V_CPUCORE",
            "+0.85–1.15V APU CPU Core",
            "power_on",
            "VOLT_DC",
            "0.75–1.25 V (ON)",
            0.70,
            1.30,
            "CPU VRM inductors beside APU",
            "Check high-side/low-side MOSFET pairs for short.",
        ),
        BoardRailSpec(
            "V_GFXCORE",
            "+0.85–1.10V APU GPU Core",
            "power_on",
            "VOLT_DC",
            "0.75–1.20 V (ON)",
            0.70,
            1.25,
            "Multi-phase GPU VRM inductors beside APU",
            "Instant chime-and-off = check VRM MOSFETs & Pico 2 POST on J403.",
        ),
        BoardRailSpec(
            "V_HDMI_TDP",
            "+3.3V / +5V TDP158 HDMI Retimer",
            "power_on",
            "VOLT_DC",
            "3.15–3.45 V / 5.0 V",
            3.10,
            5.25,
            "TI TDP158 IC directly behind HDMI OUT port",
            "Classic One S black-screen culprit (see IC Reference tab for TDP158 pinout).",
        ),
        BoardRailSpec(
            "CHK_12V_DIODE",
            "12V Input Short Check (Unpowered)",
            "fuse",
            "DIOD",
            "0.350–0.650 V (DIOD)",
            0.32,
            0.80,
            "Unpowered diode check across 12V input caps",
            "0.000 V = blown VRM high-side MOSFET (Q9E1/Q9F1) or 12V cap.",
        ),
    )

    one_og_points = (
        BoardRailSpec(
            "5VSB_BRICK",
            "+5V Standby Input (External Power Brick)",
            "standby",
            "VOLT_DC",
            "4.80–5.25 V (STBY)",
            4.75,
            5.25,
            "Front (top-right): Rear external PSU barrel/2-pin input — brick outputs 5VSB in standby (orange LED)",
            "Xbox One OG external brick outputs ONLY 5VSB until SMC asserts PSU_ON (white brick LED = 12V active!).",
        ),
        BoardRailSpec(
            "12V_MAIN",
            "+12V Switched Main Rail (External Brick ON)",
            "power_on",
            "VOLT_DC",
            "11.5–12.5 V (ON)",
            11.4,
            12.6,
            "Front (top-right): Row of 6 purple/silver 16V bulk electrolytic caps below PSU socket",
            "0V in standby is NORMAL on OG Xbox One! Only appears after power button turns brick LED white. Dead short here trips brick to blinking orange/off.",
        ),
        BoardRailSpec(
            "V_3P3STBY",
            "+3.3V Standby Rail (U4B3 / Southbridge)",
            "standby",
            "VOLT_DC",
            "3.15–3.45 V (STBY)",
            3.15,
            3.45,
            "Front (left side near Southbridge): 3.3V standby buck coil & U4B3 area",
            "Generated from brick 5VSB; powers SMC & touch-panel front RF board.",
        ),
        BoardRailSpec(
            "V_1P8STBY",
            "+1.8V Standby Rail (Southbridge)",
            "standby",
            "VOLT_DC",
            "1.72–1.88 V (STBY)",
            1.68,
            1.92,
            "Front (left side near Southbridge): 1.8V standby regulator caps",
            "Missing 1.8V_STBY = dead chime / no response to touch power button.",
        ),
        BoardRailSpec(
            "V_1P1STBY",
            "+1.1V Standby Rail (Southbridge Core)",
            "standby",
            "VOLT_DC",
            "1.04–1.16 V (STBY)",
            1.02,
            1.18,
            "Front (left side near Southbridge): 1.1V standby caps beside X861949 Southbridge",
            "Short here usually means failed Southbridge or nearby MLCC.",
        ),
        BoardRailSpec(
            "V_MEMIO",
            "+1.5V DDR3 Memory Rail",
            "power_on",
            "VOLT_DC",
            "1.42–1.58 V (ON)",
            1.40,
            1.60,
            "Front (bottom-center): DDR3 buck coils near 16x SK Hynix DDR3 chips",
            "Active once 12V comes up.",
        ),
        BoardRailSpec(
            "V_CPUCORE",
            "+0.85–1.15V APU CPU Core",
            "power_on",
            "VOLT_DC",
            "0.75–1.25 V (ON)",
            0.70,
            1.30,
            "Front (right of APU): Upper gray/black VRM inductors",
            "Check VRM MOSFETs if brick trips immediately on chime.",
        ),
        BoardRailSpec(
            "V_GFXCORE",
            "+0.85–1.10V APU GPU Core",
            "power_on",
            "VOLT_DC",
            "0.75–1.20 V (ON)",
            0.70,
            1.25,
            "Front (right of APU): Row of 4 gray multi-phase GPU VRM inductors",
            "Check 12V-to-GFX high-side MOSFETs for short.",
        ),
        BoardRailSpec(
            "CHK_12V_DIODE",
            "12V Rail Short Check (Unpowered)",
            "fuse",
            "DIOD",
            "0.350–0.650 V (DIOD)",
            0.32,
            0.80,
            "Unpowered diode check across the 6 purple 16V caps (top-right)",
            "0.000 V = shorted VRM MOSFET or 12V cap (causes external brick OCP trip).",
        ),
    )

    return [
        XboxBoardRevisionSpec(
            rev_id="XBOX-SERIES-S",
            title="Xbox Series S (1883 / 1881 — Lockhart)",
            models="Model 1883 (512GB White) & Model 1881 (1TB Carbon Black / White)",
            board_notes=(
                "No-Power / Liquid-Damage Triage Order (Xbox Series S):\n"
                "  1. Strip to bare board (remove Wi-Fi/BT cards, SSD, fan & heatsink) — keep power-on board attached.\n"
                "  2. UNPOWERED first: check diode mode on 12V_MAIN, 5V_STBY, 3.3V_STBY (TPS56C215), 1.8V_STBY (U34), & 1.1V_STBY coils.\n"
                "  3. Clean liquid corrosion with 99% IPA under microscope — inspect TPS56C215, U34, QL=8E 5V reg, Southbridge perimeter, & M.2 SSD pins.\n"
                "  4. Verify strict standby enable chain: 12V -> 5V_STBY -> 1.1V_STBY -> 1.8V_STBY -> 3.3V_STBY (EN = ~1.8V left of TPS56C215).\n"
                "  5. Tip: No CC0 Wikimedia photo exists for Series S yet — snap an overhead photo of the board on your bench and click 'Attach Board Photo...'!"
            ),
            dcps_hints=(
                "12V DCPS Bench Injection (GND + positive pad of bulk cap next to 2-pin 12V connector, limit 4–5A):",
                "  • Healthy Cold Plug-In: Brief cap charge spark -> 3–4A (few sec) -> ~2.5A (brief boot/sleep init) -> settles to ~10 mA (0.01A) idle sleep (LED off).",
                "  • 0.00 A (Zero Draw): Dead internal PSU, open 12V input trace/corrosion, or dead 5V/3.3V primary buck VIN.",
                "  • Immediate OCP / >1 A at Plug-In (No Button Press): Hard short on 12V_MAIN (MP86910 DrMOS / 12V cap) or shorted 5V/3.3V buck. DROP DCPS to 1.0–1.5V @ 2A max + thermal cam/IPA!",
                "  • 50–300 mA Stuck Standby (No Chime): Classic liquid-damage partial short on 3.3V_STBY (sags to ~1.1V foldback) or 1.8V_STBY (U34 / shorted Southbridge).",
                "  • Chimes / Spikes then Off (1–2s): Shorted switched rail (V_SSD_3P3, V_MEMIO, V_GFXCORE) or corrupt SFBX SSD — connect Pico 2 to J404 (Sub-Tab 1)!",
            ),
            points=series_s_points,
        ),
        XboxBoardRevisionSpec(
            rev_id="XBOX-SERIES-X",
            title="Xbox Series X (1882 — Split SB + APU Boards)",
            models="Model 1882 (Disc & All-Digital 1TB / 2TB)",
            board_notes=(
                "Two-board sandwich architecture: Southbridge / I/O / Standby / M.2 SSD live on the Southbridge PCB, "
                "while the APU, 10x GDDR6, and multi-phase CPU/GPU VRMs live on the Mainboard PCB.\n"
                "Big bench advantage: separate the two boards and test 12V & standby rails on the Southbridge board alone to immediately isolate SB vs APU faults!"
            ),
            dcps_hints=(
                "12V DCPS Bench Signatures (Xbox Series X):",
                "  • Healthy Standby (Assembled): Brief initial init pulse -> settles to ~10–25 mA idle sleep with 5V / 3.3V / 1.8V / 1.1V STBY present on SB board.",
                "  • Immediate OCP on 12V: Separate SB & APU boards and re-check diode mode on both 12V buses (APU board DrMOS vs SB board buck).",
                "  • Repeated U34 Burnout / 1.8V_STBY Short: Check resistance to GND on 1.8V_STBY before fitting a new U34 — shorted Southbridge is a known killer.",
                "  • Powers On -> Immediate Shutoff: Connect Pico 2 to J8 I2C (Sub-Tab 1) and test SSD SFBX integrity (Sub-Tab 5).",
            ),
            points=series_x_points,
        ),
        XboxBoardRevisionSpec(
            rev_id="XBOX-ONE-X",
            title="Xbox One X (1787 — Scorpio) [CC0 Photo]",
            models="Model 1787 (Project Scorpio & Retail 1TB)",
            board_notes=(
                "Bundled CC0 Wikimedia Commons Front & Back photos included! "
                "Microsoft silkscreened major test pads directly on the Front PCB: TP10 (V_3P3STBY above L11), "
                "L10 (5V STBY), V_1P8STBY (upper-right), TP4 (V_MEMIO), TP14 (V_MEMPHY), and TP15 (V_SOC1P8).\n"
                "Top bench culprits: shorted APU DrMOS (instant 1s shutoff), dead TDP158 HDMI retimer (black screen), and failing 2.5\" SATA HDD (E105/E102 -> Sub-Tab 4)."
            ),
            dcps_hints=(
                "12V DCPS Bench Signatures (Xbox One X):",
                "  • Healthy Standby: ~15–40 mA @ 12V; L10 = 5.0V, L11/TP10 = 3.3V, V_1P8STBY = 1.8V, V_1P1STBY = 1.1V.",
                "  • Immediate 12V OCP Trip: Shorted high-side DrMOS on GFX PH1–PH4 / CPU PH or shorted 12V bulk cap.",
                "  • Turns On -> Shuts Off in 1–2s (Beep-Off): Check V_GFXCORE / V_CPUCORE DrMOS, V_MEMIO (TP4), or pull POST codes on J403 (Sub-Tab 1).",
            ),
            points=one_x_points,
        ),
        XboxBoardRevisionSpec(
            rev_id="XBOX-ONE-S",
            title="Xbox One S (1681 — Slim / All-Digital)",
            models="Model 1681 (500GB / 1TB / 2TB / All-Digital)",
            board_notes=(
                "Internal 12V PSU feeds standby regulators (5V L5B1, 3.3V L5B2, 1.8V, 1.1V) and APU VRM MOSFETs (Q9E1/Q9E2/Q9F1/Q9F2).\n"
                "Use 'Attach Board Photo...' to add your own One S reference photo and drop custom pin markers."
            ),
            dcps_hints=(
                "12V DCPS Bench Signatures (Xbox One S):",
                "  • Healthy Standby: ~15–35 mA @ 12V with 5V, 3.3V, 1.8V, and 1.1V standby rails alive.",
                "  • Instant Chime-and-Off / Dead 12V Short: Check high-side VRM MOSFETs Q9E1/Q9E2/Q9F1/Q9F2 first!",
                "  • Powers On, No Display: Check TI TDP158 retimer VCC (3.3V) & HDMI 5V boost diode.",
            ),
            points=one_s_points,
        ),
        XboxBoardRevisionSpec(
            rev_id="XBOX-ONE-OG",
            title="Xbox One Original (1540 — Durango) [PD Photo]",
            models="Model 1540 (Launch 500GB / 1TB — External Power Brick)",
            board_notes=(
                "Bundled Public Domain Wikimedia Commons Front photo included! "
                "IMPORTANT: Unlike One S / One X / Series X|S, the original Xbox One uses an EXTERNAL brick that supplies "
                "ONLY +5VSB in standby (orange brick LED) and switches +12V ON only after the SMC enables PSU_ON (white brick LED)."
            ),
            dcps_hints=(
                "External Brick & Standby Signatures (Xbox One OG):",
                "  • Standby (Brick LED Solid Orange): 5VSB = 5.0V, 12V_MAIN = 0V (NORMAL!), 3.3V/1.8V/1.1V STBY alive.",
                "  • Brick LED Turns Off / Blinks Orange on Power Press: Hard short on 12V_MAIN (check 6x purple 16V caps & APU VRM MOSFETs) or weak brick.",
                "  • No Chime / Brick Stays Orange: Check 5VSB -> 3.3V_STBY / 1.8V_STBY / 1.1V_STBY and front capacitive touch ribbon.",
            ),
            points=one_og_points,
        ),
    ]


def xbox_revision_rails_to_dmm_template(
    rev: XboxBoardRevisionSpec,
    filter_state: str = "all",
    board_image_path: str = "",
    board_pins: dict[str, tuple[float, float]] | None = None,
) -> DiagnosticChartTemplate:
    """Convert an Xbox board revision's Standby/Power-On/Short-Check points into a live Bench DMM chart."""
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

    default_mode = "DIOD" if filter_state == "fuse" else "VOLT_DC"
    suffix = {
        "all": "Standby + Power-On + Short Checks",
        "standby": "Standby Rails (DC Volts)",
        "power_on": "Power-On Rails (DC Volts)",
        "fuse": "Unpowered Diode / Short Checks",
    }.get(filter_state, "Rails")
    probe_note = (
        f"{rev.rev_id} ({suffix}): "
        "Diode / Short Checks = UNPOWERED (Red probe on GND, Black on coil/pad). "
        "Standby DC Volts = 12V applied, before power button (Black on GND, Red on test point). "
        "Power-On DC Volts = after pressing Power button."
    )
    return DiagnosticChartTemplate(
        template_id=f"xbox_board_{rev.rev_id.lower().replace('-', '_')}_{filter_state}",
        name=f"{rev.rev_id} — {suffix}",
        platform="Xbox",
        default_mode=default_mode,
        visual_type="rails",
        probe_instructions=probe_note,
        points=pts,
        is_custom=False,
        board_image_path=board_image_path,
        board_pins=dict(board_pins) if board_pins else {},
    )


# =============================================================================
# BUNDLED CC0 / PUBLIC DOMAIN XBOX BOARD PHOTOS (WIKIMEDIA COMMONS)
# =============================================================================
XBOX_BUNDLED_BOARD_PHOTOS: dict[tuple[str, str], str] = {
    ("XBOX-ONE-X", "front"): "xbox_one_x_front.jpg",
    ("XBOX-ONE-X", "back"): "xbox_one_x_back.jpg",
    ("XBOX-ONE-OG", "front"): "xbox_one_og_front.jpg",
}

# Kept empty unless pixel-verified on exact component pads (use 'Place Selected Pin on Click' to add custom markers)
XBOX_DEFAULT_BOARD_PINS: dict[tuple[str, str], dict[str, tuple[float, float]]] = {}


def get_xbox_bundled_board_photo(rev_id: str, side: str) -> Path | None:
    fname = XBOX_BUNDLED_BOARD_PHOTOS.get((rev_id.upper(), side.lower()))
    if not fname:
        return None
    candidate = get_bundled_assets_dir() / fname
    return candidate if candidate.is_file() else None


def get_xbox_default_board_pins(rev_id: str, side: str) -> dict[str, tuple[float, float]]:
    return dict(XBOX_DEFAULT_BOARD_PINS.get((rev_id.upper(), side.lower()), {}))
