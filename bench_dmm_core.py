"""Bench Diagnostics Core: Universal SCPI Multimeter Driver (USB-Serial & LAN), Charts, Pass/Fail Engine & Exporters."""

from __future__ import annotations

import datetime
import json
import math
import os
import re
import socket
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

try:
    import serial
    import serial.tools.list_ports

    PYSERIAL_AVAILABLE = True
except ImportError:
    serial = None  # type: ignore[assignment]
    PYSERIAL_AVAILABLE = False

SCPI_DEFAULT_BAUD = 115200
XDM1041_DEFAULT_BAUD = SCPI_DEFAULT_BAUD  # Backward-compatible alias
SCPI_BAUDRATES = (115200, 57600, 38400, 19200, 9600)
SCPI_DEFAULT_TCP_PORT = 5025
SCPI_MEAS_CANDIDATES = ("MEAS1?", "MEAS?", "READ?", "FETC?")
OL_THRESHOLD = 1.0e8  # SCPI meters return 9.9E+37 / 1E+38 for OL
TMDS_PAIR_WARN_DELTA = 0.025  # 25 mV asymmetry triggers WARN on HDMI differential pairs

MODE_SCPI_CMD = {
    "DIOD": "CONF:DIOD",
    "VOLT_DC": "CONF:VOLT:DC",
    "RES": "CONF:RES",
    "CONT": "CONF:CONT",
}

MODE_LABELS = {
    "DIOD": "Diode (V)",
    "VOLT_DC": "DC Volts (V)",
    "RES": "Resistance (Ω)",
    "CONT": "Continuity (Ω)",
}

MODE_UNITS = {
    "DIOD": "V",
    "VOLT_DC": "V",
    "RES": "Ω",
    "CONT": "Ω",
}


@dataclass
class DmmReading:
    value: float | None
    is_ol: bool
    mode: str
    unit: str
    raw: str = ""
    source: str = "manual"  # "manual" or "meter"

    def format_short(self) -> str:
        if self.is_ol:
            return "OL"
        if self.value is None:
            return ""
        if self.mode in ("DIOD", "VOLT_DC"):
            return f"{self.value:.3f} {self.unit}".strip()
        if self.value >= 1_000_000:
            return f"{self.value / 1_000_000:.2f} MΩ"
        if self.value >= 1_000:
            return f"{self.value / 1_000:.2f} kΩ"
        return f"{self.value:.2f} Ω"


@dataclass
class TestPointSpec:
    pin_id: str
    signal: str
    mode: str  # "DIOD", "VOLT_DC", "RES"
    expected_type: str  # "range", "gnd", "ol", "any"
    min_val: float | None = None
    max_val: float | None = None
    pair_group: str = ""
    fault_short: str = ""
    fault_open: str = ""
    notes: str = ""

    def format_expected(self) -> str:
        u = MODE_UNITS.get(self.mode, "")
        if self.expected_type == "gnd":
            lim = 0.025 if self.max_val is None else self.max_val
            return f"GND (<= {lim:.3f} {u})"
        if self.expected_type == "ol":
            return "OL (Open / NC)"
        if self.expected_type == "any":
            return "Varies / Info"
        if self.min_val is not None and self.max_val is not None:
            return f"{self.min_val:.2f} – {self.max_val:.2f} {u}"
        if self.min_val is not None:
            return f">= {self.min_val:.2f} {u}"
        if self.max_val is not None:
            return f"<= {self.max_val:.2f} {u}"
        return "-"


@dataclass
class DiagnosticChartTemplate:
    template_id: str
    name: str
    platform: str
    default_mode: str
    visual_type: str  # "hdmi19" or "rails"
    probe_instructions: str
    points: list[TestPointSpec] = field(default_factory=list)
    is_custom: bool = False
    board_image_path: str = ""
    board_pins: dict[str, tuple[float, float]] = field(default_factory=dict)


@dataclass
class PointEvaluation:
    status: str  # "PENDING", "PASS", "WARN", "FAIL"
    pair_delta: float | None = None
    reason: str = ""
    hint: str = ""


# =============================================================================
# BUILT-IN BENCH DIAGNOSTIC CHARTS (PS5 & XBOX)
# =============================================================================
def _build_hdmi19_points(
    tmds_min: float,
    tmds_max: float,
    encoder_name: str,
    pin18_short_hint: str,
    pin19_open_hint: str,
) -> list[TestPointSpec]:
    tmds_short = f"Shorted port pin, EMI choke, ESD diode, or {encoder_name}"
    tmds_open = f"Broken trace, cracked port joint, missing AC cap/EMI choke, or {encoder_name}"
    return [
        TestPointSpec("1", "TMDS Data 2+", "DIOD", "range", tmds_min, tmds_max, "TMDS_D2", tmds_short, tmds_open),
        TestPointSpec("2", "TMDS Data 2 Shield (GND)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted GND pad / poor ground bond"),
        TestPointSpec("3", "TMDS Data 2-", "DIOD", "range", tmds_min, tmds_max, "TMDS_D2", tmds_short, tmds_open),
        TestPointSpec("4", "TMDS Data 1+", "DIOD", "range", tmds_min, tmds_max, "TMDS_D1", tmds_short, tmds_open),
        TestPointSpec("5", "TMDS Data 1 Shield (GND)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted GND pad / poor ground bond"),
        TestPointSpec("6", "TMDS Data 1-", "DIOD", "range", tmds_min, tmds_max, "TMDS_D1", tmds_short, tmds_open),
        TestPointSpec("7", "TMDS Data 0+", "DIOD", "range", tmds_min, tmds_max, "TMDS_D0", tmds_short, tmds_open),
        TestPointSpec("8", "TMDS Data 0 Shield (GND)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted GND pad / poor ground bond"),
        TestPointSpec("9", "TMDS Data 0-", "DIOD", "range", tmds_min, tmds_max, "TMDS_D0", tmds_short, tmds_open),
        TestPointSpec("10", "TMDS Clock +", "DIOD", "range", tmds_min, tmds_max, "TMDS_CLK", tmds_short, tmds_open),
        TestPointSpec("11", "TMDS Clock Shield (GND)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted GND pad / poor ground bond"),
        TestPointSpec("12", "TMDS Clock -", "DIOD", "range", tmds_min, tmds_max, "TMDS_CLK", tmds_short, tmds_open),
        TestPointSpec("13", "CEC", "DIOD", "range", 0.45, 0.75, "", f"Shorted CEC ESD diode or {encoder_name}", "Broken CEC trace or missing pull-up/resistor"),
        TestPointSpec("14", "Utility / Reserved", "DIOD", "any", None, None, "", "", "", "Varies by board revision (often OL)"),
        TestPointSpec("15", "DDC SCL (I2C Clock)", "DIOD", "range", 0.45, 0.75, "DDC", f"Shorted SCL ESD diode or {encoder_name}", "Broken SCL trace/resistor (causes 640x480 / no handshake)"),
        TestPointSpec("16", "DDC SDA (I2C Data)", "DIOD", "range", 0.45, 0.75, "DDC", f"Shorted SDA ESD diode or {encoder_name}", "Broken SDA trace/resistor (causes 640x480 / no handshake)"),
        TestPointSpec("17", "DDC / CEC Ground", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted GND pad on pin 17"),
        TestPointSpec("18", "+5V HDMI Power", "DIOD", "range", 0.42, 0.75, "", pin18_short_hint, "Blown +5V diode/fuse or broken trace"),
        TestPointSpec("19", "Hot Plug Detect (HPD)", "DIOD", "range", 0.45, 0.78, "", f"Shorted HPD ESD diode or {encoder_name}", pin19_open_hint),
    ]


def get_builtin_templates() -> list[DiagnosticChartTemplate]:
    return [
        DiagnosticChartTemplate(
            template_id="ps5_hdmi19_diode",
            name="PS5 — HDMI 19-Pin Diode Chart",
            platform="PS5",
            default_mode="DIOD",
            visual_type="hdmi19",
            probe_instructions="Console UNPOWERED. Meter in DIODE mode: RED probe on Ground, BLACK probe on Pin 1 (Left) -> Pin 19 (Right) [Rear legs / Breakout board].",
            points=_build_hdmi19_points(
                tmds_min=0.68,
                tmds_max=0.88,
                encoder_name="MN864739 / RTD2175P HDMI Encoder",
                pin18_short_hint="Shorted '71' ESD diode or +5V HDMI boost/switch IC",
                pin19_open_hint="Ripped pad, broken trace, or missing rear '71' ESD/Zener diode",
            ),
        ),
        DiagnosticChartTemplate(
            template_id="xbox_sx_hdmi19_diode",
            name="Xbox Series X|S — HDMI 19-Pin Diode Chart",
            platform="Xbox",
            default_mode="DIOD",
            visual_type="hdmi19",
            probe_instructions="Console UNPOWERED. Meter in DIODE mode: RED probe on Ground, BLACK probe on Pin 1 (Left) -> Pin 19 (Right) [Rear legs / Breakout board].",
            points=_build_hdmi19_points(
                tmds_min=0.65,
                tmds_max=0.90,
                encoder_name="U21 Retimer IC (TDP158 / NB7NQ621M)",
                pin18_short_hint="Shorted HDMI ESD array, +5V boost IC, or U21 retimer",
                pin19_open_hint="Broken HPD trace/ESD component or cracked U21 retimer solder joint",
            ),
        ),
        DiagnosticChartTemplate(
            template_id="ps5_rails_volts",
            name="PS5 — Standby & Main Power Rails (DC Volts)",
            platform="PS5",
            default_mode="VOLT_DC",
            visual_type="rails",
            probe_instructions="Console on AC STANDBY (or Power-On). Meter in DC VOLTS: BLACK probe on Ground, RED probe on test point.",
            points=[
                TestPointSpec("12V", "Main 12V PSU Input", "VOLT_DC", "range", 11.4, 12.6, "", "PSU fault or main 12V short", "Check PSU & input fuses"),
                TestPointSpec("5V_S", "5V Standby Rail", "VOLT_DC", "range", 4.80, 5.25, "", "5V buck short / USB VBUS short", "Check 5V standby regulator"),
                TestPointSpec("3V3_S", "3.3V Standby (NOR / Southbridge)", "VOLT_DC", "range", 3.15, 3.45, "", "Short on 3.3V stby (Wi-Fi/SB/NOR)", "Check 3.3V standby buck IC"),
                TestPointSpec("1V8_S", "1.8V Standby Rail", "VOLT_DC", "range", 1.70, 1.90, "", "Short on 1.8V stby / Southbridge", "Check 1.8V LDO/buck"),
                TestPointSpec("1V1_SB", "Southbridge 1.1V Standby", "VOLT_DC", "range", 1.02, 1.18, "", "Southbridge core short", "Check SB 1.1V regulator"),
                TestPointSpec("HDMI_5V", "HDMI Port Pin 18 (+5V, Powered On)", "VOLT_DC", "range", 4.75, 5.25, "", "Shorted '71' diode / boost IC", "Check HDMI 5V boost diode"),
            ],
        ),
        DiagnosticChartTemplate(
            template_id="xbox_rails_volts",
            name="Xbox Series X|S — Standby & Main Power Rails (DC Volts)",
            platform="Xbox",
            default_mode="VOLT_DC",
            visual_type="rails",
            probe_instructions="Console on AC STANDBY (or Power-On). Meter in DC VOLTS: BLACK probe on Ground, RED probe on test point.",
            points=[
                TestPointSpec("12V", "Main 12V PSU Input", "VOLT_DC", "range", 11.4, 12.6, "", "PSU fault or 12V MOSFET short (E001)", "Test PSU under load"),
                TestPointSpec("5V_S", "5V Standby Rail", "VOLT_DC", "range", 4.80, 5.25, "", "5V buck or USB short (E002)", "Check 5V regulator & inductor"),
                TestPointSpec("3V3_S", "3.3V Standby Rail", "VOLT_DC", "range", 3.15, 3.45, "", "3.3V short (E003 / E083)", "Check 3.3V regulator / Nexus / SB"),
                TestPointSpec("1V8_S", "1.8V Standby / SOC Rail", "VOLT_DC", "range", 1.70, 1.90, "", "Short on V_SOC1P8 / V_DRAM1P8 (E006)", "Inspect 1.8V buck regulators"),
                TestPointSpec("V_MEMIO", "Memory I/O Rail (Powered On)", "VOLT_DC", "range", 1.15, 1.40, "", "Short on GDDR6 / V_MEMIO (E092)", "Check U32/U480 memory VRM"),
                TestPointSpec("HDMI_5V", "HDMI Pin 18 (+5V, Powered On)", "VOLT_DC", "range", 4.75, 5.25, "", "Shorted ESD / +5V boost IC", "Check +5V boost circuit"),
            ],
        ),
        DiagnosticChartTemplate(
            template_id="switch_usbc24_diode",
            name="Switch — USB-C 24-Pin Breakout Diode Chart",
            platform="Switch",
            default_mode="DIOD",
            visual_type="rails",
            probe_instructions="Switch UNPOWERED & battery disconnected. Insert 24-pin USB-C breakout board. DIODE mode: RED probe on Ground, BLACK probe on each A1–A12 / B1–B12 pad.",
            points=[
                TestPointSpec("A1", "GND (Side A)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted USB-C ground leg (A1)"),
                TestPointSpec("A2", "TX1+ (SuperSpeed / Dock Video)", "DIOD", "range", 0.32, 0.54, "TX1", "Shorted P13USB, ESD diode, or bridged USB-C pin", "Open USB-C hidden leg, blown EMI choke, or bad P13USB"),
                TestPointSpec("A3", "TX1- (SuperSpeed / Dock Video)", "DIOD", "range", 0.32, 0.54, "TX1", "Shorted P13USB, ESD diode, or bridged USB-C pin", "Open USB-C hidden leg, blown EMI choke, or bad P13USB"),
                TestPointSpec("A4", "VBUS (+5V / 15V USB-C Power)", "DIOD", "range", 0.42, 0.62, "", "Shorted M92T36, BQ24193, or TVS/input cap", "Blown USB-C input fuse (near port) or lifted VBUS pin"),
                TestPointSpec("A5", "CC1 (USB-PD Config Channel 1)", "DIOD", "range", 0.44, 0.60, "CC", "Shorted M92T36 CC1 pin (classic 0.00A / 5V 0.42A fault)", "Open CC1 trace/leg — Switch will only slow-charge one way"),
                TestPointSpec("A6", "D+ (USB 2.0 Data +)", "DIOD", "range", 0.45, 0.80, "USB2", "Shorted ESD diode, USB-C bridge, or Tegra/P13USB", "Open D+ choke or lifted hidden USB-C pin (blocks PC/RCM)"),
                TestPointSpec("A7", "D- (USB 2.0 Data -)", "DIOD", "range", 0.45, 0.80, "USB2", "Shorted ESD diode, USB-C bridge, or Tegra/P13USB", "Open D- choke or lifted hidden USB-C pin (blocks PC/RCM)"),
                TestPointSpec("A8", "SBU1 (Sideband / Dock AUX)", "DIOD", "range", 0.50, 0.74, "SBU", "Shorted P13USB or M92T36 SBU line", "Open SBU1 pin — causes no TV dock output (Lite: OL)"),
                TestPointSpec("A9", "VBUS (+5V / 15V USB-C Power)", "DIOD", "range", 0.42, 0.62, "", "Shorted M92T36, BQ24193, or TVS/input cap", "Blown USB-C input fuse or lifted VBUS pin (A9)"),
                TestPointSpec("A10", "RX2- (SuperSpeed / Dock Video)", "DIOD", "range", 0.32, 0.54, "RX2", "Shorted P13USB or bridged USB-C pin", "Open USB-C hidden leg or open EMI choke (no dock video)"),
                TestPointSpec("A11", "RX2+ (SuperSpeed / Dock Video)", "DIOD", "range", 0.32, 0.54, "RX2", "Shorted P13USB or bridged USB-C pin", "Open USB-C hidden leg or open EMI choke (no dock video)"),
                TestPointSpec("A12", "GND (Side A)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted USB-C ground leg (A12)"),
                TestPointSpec("B1", "GND (Side B)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted USB-C ground leg (B1)"),
                TestPointSpec("B2", "TX2+ (SuperSpeed / Dock Video)", "DIOD", "range", 0.32, 0.54, "TX2", "Shorted P13USB or bridged USB-C pin", "Open USB-C hidden leg or open EMI choke (no dock video)"),
                TestPointSpec("B3", "TX2- (SuperSpeed / Dock Video)", "DIOD", "range", 0.32, 0.54, "TX2", "Shorted P13USB or bridged USB-C pin", "Open USB-C hidden leg or open EMI choke (no dock video)"),
                TestPointSpec("B4", "VBUS (+5V / 15V USB-C Power)", "DIOD", "range", 0.42, 0.62, "", "Shorted M92T36, BQ24193, or input cap", "Blown USB-C fuse or lifted VBUS pin (B4)"),
                TestPointSpec("B5", "CC2 (USB-PD Config Channel 2)", "DIOD", "range", 0.44, 0.60, "CC", "Shorted M92T36 CC2 pin (blocks 15V fast charge)", "Open CC2 trace/leg — Switch charges on only one cable side"),
                TestPointSpec("B6", "D+ (USB 2.0 Data +)", "DIOD", "range", 0.45, 0.80, "USB2", "Shorted ESD diode, USB-C bridge, or Tegra/P13USB", "Open D+ pin (B6) — PC/RCM only works one cable orientation"),
                TestPointSpec("B7", "D- (USB 2.0 Data -)", "DIOD", "range", 0.45, 0.80, "USB2", "Shorted ESD diode, USB-C bridge, or Tegra/P13USB", "Open D- pin (B7) — PC/RCM only works one cable orientation"),
                TestPointSpec("B8", "SBU2 (Sideband / Dock AUX)", "DIOD", "range", 0.50, 0.74, "SBU", "Shorted P13USB or M92T36 SBU line", "Open SBU2 pin — causes no TV dock output (Lite: OL)"),
                TestPointSpec("B9", "VBUS (+5V / 15V USB-C Power)", "DIOD", "range", 0.42, 0.62, "", "Shorted M92T36, BQ24193, or input cap", "Blown USB-C fuse or lifted VBUS pin (B9)"),
                TestPointSpec("B10", "RX1- (SuperSpeed / Dock Video)", "DIOD", "range", 0.32, 0.54, "RX1", "Shorted P13USB or bridged USB-C pin", "Open USB-C hidden leg or open EMI choke (no dock video)"),
                TestPointSpec("B11", "RX1+ (SuperSpeed / Dock Video)", "DIOD", "range", 0.32, 0.54, "RX1", "Shorted P13USB or bridged USB-C pin", "Open USB-C hidden leg or open EMI choke (no dock video)"),
                TestPointSpec("B12", "GND (Side B)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted USB-C ground leg (B12)"),
            ],
        ),
        DiagnosticChartTemplate(
            template_id="switch_power_ic_diode",
            name="Switch — M92T36 / BQ24193 / P13USB Key Rails (Diode)",
            platform="Switch",
            default_mode="DIOD",
            visual_type="rails",
            probe_instructions="Switch UNPOWERED & battery UNPLUGGED. Meter in DIODE mode: RED probe on Ground shield, BLACK probe on decoupling cap / coil for each rail.",
            points=[
                TestPointSpec("VBUS_IN", "VBUS Input (After USB-C Fuse)", "DIOD", "range", 0.42, 0.62, "", "Shorted M92T36, BQ24193, or input TVS/cap", "Blown USB-C fuse (check continuity across fuse)"),
                TestPointSpec("M92_3V3", "M92T36 Pin 5/6 (3.3V Cap)", "DIOD", "range", 0.35, 0.62, "", "Classic M92T36 internal 3.3V short (0.000V = dead M92)", "Open 3.3V supply line or lifted M92T36 solder joint"),
                TestPointSpec("M92_1V8", "M92T36 1.8V LDO / I2C Pullup", "DIOD", "range", 0.30, 0.58, "", "Shorted M92T36 or 1.8V rail (PMIC/SoC/Wi-Fi)", "Open 1.8V decoupling cap or trace"),
                TestPointSpec("M92_CC1", "M92T36 CC1 Line", "DIOD", "range", 0.44, 0.60, "CC", "Shorted M92T36 PD controller", "Open CC1 trace to USB-C port"),
                TestPointSpec("M92_CC2", "M92T36 CC2 Line", "DIOD", "range", 0.44, 0.60, "CC", "Shorted M92T36 PD controller", "Open CC2 trace to USB-C port"),
                TestPointSpec("BQ_VSYS", "BQ24193 VSYS Main Rail (Coil)", "DIOD", "range", 0.30, 0.55, "", "Short on VSYS (BQ24193, MAX77620, backlight IC, or ceramic cap)", "Open BQ24193 inductor or broken VSYS bus"),
                TestPointSpec("BQ_VBAT", "BQ24193 VBAT (Battery Connector +)", "DIOD", "range", 0.32, 0.58, "", "Shorted BQ24193 BATFET or MAX17050 gauge", "Open battery connector trace or blown sense resistor"),
                TestPointSpec("P13_3V3", "P13USB 3.3V Filter Cap (Above IC)", "DIOD", "range", 0.35, 0.65, "", "Classic P13USB short (causes 0.42A stuck / no dock video)", "Open 3.3V feed to P13USB (N/A on Switch Lite)"),
                TestPointSpec("PMIC_3V3", "MAX77620 Main 3.3V Rail", "DIOD", "range", 0.32, 0.60, "", "Short on 3.3V (M92T36, P13USB, CYW4356 Wi-Fi, or MAX77620)", "Open 3.3V buck coil on MAX77620"),
                TestPointSpec("PMIC_1V8", "MAX77620 Main 1.8V Rail", "DIOD", "range", 0.28, 0.55, "", "Short on 1.8V (SoC, eMMC, Wi-Fi, or Audio IC)", "Open 1.8V buck coil on MAX77620"),
                TestPointSpec("DRAM_1V35", "LPDDR4 / DRAM 1.35V–1.1V Rail", "DIOD", "range", 0.08, 0.35, "", "Dead short (<0.02V) = shorted RAM/SoC or MAX77621/MAX77620", "Open DRAM power coil — check blue screen RAM fault"),
            ],
        ),
        DiagnosticChartTemplate(
            template_id="switch_oled_emmc_diode",
            name="Switch OLED — eMMC (DAT0 / CMD / CLK / RST) Diode Chart",
            platform="Switch",
            default_mode="DIOD",
            visual_type="rails",
            probe_instructions="Switch OLED UNPOWERED & battery UNPLUGGED. Meter in DIODE mode: RED probe on Ground shield, BLACK probe on DAT0 adapter / CMD / CLK / RST test points.",
            points=[
                TestPointSpec("DAT0", "eMMC DAT0 (Under-Chip Adapter / Ball)", "DIOD", "range", 0.45, 0.85, "", "Shorted DAT0 adapter pin (shifted onto GND/adjacent ball)", "OPEN / OL = DAT0 adapter lost contact under eMMC! Re-seat or Kamikaze"),
                TestPointSpec("CMD", "eMMC CMD (4.7kΩ Pull-up Resistor)", "DIOD", "range", 0.50, 0.78, "", "Shorted CMD line or solder bridge on resistor", "OPEN / OL or damaged 4.7kΩ resistor (causes PURPLE screen / boot fail)"),
                TestPointSpec("CLK", "eMMC CLK (Clock Via / Test Pad)", "DIOD", "range", 0.45, 0.72, "", "Shorted CLK via to ground plane (over-scraped mask)", "OPEN / OL = severed CLK via trace (no boot / 0.42A stuck)"),
                TestPointSpec("RST", "eMMC RST (Reset Test Point)", "DIOD", "range", 0.50, 0.82, "", "Shorted RST line", "OPEN / OL = broken reset trace"),
                TestPointSpec("3V3", "eMMC VCC (3.3V Supply)", "DIOD", "range", 0.35, 0.65, "", "Shorted 3.3V rail or eMMC IC", "Open 3.3V eMMC supply"),
                TestPointSpec("1V8", "eMMC VCCQ (1.8V I/O Supply)", "DIOD", "range", 0.28, 0.58, "", "Shorted 1.8V rail or eMMC IC", "Open 1.8V eMMC I/O supply"),
                TestPointSpec("GND", "Board Ground Reference", "DIOD", "gnd", 0.0, 0.025, "", "", "Poor ground probe contact"),
            ],
        ),
        DiagnosticChartTemplate(
            template_id="switch2_usbc24_diode",
            name="Switch 2 (BEE-001) — USB-C 24-Pin Breakout (Top & Bottom Ports, Diode)",
            platform="Switch",
            default_mode="DIOD",
            visual_type="rails",
            probe_instructions=(
                "Switch 2 UNPOWERED & battery UNPLUGGED. Insert a 24-pin USB-C breakout into Bottom OR Top port. "
                "Meter in DIODE mode: RED probe on Ground, BLACK probe on pin. Note: Bottom port carries Dock DP Alt-Mode video; "
                "Top port is charging + USB data only (no TV video out). Compare both ports for anomalies."
            ),
            points=[
                TestPointSpec("A1", "GND (Side A)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted USB-C ground leg (A1)"),
                TestPointSpec("A2", "TX1+ (SuperSpeed / Bottom Dock DP)", "DIOD", "range", 0.30, 0.58, "TX1", "Shorted ESD/filter or CP10359AT/SoC path", "Open hidden-row leg or EMI choke (Bottom: no dock video)"),
                TestPointSpec("A3", "TX1- (SuperSpeed / Bottom Dock DP)", "DIOD", "range", 0.30, 0.58, "TX1", "Shorted ESD/filter or CP10359AT/SoC path", "Open hidden-row leg or EMI choke (Bottom: no dock video)"),
                TestPointSpec("A4", "VBUS (+5V / 15V / 20V USB-PD)", "DIOD", "range", 0.40, 0.62, "", "Shorted CP10359AT, TPS2121 mux, MAX77986, or TVS/cap", "Blown eFuse/input protection or lifted VBUS leg (A4)"),
                TestPointSpec("A5", "CC1 (USB-PD Config Channel 1)", "DIOD", "range", 0.42, 0.62, "CC", "Shorted CP10359AT CC1 line (blocks 15V/20V PD)", "Open CC1 trace/pin — port charges on only one side"),
                TestPointSpec("A6", "D+ (USB 2.0 Data +)", "DIOD", "range", 0.42, 0.80, "USB2", "Shorted ESD diode, bridged USB-C pin, or USB hub/SoC", "Open D+ pin (A6) — no PC USB / accessory detection"),
                TestPointSpec("A7", "D- (USB 2.0 Data -)", "DIOD", "range", 0.42, 0.80, "USB2", "Shorted ESD diode, bridged USB-C pin, or USB hub/SoC", "Open D- pin (A7) — no PC USB / accessory detection"),
                TestPointSpec("A8", "SBU1 (Sideband / Bottom Dock AUX)", "DIOD", "range", 0.48, 0.74, "SBU", "Shorted CP10359AT SBU line", "Open SBU1 on Bottom port breaks TV dock handshake (Top port: may be OL)"),
                TestPointSpec("A9", "VBUS (+5V / 15V / 20V USB-PD)", "DIOD", "range", 0.40, 0.62, "", "Shorted CP10359AT, TPS2121 mux, MAX77986, or TVS/cap", "Blown eFuse/input protection or lifted VBUS leg (A9)"),
                TestPointSpec("A10", "RX2- (SuperSpeed / Bottom Dock DP)", "DIOD", "range", 0.30, 0.58, "RX2", "Shorted ESD/filter or CP10359AT/SoC path", "Open hidden-row leg or EMI choke (Bottom: no dock video)"),
                TestPointSpec("A11", "RX2+ (SuperSpeed / Bottom Dock DP)", "DIOD", "range", 0.30, 0.58, "RX2", "Shorted ESD/filter or CP10359AT/SoC path", "Open hidden-row leg or EMI choke (Bottom: no dock video)"),
                TestPointSpec("A12", "GND (Side A)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted USB-C ground leg (A12)"),
                TestPointSpec("B1", "GND (Side B)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted USB-C ground leg (B1)"),
                TestPointSpec("B2", "TX2+ (SuperSpeed / Bottom Dock DP)", "DIOD", "range", 0.30, 0.58, "TX2", "Shorted ESD/filter or CP10359AT/SoC path", "Open hidden-row leg or EMI choke (Bottom: no dock video)"),
                TestPointSpec("B3", "TX2- (SuperSpeed / Bottom Dock DP)", "DIOD", "range", 0.30, 0.58, "TX2", "Shorted ESD/filter or CP10359AT/SoC path", "Open hidden-row leg or EMI choke (Bottom: no dock video)"),
                TestPointSpec("B4", "VBUS (+5V / 15V / 20V USB-PD)", "DIOD", "range", 0.40, 0.62, "", "Shorted CP10359AT, TPS2121 mux, MAX77986, or TVS/cap", "Blown eFuse/input protection or lifted VBUS leg (B4)"),
                TestPointSpec("B5", "CC2 (USB-PD Config Channel 2)", "DIOD", "range", 0.42, 0.62, "CC", "Shorted CP10359AT CC2 line (blocks 15V/20V PD)", "Open CC2 trace/pin — port charges on only one side"),
                TestPointSpec("B6", "D+ (USB 2.0 Data +)", "DIOD", "range", 0.42, 0.80, "USB2", "Shorted ESD diode, bridged USB-C pin, or USB hub/SoC", "Open D+ pin (B6) — orientation-dependent USB fault"),
                TestPointSpec("B7", "D- (USB 2.0 Data -)", "DIOD", "range", 0.42, 0.80, "USB2", "Shorted ESD diode, bridged USB-C pin, or USB hub/SoC", "Open D- pin (B7) — orientation-dependent USB fault"),
                TestPointSpec("B8", "SBU2 (Sideband / Bottom Dock AUX)", "DIOD", "range", 0.48, 0.74, "SBU", "Shorted CP10359AT SBU line", "Open SBU2 on Bottom port breaks TV dock handshake (Top port: may be OL)"),
                TestPointSpec("B9", "VBUS (+5V / 15V / 20V USB-PD)", "DIOD", "range", 0.40, 0.62, "", "Shorted CP10359AT, TPS2121 mux, MAX77986, or TVS/cap", "Blown eFuse/input protection or lifted VBUS leg (B9)"),
                TestPointSpec("B10", "RX1- (SuperSpeed / Bottom Dock DP)", "DIOD", "range", 0.30, 0.58, "RX1", "Shorted ESD/filter or CP10359AT/SoC path", "Open hidden-row leg or EMI choke (Bottom: no dock video)"),
                TestPointSpec("B11", "RX1+ (SuperSpeed / Bottom Dock DP)", "DIOD", "range", 0.30, 0.58, "RX1", "Shorted ESD/filter or CP10359AT/SoC path", "Open hidden-row leg or EMI choke (Bottom: no dock video)"),
                TestPointSpec("B12", "GND (Side B)", "DIOD", "gnd", 0.0, 0.025, "", "", "Lifted USB-C ground leg (B12)"),
            ],
        ),
        DiagnosticChartTemplate(
            template_id="switch2_power_ic_diode",
            name="Switch 2 (BEE-001) — CP10359AT / MAX77986 / MAX77851 / DA9092 Rails (Diode)",
            platform="Switch",
            default_mode="DIOD",
            visual_type="rails",
            probe_instructions=(
                "Switch 2 (BEE-CPU-01) UNPOWERED & battery UNPLUGGED. Meter in DIODE mode: RED probe on Ground shield, "
                "BLACK probe on decoupling cap / inductor for each rail. Use 'Calibrate From Good Board...' to lock in "
                "your exact bench meter references."
            ),
            points=[
                TestPointSpec("VBUS_BOT", "Bottom USB-C VBUS Input (Pre-Mux)", "DIOD", "range", 0.40, 0.62, "", "Shorted Bottom port TVS/cap, TPS2121, or CP10359AT", "Open Bottom USB-C VBUS leg or blown eFuse"),
                TestPointSpec("VBUS_TOP", "Top USB-C VBUS Input (Pre-Mux)", "DIOD", "range", 0.40, 0.62, "", "Shorted Top port TVS/cap, TPS2121, or CP10359AT", "Open Top USB-C VBUS leg or blown eFuse"),
                TestPointSpec("MUX_VBUS", "TPS2121 Mux Output -> MAX77986 CHGIN", "DIOD", "range", 0.40, 0.62, "", "Shorted MAX77986 CHGIN or input ceramic cap", "Open TPS2121 power mux output"),
                TestPointSpec("CP_3V3", "CP10359AT 3.3V Supply Cap", "DIOD", "range", 0.32, 0.62, "", "Dead short = fried CP10359AT (#1 Switch 2 dead board fault)", "Open 3.3V feed to CP10359AT"),
                TestPointSpec("CP_CC", "CP10359AT CC1 / CC2 PD Lines", "DIOD", "range", 0.42, 0.62, "CC", "Shorted CP10359AT CC pin (blocks 15V/20V PD)", "Open CC trace to Top or Bottom port"),
                TestPointSpec("CHG_VSYS", "MAX77986 VSYS Main System Coil", "DIOD", "range", 0.28, 0.55, "", "Short on VSYS bus (MAX77986, MAX77851SAWJ, DA9092, or MLCC)", "Open MAX77986 main buck inductor"),
                TestPointSpec("CHG_VBAT", "MAX77986 VBAT / Battery Connector (+)", "DIOD", "range", 0.30, 0.58, "", "Shorted MAX77986 BATFET or cracked MAX17050 fuel gauge", "Open battery connector or sense shunt"),
                TestPointSpec("PMIC_3V3", "MAX77851SAWJ Global 3.3V Buck Rail", "DIOD", "range", 0.30, 0.60, "", "Short on 3.3V (CP10359AT, MT3681 Wi-Fi, MAX77851SAWJ, or cap)", "Open 3.3V buck inductor"),
                TestPointSpec("PMIC_1V8", "MAX77851SAWJ Global 1.8V Buck Rail", "DIOD", "range", 0.26, 0.55, "", "Short on 1.8V (SoC I/O, UFS, ALC5658 audio, MT3681, or PMIC)", "Open 1.8V buck inductor"),
                TestPointSpec("DA9092_OUT", "Renesas DA9092 Secondary PMIC Coils", "DIOD", "range", 0.05, 0.48, "", "Dead short (<0.015V) = shorted DA9092 rail or ceramic cap", "Open DA9092 auxiliary coil"),
                TestPointSpec("MAX77801_OUT", "MAX77801EWP+ (+7780) VOUT (~3.3V–3.4V Caps)", "DIOD", "range", 0.30, 0.55, "", "Dead short (<0.020V) = shorted MAX77801EWP+ or output cap/load (check LX1/LX2 coil too)", "Open VOUT output cap path"),
                TestPointSpec("LPDDR5_VDD", "Micron LPDDR5 Memory Power Rail", "DIOD", "range", 0.05, 0.35, "", "Dead short (<0.015V) = shorted LPDDR5 or GMLX30-A1 SoC", "Open LPDDR5 buck coil"),
                TestPointSpec("MT3681_3V3", "MediaTek MT3681 Wi-Fi 6 / BT 3.3V Cap", "DIOD", "range", 0.30, 0.60, "", "Shorted MT3681 Wi-Fi IC dragging 3.3V rail down", "Open 3.3V feed to Wi-Fi shield"),
            ],
        ),
    ]


def get_custom_templates_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(local_app) / "PS5_Repair_Toolkit" / "dmm_templates"


def load_custom_templates() -> list[DiagnosticChartTemplate]:
    tdir = get_custom_templates_dir()
    if not tdir.is_dir():
        return []
    out: list[DiagnosticChartTemplate] = []
    for p in sorted(tdir.glob("*.json")):
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            pts = [TestPointSpec(**item) for item in raw.get("points", [])]
            raw_pins = raw.get("board_pins") or {}
            bpins: dict[str, tuple[float, float]] = {}
            if isinstance(raw_pins, dict):
                for pid, xy in raw_pins.items():
                    if isinstance(xy, (list, tuple)) and len(xy) == 2:
                        bpins[str(pid)] = (float(xy[0]), float(xy[1]))
            out.append(
                DiagnosticChartTemplate(
                    template_id=str(raw["template_id"]),
                    name=str(raw["name"]),
                    platform=str(raw.get("platform", "Custom")),
                    default_mode=str(raw.get("default_mode", "DIOD")),
                    visual_type=str(raw.get("visual_type", "rails")),
                    probe_instructions=str(raw.get("probe_instructions", "")),
                    points=pts,
                    is_custom=True,
                    board_image_path=str(raw.get("board_image_path", "")),
                    board_pins=bpins,
                )
            )
        except Exception:
            continue
    return out


def save_custom_template(tpl: DiagnosticChartTemplate) -> Path:
    tdir = get_custom_templates_dir()
    tdir.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", tpl.template_id).strip("_") or "custom_chart"
    out_path = tdir / f"{safe_id}.json"
    payload = asdict(tpl)
    payload["is_custom"] = True
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path


def create_calibrated_template(
    base: DiagnosticChartTemplate,
    readings: dict[str, DmmReading],
    new_name: str,
    tolerance_pct: float = 12.0,
) -> DiagnosticChartTemplate:
    """Create a custom reference template calibrated from a known-good board measured with the user's meter."""
    new_pts: list[TestPointSpec] = []
    frac = max(0.02, tolerance_pct / 100.0)
    for pt in base.points:
        r = readings.get(pt.pin_id)
        if r is None or (r.value is None and not r.is_ol):
            new_pts.append(TestPointSpec(**asdict(pt)))
            continue
        if r.is_ol:
            new_pts.append(
                TestPointSpec(
                    pin_id=pt.pin_id,
                    signal=pt.signal,
                    mode=pt.mode,
                    expected_type="ol",
                    min_val=None,
                    max_val=None,
                    pair_group=pt.pair_group,
                    fault_short=pt.fault_short,
                    fault_open=pt.fault_open,
                    notes=f"Calibrated ref: OL",
                )
            )
        elif pt.expected_type == "gnd" or (r.value is not None and abs(r.value) <= 0.020 and pt.mode == "DIOD"):
            new_pts.append(
                TestPointSpec(
                    pin_id=pt.pin_id,
                    signal=pt.signal,
                    mode=pt.mode,
                    expected_type="gnd",
                    min_val=0.0,
                    max_val=0.025,
                    pair_group=pt.pair_group,
                    fault_short=pt.fault_short,
                    fault_open=pt.fault_open,
                    notes=f"Calibrated ref: {r.value:.3f} {r.unit}",
                )
            )
        else:
            val = abs(r.value) if r.mode == "DIOD" else r.value
            delta = max(0.03, abs(val) * frac)
            new_pts.append(
                TestPointSpec(
                    pin_id=pt.pin_id,
                    signal=pt.signal,
                    mode=pt.mode,
                    expected_type="range",
                    min_val=round(max(0.0, val - delta), 3),
                    max_val=round(val + delta, 3),
                    pair_group=pt.pair_group,
                    fault_short=pt.fault_short,
                    fault_open=pt.fault_open,
                    notes=f"Calibrated ref: {val:.3f} {r.unit} (±{tolerance_pct:.0f}%)",
                )
            )

    slug = re.sub(r"[^A-Za-z0-9]+", "_", new_name.lower()).strip("_") or "custom"
    return DiagnosticChartTemplate(
        template_id=f"custom_{slug}",
        name=new_name,
        platform=base.platform,
        default_mode=base.default_mode,
        visual_type=base.visual_type,
        probe_instructions=base.probe_instructions,
        points=new_pts,
        is_custom=True,
        board_image_path=base.board_image_path,
        board_pins=dict(base.board_pins),
    )


# =============================================================================
# READING PARSER, PASS/FAIL EVALUATOR & AUTO-CAPTURE STABILITY TRACKER
# =============================================================================
def parse_reading_input(raw_text: str, mode: str = "DIOD", source: str = "manual") -> DmmReading | None:
    """Parse manual input or SCPI response string into a DmmReading."""
    s = raw_text.strip()
    if not s:
        return None
    u = MODE_UNITS.get(mode, "")
    su = s.upper()
    if su in ("OL", "O.L", "O.L.", "OPEN", "NON", "OVER", "OVERLOAD", "INF", "+INF"):
        return DmmReading(value=None, is_ol=True, mode=mode, unit=u, raw=s, source=source)

    # Extract numeric value (supports leading decimals like .750v, scientific notation 9.9000E+37, +0.7821V, 782mV)
    m = re.search(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([mMkK]?)", s)
    if not m:
        return None
    val = float(m.group(1))
    prefix = m.group(2)
    if math.isnan(val) or math.isinf(val) or abs(val) >= OL_THRESHOLD:
        return DmmReading(value=None, is_ol=True, mode=mode, unit=u, raw=s, source=source)

    if prefix == "m" and mode in ("DIOD", "VOLT_DC"):
        val /= 1000.0
    elif prefix in ("k", "K") and mode in ("RES", "CONT"):
        val *= 1000.0
    elif prefix == "M" and mode in ("RES", "CONT"):
        val *= 1_000_000.0

    # Diode mode readings are magnitude drops (handle minor negative sign if probes reversed or meter polarity)
    if mode == "DIOD":
        val = abs(val)

    return DmmReading(value=val, is_ol=False, mode=mode, unit=u, raw=s, source=source)


def evaluate_chart_readings(
    template: DiagnosticChartTemplate,
    readings: dict[str, DmmReading],
) -> dict[str, PointEvaluation]:
    """Evaluate all pins in a chart for PASS / WARN / FAIL including HDMI TMDS pair symmetry."""
    results: dict[str, PointEvaluation] = {}

    # Pre-group measured values by pair_group for differential symmetry checks
    pair_values: dict[str, list[tuple[str, float]]] = {}
    for pt in template.points:
        r = readings.get(pt.pin_id)
        if pt.pair_group and r is not None and not r.is_ol and r.value is not None:
            pair_values.setdefault(pt.pair_group, []).append((pt.pin_id, r.value))

    for pt in template.points:
        r = readings.get(pt.pin_id)
        if r is None or (r.value is None and not r.is_ol):
            results[pt.pin_id] = PointEvaluation("PENDING", None, "Not measured", pt.notes)
            continue

        pair_delta: float | None = None
        if pt.pair_group and len(pair_values.get(pt.pair_group, [])) >= 2:
            vals = [v for _pid, v in pair_values[pt.pair_group]]
            pair_delta = abs(max(vals) - min(vals))

        if pt.expected_type == "any":
            results[pt.pin_id] = PointEvaluation("PASS", pair_delta, "Recorded (info)", pt.notes)
            continue

        if pt.expected_type == "gnd":
            lim = 0.025 if pt.max_val is None else pt.max_val
            if r.is_ol or (r.value is not None and r.value > lim):
                results[pt.pin_id] = PointEvaluation(
                    "FAIL",
                    pair_delta,
                    "Expected GND",
                    pt.fault_open or "Open/lifted ground pin — check ground solder joint",
                )
            else:
                results[pt.pin_id] = PointEvaluation("PASS", pair_delta, "GND OK", pt.notes)
            continue

        if pt.expected_type == "ol":
            if r.is_ol:
                results[pt.pin_id] = PointEvaluation("PASS", pair_delta, "OL OK", pt.notes)
            else:
                results[pt.pin_id] = PointEvaluation(
                    "FAIL",
                    pair_delta,
                    "Unexpected continuity/drop",
                    pt.fault_short or "Pin should be OL — check for solder bridge",
                )
            continue

        # expected_type == "range"
        if r.is_ol:
            results[pt.pin_id] = PointEvaluation(
                "FAIL",
                pair_delta,
                "OPEN LINE (OL)",
                pt.fault_open or "Open circuit — check solder joint, trace, or filter",
            )
            continue

        assert r.value is not None
        val = r.value
        if pt.mode == "DIOD" and val < 0.025 and (pt.min_val is None or pt.min_val >= 0.05):
            results[pt.pin_id] = PointEvaluation(
                "FAIL",
                pair_delta,
                "SHORT TO GND",
                pt.fault_short or "Direct short to ground — check bridged pins, ESD diode, or IC",
            )
            continue

        in_min = (pt.min_val is None) or (val >= pt.min_val)
        in_max = (pt.max_val is None) or (val <= pt.max_val)
        if in_min and in_max:
            if pair_delta is not None and pair_delta > TMDS_PAIR_WARN_DELTA:
                results[pt.pin_id] = PointEvaluation(
                    "WARN",
                    pair_delta,
                    f"Pair mismatch Δ={pair_delta:.3f}V",
                    f"Differential pair differs by {pair_delta * 1000:.0f} mV — inspect EMI choke / ESD / encoder",
                )
            else:
                results[pt.pin_id] = PointEvaluation("PASS", pair_delta, "In range", pt.notes)
        else:
            # Slightly outside (<= 0.06V drift) -> WARN; far outside -> FAIL
            low_diff = (pt.min_val - val) if (pt.min_val is not None and val < pt.min_val) else 0.0
            high_diff = (val - pt.max_val) if (pt.max_val is not None and val > pt.max_val) else 0.0
            if max(low_diff, high_diff) <= 0.05 and pt.mode == "DIOD":
                results[pt.pin_id] = PointEvaluation(
                    "WARN",
                    pair_delta,
                    "Borderline reading",
                    "Slightly outside generic range — compare against pair partner or known-good board",
                )
            else:
                hint = pt.fault_short if low_diff > 0 else pt.fault_open
                results[pt.pin_id] = PointEvaluation(
                    "FAIL",
                    pair_delta,
                    "LOW (Leaky/Short)" if low_diff > 0 else "HIGH (Resistive/Open)",
                    hint or "Out of expected specification",
                )

    return results


class StableReadingTracker:
    """Hands-free auto-capture state machine: locks a reading once stable, then waits for OL to re-arm."""

    def __init__(self, tolerance: float = 0.008, hold_seconds: float = 0.55) -> None:
        self.tolerance = tolerance
        self.hold_seconds = hold_seconds
        self._armed = True
        self._anchor_val: float | None = None
        self._anchor_time: float = 0.0

    def reset(self, armed: bool = True) -> None:
        self._armed = armed
        self._anchor_val = None
        self._anchor_time = 0.0

    def feed(self, reading: DmmReading, now: float | None = None) -> DmmReading | None:
        t = time.monotonic() if now is None else now
        if reading.is_ol or reading.value is None:
            # Probe lifted back to OL -> re-arm for next pin!
            self._armed = True
            self._anchor_val = None
            return None

        if not self._armed:
            return None

        if self._anchor_val is None or abs(reading.value - self._anchor_val) > self.tolerance:
            self._anchor_val = reading.value
            self._anchor_time = t
            return None

        if (t - self._anchor_time) >= self.hold_seconds:
            self._armed = False
            self._anchor_val = None
            return reading
        return None


# =============================================================================
# UNIVERSAL SCPI MULTIMETER CLIENT (USB-SERIAL COM & RAW TCP/LAN PORT 5025)
# =============================================================================
def list_dmm_serial_ports() -> list[tuple[str, str]]:
    if not PYSERIAL_AVAILABLE:
        return []
    out: list[tuple[str, str]] = []
    for p in serial.tools.list_ports.comports():
        desc = p.description or "Serial Port"
        out.append((p.device, f"{p.device} — {desc}"))
    return out


def parse_lan_target(target: str) -> tuple[str, int] | None:
    """Return (host, port) if target looks like a LAN SCPI endpoint (e.g. '192.168.1.50:5025' or '192.168.1.50')."""
    s = target.strip()
    if not s or s.upper().startswith("COM"):
        return None
    if ":" in s:
        host, port_str = s.rsplit(":", 1)
        if host and port_str.isdigit():
            return host.strip(), int(port_str)
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", s):
        return s, SCPI_DEFAULT_TCP_PORT
    return None


def probe_scpi_meas_command(query_fn: Callable[[str], str], mode: str = "DIOD") -> str:
    """Auto-detect which SCPI measurement query a meter responds to (MEAS1?, MEAS?, READ?, FETC?)."""
    for cmd in SCPI_MEAS_CANDIDATES:
        try:
            resp = query_fn(cmd)
        except Exception:
            continue
        if resp and parse_reading_input(resp, mode=mode, source="meter") is not None:
            return cmd
    return "MEAS1?"


class ScpiMultimeterClient:
    """Thread-safe SCPI client supporting USB-Serial Virtual COM (9600–115200) and LAN TCP (port 5025)."""

    def __init__(self) -> None:
        self._ser = None
        self._sock: socket.socket | None = None
        self._sock_file = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._mode: str = "DIOD"
        self._meas_cmd: str = "MEAS1?"
        self.idn: str = ""

    @property
    def is_connected(self) -> bool:
        if self._sock is not None:
            return True
        return self._ser is not None and bool(getattr(self._ser, "is_open", False))

    def connect(
        self,
        port: str,
        baudrate: int = SCPI_DEFAULT_BAUD,
        initial_mode: str = "DIOD",
        on_reading: Callable[[DmmReading], None] | None = None,
        on_disconnect: Callable[[str], None] | None = None,
    ) -> str:
        self.disconnect()
        lan = parse_lan_target(port)
        if lan is not None:
            host, tcp_port = lan
            sock = socket.create_connection((host, tcp_port), timeout=2.5)
            sock.settimeout(1.0)
            self._sock = sock
            self._sock_file = sock.makefile("rb")
        else:
            if not PYSERIAL_AVAILABLE:
                raise RuntimeError("pyserial is not installed.")
            self._ser = serial.Serial(
                port=port,
                baudrate=baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.5,
                write_timeout=1.0,
            )
            time.sleep(0.1)
            self._ser.reset_input_buffer()

        self.idn = self.query("*IDN?") or f"SCPI Meter ({port})"
        self._mode = initial_mode
        # Attempt fast sample rate (supported on OWON & several SCPI bench meters; safely ignored if unsupported)
        try:
            self.write("RATE F")
        except Exception:
            pass
        self.set_mode(initial_mode)

        self._meas_cmd = probe_scpi_meas_command(self.query, mode=initial_mode)

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop,
            args=(on_reading, on_disconnect),
            daemon=True,
        )
        self._thread.start()
        return self.idn

    def disconnect(self) -> None:
        self._stop_event.set()
        with self._lock:
            if self._sock_file is not None:
                try:
                    self._sock_file.close()
                except Exception:
                    pass
                self._sock_file = None
            if self._sock is not None:
                try:
                    self._sock.close()
                except Exception:
                    pass
                self._sock = None
            if self._ser is not None:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None

    def write(self, cmd: str) -> None:
        payload = (cmd.strip() + "\r\n").encode("ascii", errors="ignore")
        with self._lock:
            if not self.is_connected:
                raise RuntimeError("SCPI Meter is not connected.")
            if self._sock is not None:
                self._sock.sendall(payload)
            else:
                self._ser.write(payload)
                self._ser.flush()

    def query(self, cmd: str) -> str:
        payload = (cmd.strip() + "\r\n").encode("ascii", errors="ignore")
        with self._lock:
            if not self.is_connected:
                raise RuntimeError("SCPI Meter is not connected.")
            if self._sock is not None and self._sock_file is not None:
                self._sock.sendall(payload)
                raw = self._sock_file.readline()
                return raw.decode("ascii", errors="replace").strip()
            self._ser.reset_input_buffer()
            self._ser.write(payload)
            self._ser.flush()
            raw = self._ser.readline()
            return raw.decode("ascii", errors="replace").strip()

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        scpi = MODE_SCPI_CMD.get(mode)
        if scpi and self.is_connected:
            self.write(scpi)
            time.sleep(0.12)

    def _poll_loop(
        self,
        on_reading: Callable[[DmmReading], None] | None,
        on_disconnect: Callable[[str], None] | None,
    ) -> None:
        reason = ""
        while not self._stop_event.is_set():
            if not self.is_connected:
                break
            try:
                raw = self.query(self._meas_cmd)
                if raw:
                    parsed = parse_reading_input(raw, mode=self._mode, source="meter")
                    if parsed is not None and on_reading:
                        on_reading(parsed)
            except Exception as exc:
                reason = str(exc)
                break
            time.sleep(0.12)

        if reason and not self._stop_event.is_set():
            self.disconnect()
            if on_disconnect:
                on_disconnect(reason)


OwonXdm1041Client = ScpiMultimeterClient  # Backward-compatible alias


# =============================================================================
# REPORT FORMATTER
# =============================================================================
def format_dmm_diagnostic_report(
    template: DiagnosticChartTemplate,
    readings: dict[str, DmmReading],
    evals: dict[str, PointEvaluation],
    customer_prefix: str = "",
    meter_idn: str = "Manual Entry",
) -> str:
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    n_pass = sum(1 for e in evals.values() if e.status == "PASS")
    n_warn = sum(1 for e in evals.values() if e.status == "WARN")
    n_fail = sum(1 for e in evals.values() if e.status == "FAIL")
    n_pend = sum(1 for e in evals.values() if e.status == "PENDING")

    lines = [
        "=" * 92,
        "CONSOLE REPAIR TOOLKIT — BENCH MULTIMETER DIAGNOSTIC REPORT",
        "=" * 92,
        f"Date / Time    : {now_str}",
        f"Test Chart     : {template.name} ({template.platform})",
        f"Meter / Source : {meter_idn}",
    ]
    if customer_prefix:
        lines.append(f"Customer / Job : {customer_prefix}")
    lines.append(f"Summary        : PASS={n_pass}  |  WARN={n_warn}  |  FAIL={n_fail}  |  PENDING={n_pend}")
    lines.append(f"Probe Setup    : {template.probe_instructions}")
    lines.append("-" * 92)
    lines.append(f"{'Pin':<8} {'Signal':<26} {'Expected':<18} {'Measured':<12} {'Pair dV':<9} {'Status':<8} Notes")
    lines.append("-" * 92)

    flagged: list[tuple[TestPointSpec, DmmReading | None, PointEvaluation]] = []
    for pt in template.points:
        r = readings.get(pt.pin_id)
        ev = evals.get(pt.pin_id, PointEvaluation("PENDING"))
        meas = r.format_short() if r else "-"
        dv = f"{ev.pair_delta:.3f}V" if ev.pair_delta is not None else "-"
        note = ev.hint if ev.status in ("FAIL", "WARN") else ev.reason
        lines.append(
            f"{pt.pin_id:<8} {pt.signal:<26} {pt.format_expected():<18} {meas:<12} {dv:<9} {ev.status:<8} {note}"
        )
        if ev.status in ("FAIL", "WARN"):
            flagged.append((pt, r, ev))

    if flagged:
        lines.append("")
        lines.append("=" * 92)
        lines.append("FLAGGED PINS (FAIL / WARN) & RECOMMENDED BENCH CHECKS")
        lines.append("=" * 92)
        for pt, r, ev in flagged:
            meas = r.format_short() if r else "-"
            lines.append(f"  [{ev.status}] Pin {pt.pin_id} ({pt.signal}): Measured {meas} (Expected {pt.format_expected()})")
            lines.append(f"         Reason: {ev.reason}")
            if ev.hint:
                lines.append(f"         Check : {ev.hint}")

    return "\n".join(lines) + "\n"
