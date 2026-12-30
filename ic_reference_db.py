"""IC & Datasheet Reference Library (PS5, Xbox & Shared Bench Components + Custom JSON & Attachments)."""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from bench_dmm_core import DiagnosticChartTemplate, TestPointSpec


@dataclass
class IcPinEntry:
    pin: str
    name: str
    pin_type: str  # "power", "gnd", "data", "ctrl", "nc"
    expected: str
    mode: str = "DIOD"  # "DIOD" or "VOLT_DC"
    min_val: float | None = None
    max_val: float | None = None
    notes: str = ""


@dataclass
class IcReferenceEntry:
    ic_id: str
    part_number: str
    title: str
    platform: str  # "PS5", "Xbox", "Shared"
    category: str  # "HDMI / Video", "SPI Flash / Memory", "Power / PMIC"
    package: str
    diagram_kind: str  # "soic8", "qfn40", "qfn38", "qfn80", "pmic_block"
    pin_count: int
    summary: str
    power_rails: list[str] = field(default_factory=list)
    common_faults: list[str] = field(default_factory=list)
    replacements: str = ""
    datasheet_url: str = ""
    pins: list[IcPinEntry] = field(default_factory=list)
    is_custom: bool = False
    reference_image: str = ""  # Optional bundled macro photo filename in assets/boards/
    reference_pins: dict[str, tuple[float, float]] = field(default_factory=dict)  # pin -> (norm_x, norm_y)


def get_bundled_ic_photo(entry: IcReferenceEntry) -> Path | None:
    """Resolve an IC entry's bundled reference photo inside assets/boards/ (dev or PyInstaller _MEIPASS)."""
    if not entry.reference_image:
        return None
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    candidate = base / "assets" / "boards" / entry.reference_image
    return candidate if candidate.is_file() else None


def _build_mn864739_pins() -> list[IcPinEntry]:
    """Complete 80-pin + E-Pad Panasonic MN864739 (Codename FLAVA) PS5 HDMI encoder pinout."""
    raw_rows = [
        # (pin, internal, external, type, expected, mode, min_v, max_v, desc)
        ("1", "AVDD18RX_1", "1.8V_HDMI_ANA_RX", "power", "1.75–1.85 V (On)", "VOLT_DC", 1.72, 1.88, "1.8V analog RX supply"),
        ("2", "AVDD09RX_2", "0.9V_HDMI_ANA_RX", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V analog RX supply"),
        ("3", "AVSSRX_3", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("4", "DPLANE0P", "D85_SOC_DP0_TX0P", "data", "DP In, Lane0+", "DIOD", 0.30, 0.90, "DisplayPort In from SoC, Lane 0+"),
        ("5", "DPLANE0M", "D85_SOC_DP0_TX0M", "data", "DP In, Lane0-", "DIOD", 0.30, 0.90, "DisplayPort In from SoC, Lane 0-"),
        ("6", "AVSSRX_6", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("7", "AVDD09RX_7", "0.9V_HDMI_ANA_RX", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V analog RX supply"),
        ("8", "AVSSRX_8", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("9", "DPLANE1P", "D85_SOC_DP0_TX1P", "data", "DP In, Lane1+", "DIOD", 0.30, 0.90, "DisplayPort In from SoC, Lane 1+"),
        ("10", "DPLANE1M", "D85_SOC_DP0_TX1M", "data", "DP In, Lane1-", "DIOD", 0.30, 0.90, "DisplayPort In from SoC, Lane 1-"),
        ("11", "AVSSRX_11", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("12", "DPLANE2P", "D85_SOC_DP0_TX2P", "data", "DP In, Lane2+", "DIOD", 0.30, 0.90, "DisplayPort In from SoC, Lane 2+"),
        ("13", "DPLANE2M", "D85_SOC_DP0_TX2M", "data", "DP In, Lane2-", "DIOD", 0.30, 0.90, "DisplayPort In from SoC, Lane 2-"),
        ("14", "AVSSRX_14", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("15", "AVDD09RX_15", "0.9V_HDMI_ANA_RX", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V analog RX supply"),
        ("16", "AVSSRX_16", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("17", "DPLANE3P", "D85_SOC_DP0_TX3P", "data", "DP In, Lane3+", "DIOD", 0.30, 0.90, "DisplayPort In from SoC, Lane 3+"),
        ("18", "DPLANE3M", "D85_SOC_DP0_TX3M", "data", "DP In, Lane3-", "DIOD", 0.30, 0.90, "DisplayPort In from SoC, Lane 3-"),
        ("19", "AVSSRX_19", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("20", "AVDD09RX_20", "0.9V_HDMI_ANA_RX", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V analog RX supply"),
        ("21", "PTEST3", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("22", "NTEST", "1.8V_HDMI", "power", "1.75–1.85 V (On)", "VOLT_DC", 1.72, 1.88, "Tied to 1.8V_HDMI"),
        ("23", "NIRQ", "/HDMI_IRQ", "ctrl", "HDMI Interrupt", "DIOD", 0.35, 0.85, "Active-low HDMI Interrupt to Southbridge"),
        ("24", "VDD09STB", "0.9V_HDMI_SB", "power", "0.85–0.95 V (Stby)", "VOLT_DC", 0.82, 0.98, "0.9V HDMI Standby rail"),
        ("25", "VSS_25", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("26", "HSDA", "HDMI_I2C_SDA", "ctrl", "Host I2C Data", "DIOD", 0.35, 0.85, "Host I2C data line (Southbridge comms)"),
        ("27", "HSCL", "HDMI_I2C_SCL", "ctrl", "Host I2C Clock", "DIOD", 0.35, 0.85, "Host I2C clock line (Southbridge comms)"),
        ("28", "VDD18_28", "1.8V_HDMI", "power", "1.75–1.85 V (On)", "VOLT_DC", 1.72, 1.88, "1.8V_HDMI rail"),
        ("29", "VSS_29", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("30", "VDD09_30", "0.9V_HDMI", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V_HDMI core rail"),
        ("31", "PWRON", "HDMI_0.9V_PWRON", "ctrl", "Power-On Enable", "VOLT_DC", 1.50, 3.50, "HDMI 0.9V power-on enable signal"),
        ("32", "NRESET", "/HDMI_RESET", "ctrl", "Active-Low Reset", "DIOD", 0.35, 0.85, "HDMI encoder reset line"),
        ("33", "VSS_33", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("34", "VDD09_34", "0.9V_HDMI", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V_HDMI core rail"),
        ("35", "HPD", "HPD", "ctrl", "0.45–0.78 V (Diode)", "DIOD", 0.45, 0.78, "Pin 19 HDMI Port (Hot Plug Detect)"),
        ("36", "SDA", "DDC_DATA", "ctrl", "0.45–0.75 V (Diode)", "DIOD", 0.45, 0.75, "Pin 16 HDMI Port (DDC Data)"),
        ("37", "SCL", "DDC_CLK", "ctrl", "0.45–0.75 V (Diode)", "DIOD", 0.45, 0.75, "Pin 15 HDMI Port (DDC Clock)"),
        ("38", "VDD09_38", "0.9V_HDMI", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V_HDMI core rail"),
        ("39", "CEC", "CEC", "ctrl", "0.45–0.75 V (Diode)", "DIOD", 0.45, 0.75, "Pin 13 HDMI Port (CEC)"),
        ("40", "TEST1", "1.8V_HDMI", "power", "1.75–1.85 V (On)", "VOLT_DC", 1.72, 1.88, "Tied to 1.8V_HDMI"),
        ("41", "VSS_41", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("42", "AVDD09TX_42", "0.9V_HDMI_ANA_TX", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V analog TX supply"),
        ("43", "AVSSTX_43", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("44", "TX3M", "D100_FLV_TX_CKN", "data", "0.68–0.88 V (Diode)", "DIOD", 0.68, 0.88, "Pin 12 HDMI Port (TMDS Clock -)"),
        ("45", "TX3P", "D100_FLV_TX_CKP", "data", "0.68–0.88 V (Diode)", "DIOD", 0.68, 0.88, "Pin 10 HDMI Port (TMDS Clock +)"),
        ("46", "AVSSTX_46", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("47", "TX0M", "D100_FLV_TX_D0N", "data", "0.68–0.88 V (Diode)", "DIOD", 0.68, 0.88, "Pin 9 HDMI Port (TMDS Data 0-)"),
        ("48", "TX0P", "D100_FLV_TX_D0P", "data", "0.68–0.88 V (Diode)", "DIOD", 0.68, 0.88, "Pin 7 HDMI Port (TMDS Data 0+)"),
        ("49", "AVSSTX_49", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("50", "AVDD09TX_50", "0.9V_HDMI_ANA_TX", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V analog TX supply"),
        ("51", "AVSSTX_51", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("52", "TX1M", "D100_FLV_TX_D1N", "data", "0.68–0.88 V (Diode)", "DIOD", 0.68, 0.88, "Pin 6 HDMI Port (TMDS Data 1-)"),
        ("53", "TX1P", "D100_FLV_TX_D1P", "data", "0.68–0.88 V (Diode)", "DIOD", 0.68, 0.88, "Pin 4 HDMI Port (TMDS Data 1+)"),
        ("54", "AVSSTX_54", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("55", "TX2M", "D100_FLV_TX_D2N", "data", "0.68–0.88 V (Diode)", "DIOD", 0.68, 0.88, "Pin 3 HDMI Port (TMDS Data 2-)"),
        ("56", "TX2P", "D100_FLV_TX_D2P", "data", "0.68–0.88 V (Diode)", "DIOD", 0.68, 0.88, "Pin 1 HDMI Port (TMDS Data 2+)"),
        ("57", "AVSSTX_57", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("58", "AVDD09TX_58", "0.9V_HDMI_ANA_TX", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V analog TX supply"),
        ("59", "AVDD18TX", "1.8V_HDMI_ANA_TX", "power", "1.75–1.85 V (On)", "VOLT_DC", 1.72, 1.88, "1.8V analog TX supply"),
        ("60", "PVSS", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("61", "PVDD18", "1.8V_HDMI_POWER", "power", "1.75–1.85 V (On)", "VOLT_DC", 1.72, 1.88, "1.8V HDMI PLL/power supply"),
        ("62", "AMON1", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("63", "TEST2", "Test Pad Only", "nc", "Test Pad (CL3020)", "DIOD", None, None, "Test Pad Only (CL3020)"),
        ("64", "VDD09_64", "0.9V_HDMI", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V_HDMI core rail"),
        ("65", "VSS_65", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("66", "SYSCLK", "S50G_HDMI_SYSCLK", "ctrl", "27 MHz Clock In", "DIOD", 0.35, 0.85, "27 MHz core clock input"),
        ("67", "VDD18_67", "1.8V_HDMI", "power", "1.75–1.85 V (On)", "VOLT_DC", 1.72, 1.88, "1.8V_HDMI rail"),
        ("68", "TEST3", "Test Pad Only", "nc", "Test Pad (CL3015)", "DIOD", None, None, "Test Pad Only (CL3015)"),
        ("69", "TEST4", "Test Pad Only", "nc", "Test Pad (CL3013)", "DIOD", None, None, "Test Pad Only (CL3013)"),
        ("70", "VSS_70", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("71", "VDD09_71", "0.9V_HDMI", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V_HDMI core rail"),
        ("72", "PTEST1", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("73", "PTEST2", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("74", "DPHPD_IRQ", "SOC_DP0_HPD", "ctrl", "DP Hotplug IRQ", "DIOD", 0.35, 0.85, "DisplayPort Hotplug interrupt to SoC"),
        ("75", "VDD09_75", "0.9V_HDMI", "power", "0.85–0.95 V (On)", "VOLT_DC", 0.82, 0.98, "0.9V_HDMI core rail"),
        ("76", "VSS_76", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("77", "AMON2", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground"),
        ("78", "DPAUXP", "D85_SOC_DP0_AUX_P", "data", "DP In, Aux+", "DIOD", 0.30, 0.90, "DisplayPort In from SoC, Aux+"),
        ("79", "DPAUXM", "D85_SOC_DP0_AUX_N", "data", "DP In, Aux-", "DIOD", 0.30, 0.90, "DisplayPort In from SoC, Aux-"),
        ("80", "AVDD18RX_80", "1.8V_HDMI_ANA_RX", "power", "1.75–1.85 V (On)", "VOLT_DC", 1.72, 1.88, "1.8V analog RX supply"),
        ("E-Pad", "THERMAL_GND", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Center exposed thermal ground pad"),
    ]
    return [
        IcPinEntry(
            pin=pin,
            name=f"{internal} ({external})",
            pin_type=ptype,
            expected=exp,
            mode=mode,
            min_val=min_v,
            max_val=max_v,
            notes=desc,
        )
        for pin, internal, external, ptype, exp, mode, min_v, max_v, desc in raw_rows
    ]


def get_builtin_ics() -> list[IcReferenceEntry]:
    return [
        IcReferenceEntry(
            ic_id="ps5_mn864739",
            part_number="MN864739",
            title="Panasonic / Nuvoton HDMI 2.1 Encoder (Codename FLAVA)",
            platform="PS5",
            category="HDMI / Video",
            package="QFN-80 (20 pins/side + Thermal GND Pad)",
            diagram_kind="qfn80",
            pin_count=80,
            summary=(
                "Complete 80-pin Panasonic/Nuvoton MN864739 (Codename FLAVA) HDMI 2.1 encoder pinout for PlayStation 5 "
                "(PSDevWiki verified). Takes 4 DisplayPort lanes + AUX from the SoC (Pins 4–18, 78–79) and outputs "
                "HDMI 2.1 TMDS/FRL pairs (Pins 44–56), DDC (Pins 36–37), CEC (Pin 39), and HPD (Pin 35) to the HDMI port. "
                "Runs on 1.8V_HDMI (Pins 1, 22, 28, 40, 59, 61, 67, 80) and 0.9V_HDMI / 0.9V_HDMI_SB (Pin 24 standby)."
            ),
            power_rails=[
                "0.9V_HDMI_SB (Pin 24 — Standby rail); 0.9V_HDMI / ANA_RX / ANA_TX (Pins 2, 7, 15, 20, 30, 34, 38, 42, 50, 58, 64, 71, 75)",
                "1.8V_HDMI / ANA_RX / ANA_TX / POWER (Pins 1, 22, 28, 40, 59, 61, 67, 80 — resistance > 30 Ω to GND)",
                "27 MHz Core Clock Input: Pin 66 (SYSCLK / S50G_HDMI_SYSCLK)",
                "Host I2C & Control: Pin 26 (HSDA), Pin 27 (HSCL), Pin 23 (NIRQ), Pin 31 (PWRON), Pin 32 (NRESET), Pin 74 (DPHPD_IRQ)",
            ],
            common_faults=[
                "WLOD (White Light, No Display): Check HDMI TX pins 44–56 (0.1 µF AC caps & EMI chokes) and Pin 66 (27 MHz SYSCLK).",
                "Instant Beep-and-Off / UART 80810001: Check 1.8V_HDMI (Pin 28/61/67) & 0.9V_HDMI_SB (Pin 24) for dead short, or HSDA/HSCL (Pins 26–27).",
                "Pin 19 HPD OL / Pin 18 Short at HDMI Port: Check Pin 35 (HPD) & rear '71' ESD diode before pulling MN864739.",
                "Swapping from Realtek RTD2175P -> MN864739: Patch NOR 0x1C4062 = 0xFF & 0x1C41FE checksum in PS5 Tab 4.",
            ],
            replacements="Direct drop-in replacement for Realtek RTD2175P after patching PS5 NOR (Tab 4 -> Full Patch to MN864739).",
            datasheet_url="https://www.psdevwiki.com/ps5/MN864739",
            pins=_build_mn864739_pins(),
        ),
        IcReferenceEntry(
            ic_id="ps5_rtd2175p",
            part_number="RTD2175P",
            title="Realtek HDMI 2.1 Encoder (PS5 Slim / Newer Boards)",
            platform="PS5",
            category="HDMI / Video",
            package="QFN-80 (Exposed Thermal GND Pad)",
            diagram_kind="qfn80",
            pin_count=80,
            summary=(
                "Factory Realtek HDMI 2.1 encoder found on newer PS5 Slim / EDM-03x/04x/05x boards. "
                "NOR offset 0x1C4062 is set to 0x01 for Realtek. Because replacement RTD2175P chips are harder to source, "
                "shops commonly replace a dead RTD2175P with a Panasonic/Nuvoton MN864739 and patch the 2 MB NOR dump."
            ),
            power_rails=[
                "Same external PS5 board rails as MN864739 (3.3V I/O, 1.8V Core, ~0.9V/1.1V Core, +5V HDMI)",
                "NOR IC Flag (0x1C4062): 0x01 = Realtek RTD2175P, 0xFF = Panasonic/Nuvoton MN864739",
            ],
            common_faults=[
                "White Light / No Display or Instant Shutdown: Identical board checks to MN864739 (caps, chokes, '71' ESD diode).",
                "No Video After Replacing with MN864739: Forgot to patch NOR 0x1C4062 -> 0xFF + 0x1C41FE checksum!",
            ],
            replacements="Replace with Panasonic/Nuvoton MN864739, then use PS5 Tab 4 (2A: Full Patch to MN864739) & re-flash NOR.",
            datasheet_url="https://www.google.com/search?q=RTD2175P+PS5+MN864739+conversion",
            pins=[
                IcPinEntry("VDD_3V3", "VDD 3.3V I/O Caps", "power", "3.15–3.45 V (On)", "VOLT_DC", 3.15, 3.45, "Check decoupling caps around chip"),
                IcPinEntry("VDD_1V8", "VDD 1.8V Rail", "power", "1.75–1.85 V (On)", "VOLT_DC", 1.72, 1.88, "Check for short to GND (<30 Ω suspect)"),
                IcPinEntry("NOR_FLAG", "PS5 NOR Byte 0x1C4062", "ctrl", "0x01 (Realtek) -> 0xFF (MN864739)", "DIOD", None, None, "Patch in PS5 Tab 4 when replacing with MN864739"),
                IcPinEntry("E-Pad", "Center Thermal Ground Pad", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Solid ground solder bond required"),
            ],
        ),
        IcReferenceEntry(
            ic_id="shared_w25q16jv",
            part_number="W25Q16JV",
            title="Winbond 16 Mbit (2 MB) 3.3V SPI NOR Flash",
            platform="Shared",
            category="SPI Flash / Memory",
            package="SOIC-8 (208-mil)",
            diagram_kind="soic8",
            pin_count=8,
            summary=(
                "Standard 2 MB (2,097,152-byte) 3.3V SPI NOR flash used on PlayStation 5 (stores BIOS/EMC IPL, "
                "identity block, HDMI selector byte 0x1C4062, and dual UART error log banks). JEDEC ID: EF 40 15."
            ),
            power_rails=[
                "VCC (Pin 8): 2.7V – 3.6V (Nominal +3.3V ONLY — never apply 5V!)",
                "JEDEC ID: EF 40 15 (3.3V W25Q16JV) — Note: EF 60 15 is 1.8V W25Q16JW (needs 1.8V adapter!)",
            ],
            common_faults=[
                "CH341A Reads FF FF FF or 00 00 00: Reversed Pin 1 clip, poor contact, or Southbridge contention (desolder chip for clean dump).",
                "Double-Read Mismatch: Unstable clip or unmodded 5V CH341A — always verify Read1 == Read2 before erasing.",
                "Missing 3.3V on Pin 8 in Standby: Check 3.3V standby buck regulator & short on 3.3V rail.",
            ],
            replacements="Winbond W25Q16JVSSIQ (3.3V, 208-mil SOIC-8) or compatible 3.3V 16 Mbit SPI NOR.",
            datasheet_url="https://www.winbond.com/hq/support/documentation/downloadV2022.jsp?__locale=en&xmlPath=/support/resources/.content/item/DA00-W25Q16JV.html",
            pins=[
                IcPinEntry("1", "/CS (Chip Select)", "ctrl", "0.40–0.85 V (Diode)", "DIOD", 0.35, 0.90, "Active-low SPI Chip Select (Pin 1 dot)"),
                IcPinEntry("2", "DO (MISO / IO1)", "data", "0.40–0.85 V (Diode)", "DIOD", 0.35, 0.90, "Serial Data Output to host / CH341A"),
                IcPinEntry("3", "/WP (Write Protect / IO2)", "ctrl", "0.40–0.85 V (Diode)", "DIOD", 0.35, 0.90, "Tied high (3.3V) for normal writes"),
                IcPinEntry("4", "GND", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground reference"),
                IcPinEntry("5", "DI (MOSI / IO0)", "data", "0.40–0.85 V (Diode)", "DIOD", 0.35, 0.90, "Serial Data Input from host / CH341A"),
                IcPinEntry("6", "CLK (SPI Clock)", "ctrl", "0.40–0.85 V (Diode)", "DIOD", 0.35, 0.90, "SPI Clock (up to 133 MHz)"),
                IcPinEntry("7", "/HOLD (/RESET / IO3)", "ctrl", "0.40–0.85 V (Diode)", "DIOD", 0.35, 0.90, "Tied high (3.3V) during SPI programming"),
                IcPinEntry("8", "VCC (+3.3V)", "power", "3.15–3.45 V (Stby) / 0.35–0.65 V Diod", "VOLT_DC", 3.15, 3.45, "3.3V supply (never 5V!)"),
            ],
        ),
        IcReferenceEntry(
            ic_id="ps5_da9081",
            part_number="DA9081 / RT5127",
            title="Dialog DA9081 / Richtek RT5127 PS5 SSD PMIC (Interchangeable)",
            platform="PS5",
            category="Power / PMIC",
            package="QFN (PS5 SSD PMIC — DA9081 ↔ RT5127 Interchangeable)",
            diagram_kind="pmic_block",
            pin_count=0,
            summary=(
                "Multi-channel PS5 SSD Power Management IC — Dialog/Renesas DA9081 and Richtek RT5127 are directly "
                "interchangeable on PS5 motherboards. Supplied by 5V Input (via 2R2 resistor & input caps) and enabled "
                "by a 3.3V Power-On ONLY Enable signal, it generates all five Power-On ONLY SSD rails: 0.8V (SSD Controller, "
                "50–70 Ω = OK), 1.2V (SSD DDR4 Cache), 1.2V (SSD Memory Modules), 1.8V (SSD Controller), and 2.5V (SSD Memory Modules)."
            ),
            power_rails=[
                "5V_IN (Input): +5.0V Input via 2R2 resistor & input caps (also secondary 5V input side)",
                "EN_3V3 (Enable): +3.3V Enable — Power-On ONLY",
                "V0P8_CTRL: +0.8V -> SSD Controller — Power-On ONLY (unpowered resistance 50–70 Ω = OK)",
                "V1P2_DDR4: +1.2V -> SSD DDR4 Cache — Power-On ONLY",
                "V1P2_NAND: +1.2V -> SSD Memory Modules (NAND) — Power-On ONLY",
                "V1P8_CTRL: +1.8V -> SSD Controller — Power-On ONLY",
                "V2P5_NAND: +2.5V -> SSD Memory Modules (NAND) — Power-On ONLY",
            ],
            common_faults=[
                "1-Beep / Instant Shutoff / UART 80801101 (SSD Controller Fault): Verify 5V_IN (2R2 resistor), EN_3V3 during power-on, and all five Power-On ONLY output rails.",
                "Shorted 0.8V SSD Controller Rail: Unpowered resistance of 50–70 Ω to GND is NORMAL; < 5 Ω indicates a shorted SSD controller or decoupling cap.",
                "Missing All Outputs with 5V_IN Present: Check EN_3V3 pad (3.3V Power-On ONLY) — if EN_3V3 is high and outputs stay 0V, DA9081/RT5127 is bad or an output rail is shorted.",
                "Blown / High-Resistance 2R2 Resistor: Check 5V on both sides of the 2R2 input resistor before replacing the PMIC.",
            ],
            replacements="Dialog/Renesas DA9081 and Richtek RT5127 are direct drop-in interchangeable PS5 SSD PMICs.",
            datasheet_url="https://www.google.com/search?q=DA9081+RT5127+PS5+SSD+PMIC+voltages",
            pins=[
                IcPinEntry("5V_IN", "5.0V Input Supply (Input Cap / 2R2)", "power", "4.80–5.25 V (Input)", "VOLT_DC", 4.75, 5.25, "Bottom pad of large vertical 5V input cap next to 2R2 resistor (also secondary 5V caps on right)"),
                IcPinEntry("EN_3V3", "3.3V Enable (Power-On ONLY)", "ctrl", "2.80–3.50 V (Power-On ONLY)", "VOLT_DC", 2.70, 3.60, "Left pad of 0402 cap on 3.3V Enable trace (same node as bare copper test pad directly above it)"),
                IcPinEntry("V0P8_CTRL", "0.8V -> SSD Controller (50–70 Ω = OK)", "power", "0.75–0.85 V (Power-On ONLY)", "VOLT_DC", 0.72, 0.88, "Right (+) pad of the 3 stacked upper-left output caps; 50–70 Ω to GND unpowered is OK"),
                IcPinEntry("V1P2_DDR4", "1.2V -> SSD DDR4 Cache", "power", "1.14–1.26 V (Power-On ONLY)", "VOLT_DC", 1.12, 1.28, "Left (+) pad of the 2 stacked upper-right output caps; Power-On ONLY"),
                IcPinEntry("V1P2_NAND", "1.2V -> SSD Memory Modules", "power", "1.14–1.26 V (Power-On ONLY)", "VOLT_DC", 1.12, 1.28, "Top (+) pad of the 2 vertical bottom-left output caps; Power-On ONLY"),
                IcPinEntry("V1P8_CTRL", "1.8V -> SSD Controller", "power", "1.72–1.88 V (Power-On ONLY)", "VOLT_DC", 1.70, 1.90, "Left (+) pad of the horizontal bottom-center output cap; Power-On ONLY"),
                IcPinEntry("V2P5_NAND", "2.5V -> SSD Memory Modules", "power", "2.38–2.62 V (Power-On ONLY)", "VOLT_DC", 2.35, 2.65, "Left (+) pad of the 2 stacked lower-right output caps; Power-On ONLY"),
            ],
            reference_image="ic_da9081_rt5127.jpg",
            reference_pins={
                "5V_IN": (0.340, 0.625),
                "EN_3V3": (0.686, 0.420),
                "V0P8_CTRL": (0.340, 0.228),
                "V1P2_DDR4": (0.644, 0.175),
                "V1P2_NAND": (0.436, 0.842),
                "V1P8_CTRL": (0.522, 0.813),
                "V2P5_NAND": (0.709, 0.704),
            },
        ),
        IcReferenceEntry(
            ic_id="ps5_tlv62090",
            part_number="TLV62090",
            title="TI 3A Buck Converter (PS5 1.8V HDMI / Southbridge Rail)",
            platform="PS5",
            category="Power / PMIC",
            package="VQFN-16 (3 mm × 3 mm)",
            diagram_kind="pmic_block",
            pin_count=16,
            summary=(
                "High-efficiency 3A step-down converter (2.5V–6V input) commonly used on PS5 boards (reverse side near "
                "Southbridge) to generate the 1.8V rail supplying the MN864739 HDMI encoder and Southbridge logic."
            ),
            power_rails=[
                "VIN: 5.0V (or 3.3V depending on rail instance; rated 2.5V–6.0V)",
                "VOUT: 1.80V regulated output (check inductor output > 30 Ω to GND when unpowered)",
            ],
            common_faults=[
                "Missing 1.8V on MN864739 / UART 80810001: Check VIN, EN, and output inductor resistance to GND.",
                "Shorted Output Rail: Remove output inductor or inject <=1V current-limited to isolate TLV62090 vs MN864739 vs cap.",
            ],
            replacements="Texas Instruments TLV62090RGTR (VQFN-16, off-the-shelf part).",
            datasheet_url="https://www.ti.com/lit/ds/symlink/tlv62090.pdf",
            pins=[
                IcPinEntry("VIN", "PVIN / AVIN Input Supply", "power", "4.80–5.25 V (or 3.3V)", "VOLT_DC", 3.15, 5.25, "Verify clean input voltage before blaming IC"),
                IcPinEntry("VOUT", "1.8V Inductor Output", "power", "1.75–1.85 V (On)", "VOLT_DC", 1.72, 1.88, "Must read > 30 Ω to GND unpowered"),
                IcPinEntry("EN", "Enable Input", "ctrl", "> 1.2 V High", "VOLT_DC", 1.2, 5.25, "Driven high by power sequencing"),
                IcPinEntry("PG", "Power Good Output", "ctrl", "High when VOUT OK", "VOLT_DC", 1.5, 3.5, "Open-drain PGOOD back to Southbridge"),
            ],
        ),
        IcReferenceEntry(
            ic_id="xbox_tdp158",
            part_number="TDP158",
            title="TI 6 Gbps HDMI / TMDS Retimer (Xbox One / One S / One X)",
            platform="Xbox",
            category="HDMI / Video",
            package="WQFN-40 (5 mm × 5 mm, RSB)",
            diagram_kind="qfn40",
            pin_count=40,
            summary=(
                "Texas Instruments 6 Gbps AC-coupled TMDS redriver/retimer used on Xbox One S & Xbox One X "
                "(pin-compatible with SN75DP159). Dual power rails: 3.3V VCC and 1.1V VDD (Pin 40). Exposed thermal "
                "center pad MUST be cleanly soldered to ground."
            ),
            power_rails=[
                "VCC: 3.3V Analog / Interface / HPD Supply",
                "VDD (Pin 40): 1.1V Digital Core Supply",
                "Thermal Center Pad (E-Pad): Mandatory GND connection",
            ],
            common_faults=[
                "No Video / Stuck at 640x480: Classic failed TDP158 after HDMI port damage or ESD surge.",
                "No Video After Replacement: Check 3.3V VCC, 1.1V VDD (Pin 40), HPD_SNK (Pin 28) -> HPD_SRC (Pin 3), and E-Pad GND bond.",
                "Cold Joints on Corner Pins: 0.4 mm pitch WQFN-40 requires gentle flux + reflow tap test.",
            ],
            replacements="TI TDP158RSBR (WQFN-40) or pin-compatible TI SN75DP159RSBR.",
            datasheet_url="https://www.ti.com/lit/ds/symlink/tdp158.pdf",
            pins=[
                IcPinEntry("3", "HPD_SRC (HPD Output to APU/SB)", "ctrl", "~3.3 V when TV plugged", "VOLT_DC", 2.8, 3.5, "Mirrors HPD_SNK when VCC > 3V"),
                IcPinEntry("28", "HPD_SNK (HPD Input from HDMI Port)", "ctrl", "0.45–0.78 V (Diode)", "DIOD", 0.45, 0.78, "Connects to HDMI Pin 19 via ESD protection"),
                IcPinEntry("38", "SCL_SRC (Source DDC Clock)", "ctrl", "GND in default snoop mode", "DIOD", 0.0, 0.80, "Tied to GND in snoop mode per TI spec"),
                IcPinEntry("39", "SDA_SRC (Source DDC Data)", "ctrl", "GND in default snoop mode", "DIOD", 0.0, 0.80, "Tied to GND in snoop mode per TI spec"),
                IcPinEntry("40", "VDD (+1.1V Digital Core)", "power", "1.05–1.18 V (On)", "VOLT_DC", 1.02, 1.18, "Core 1.1V supply rail — check decoupling cap"),
                IcPinEntry("VCC_3V3", "VCC (+3.3V Supply Rails)", "power", "3.15–3.45 V (On)", "VOLT_DC", 3.15, 3.45, "Powers I/O, control, and HPD translator"),
                IcPinEntry("E-Pad", "Center Thermal Ground Pad", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Mandatory GND return — reflow evenly"),
            ],
        ),
        IcReferenceEntry(
            ic_id="xbox_nb7nq621m",
            part_number="NB7NQ621M",
            title="onsemi 12 Gbps HDMI 2.1 Linear Redriver (Xbox Series X | S)",
            platform="Xbox",
            category="HDMI / Video",
            package="QFN-38 (Exposed Thermal GND Pad)",
            diagram_kind="qfn38",
            pin_count=38,
            summary=(
                "onsemi 3.3V quad-channel HDMI 2.1 (12 Gbps FRL / 6 Gbps TMDS) linear redriver / level shifter "
                "used on Xbox Series X & Series S motherboards. Works alongside the nearby U21 ESD protection IC."
            ),
            power_rails=[
                "VCC: 3.3V (±5%, 3.13V – 3.47V) across all VCC supply pins",
                "Center Thermal Pad (E-Pad): Mandatory GND connection",
            ],
            common_faults=[
                "No Display After HDMI Port Repair: Check U21 ESD booster/protection chip & 3.3V VCC trace continuity.",
                "Black Screen / Flickering / 4K Dropout: Failed NB7NQ621M or missing 0.1 µF AC coupling cap on RX/TX lanes.",
                "Pin 18 / 19 OL at HDMI Port: Inspect ESD IC (U21) and broken traces behind HDMI port.",
            ],
            replacements="onsemi NB7NQ621MMUTXG (QFN-38) — verify Pin 1 dot orientation carefully before reflow.",
            datasheet_url="https://www.onsemi.com/products/interfaces/redrivers-retimers/nb7nq621m",
            pins=[
                IcPinEntry("VCC_3V3", "VCC (+3.3V Supply Pins)", "power", "3.13–3.47 V (On)", "VOLT_DC", 3.13, 3.47, "Verify 3.3V reaches all VCC decoupling caps"),
                IcPinEntry("HPD_SNK", "HPD_SNK (From HDMI Pin 19)", "ctrl", "0.45–0.78 V (Diode)", "DIOD", 0.45, 0.78, "Check continuity through U21 ESD protection"),
                IcPinEntry("HPD_SRC", "HPD_SRC (3.3V to SoC/SB)", "ctrl", "~3.3 V when TV plugged", "VOLT_DC", 2.8, 3.5, "Level-shifted 5V -> 3.3V HPD output"),
                IcPinEntry("DDC_I2C", "SDA / SCL (DDC / Control)", "ctrl", "0.45–0.75 V (Diode)", "DIOD", 0.45, 0.75, "Broken DDC causes 640x480 low-res lock"),
                IcPinEntry("RX_TX", "Channels A–D (RX/TX Pairs)", "data", "0.65–0.90 V (Diode, Δ<25 mV)", "DIOD", 0.65, 0.90, "4 high-speed differential pairs (AC coupled)"),
                IcPinEntry("E-Pad", "Center Thermal Ground Pad", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Must be cleanly soldered to ground plane"),
            ],
        ),
        IcReferenceEntry(
            ic_id="switch_m92t36",
            part_number="M92T36",
            title="ROHM USB-C Power Delivery (PD) & Power Control IC (All Switch Models)",
            platform="Switch",
            category="Power / USB-C PD",
            package="QFN-40 (Exposed Thermal GND Pad)",
            diagram_kind="qfn40",
            pin_count=40,
            summary=(
                "The #1 most frequently replaced IC on Nintendo Switch (V1/V2, Lite, OLED). Negotiates 5V/15V "
                "USB-C Power Delivery over CC1/CC2, manages VBUS power switching, and provides internal 3.3V/1.8V "
                "housekeeping rails. Frequently damaged by third-party chargers or shorted USB-C pins."
            ),
            power_rails=[
                "VBUS: 5V initial -> 15V after USB-PD handshake",
                "Pin 5 / Pin 6 Cap (3.3V): Classic short checkpoint — 0.000V in diode mode = dead M92T36",
                "1.8V LDO / I2C pull-up & VSYS (~3.8–4.2V) system rail",
                "Center Thermal Pad (E-Pad): Mandatory GND bond",
            ],
            common_faults=[
                "Error 2101-0001 on Boot: #1 signature of failed M92T36 or open I2C/power pad underneath.",
                "5V @ 0.40–0.46A Stuck (No Fast Charge / No Boot): Dead M92T36 failing 15V PD negotiation.",
                "0.00A / Dead Short on Pin 5/6 3.3V Cap: Remove M92T36 and re-test 3.3V cap before installing replacement.",
                "Only Charges One Orientation: Check CC1 / CC2 diode drops and USB-C connector legs.",
            ],
            replacements="ROHM M92T36 (QFN-40) — direct drop-in across Switch V1, V2, Lite, and OLED (verify Pin 1 dot!).",
            datasheet_url="https://www.google.com/search?q=M92T36+Nintendo+Switch+pinout+short+caps",
            pins=[
                IcPinEntry("5", "3V3_CAP (Pin 5/6 Classic Short Cap)", "power", "0.35–0.62 V (Diode)", "DIOD", 0.35, 0.62, "First cap to probe on every no-power Switch — dead short = M92T36"),
                IcPinEntry("6", "3V3_OUT (3.3V Regulated Rail)", "power", "3.20–3.40 V (On) / 0.35–0.62 V (Diode)", "DIOD", 0.35, 0.62, "Tied to Pin 5 decoupling cap"),
                IcPinEntry("18", "VBUS_SENSE / IN (USB-C Power)", "power", "0.42–0.62 V (Diode)", "DIOD", 0.42, 0.62, "Check USB-C input fuse if OL"),
                IcPinEntry("29", "CC1 (USB-PD Config Channel 1)", "ctrl", "0.44–0.60 V (Diode)", "DIOD", 0.44, 0.60, "Short/open blocks 15V PD handshake"),
                IcPinEntry("30", "CC2 (USB-PD Config Channel 2)", "ctrl", "0.44–0.60 V (Diode)", "DIOD", 0.44, 0.60, "Short/open causes one-sided charging"),
                IcPinEntry("35", "I2C_SDA (System Bus to SoC)", "ctrl", "0.32–0.58 V (Diode)", "DIOD", 0.32, 0.58, "Open/corrupt I2C triggers Error 2101-0001"),
                IcPinEntry("36", "I2C_SCL (System Bus to SoC)", "ctrl", "0.32–0.58 V (Diode)", "DIOD", 0.32, 0.58, "Open/corrupt I2C triggers Error 2101-0001"),
                IcPinEntry("39", "VSYS_IN (System Bus Feed)", "power", "0.30–0.55 V (Diode)", "DIOD", 0.30, 0.55, "Connects to BQ24193 VSYS rail"),
                IcPinEntry("E-Pad", "Center Thermal Ground Pad", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Wick excess solder so perimeter pins sit flat"),
            ],
        ),
        IcReferenceEntry(
            ic_id="switch_bq24193",
            part_number="BQ24193",
            title="TI Single-Cell Li-Ion Battery Charger & VSYS Power-Path IC (Switch)",
            platform="Switch",
            category="Power / Charger",
            package="WQFN-24 (4x4 mm, Exposed GND Pad)",
            diagram_kind="pmic_block",
            pin_count=24,
            summary=(
                "Texas Instruments I2C-controlled 4.5A switch-mode Li-Ion charger with Narrow VDC (NVDC) power-path "
                "management. Converts 5V–15V VBUS into VSYS (~3.8–4.2V) and charges the 1S battery (VBAT)."
            ),
            power_rails=[
                "VBUS (Pin 1, 24): 5V / 15V charger input",
                "VSYS (Pin 15, 16 via SW coil): Main ~3.8–4.2V system rail powering MAX77620 PMIC",
                "VBAT (Pin 13, 14): Battery terminal (3.2–4.2V)",
                "REGN (Pin 22): Internal ~4.8–5.0V LDO (drives MOSFET gates when VBUS present)",
            ],
            common_faults=[
                "Slow Charging (0.45A) / Battery Drains While Plugged In: Failed BQ24193 or blown BATFET.",
                "Short on VSYS Coil: Inject 1V limited current or lift BQ24193 / MAX77620 to isolate.",
                "No Battery Icon / Stuck at 0%: Check BQ24193 + MAX17050 fuel gauge and battery thermistor (TS).",
            ],
            replacements="TI BQ24193RGER (WQFN-24) — identical across Switch V1, V2, Lite, and OLED.",
            datasheet_url="https://www.ti.com/lit/ds/symlink/bq24193.pdf",
            pins=[
                IcPinEntry("VBUS", "Pin 1/24 — VBUS Input", "power", "0.42–0.62 V (Diode)", "DIOD", 0.42, 0.62, "Input from USB-C / M92T36 power FET"),
                IcPinEntry("VSYS", "Pin 15/16 — VSYS Main Rail (Inductor)", "power", "0.30–0.55 V (Diode)", "DIOD", 0.30, 0.55, "Main system rail feeding MAX77620 PMIC"),
                IcPinEntry("VBAT", "Pin 13/14 — Battery Positive", "power", "0.32–0.58 V (Diode)", "DIOD", 0.32, 0.58, "Check continuity to battery connector +"),
                IcPinEntry("SW", "Pin 19/20 — Buck Switch Node", "power", "0.30–0.55 V (Diode)", "DIOD", 0.30, 0.55, "Connected to large gray 2R2/1R0 inductor"),
                IcPinEntry("REGN", "Pin 22 — Internal 5V Gate LDO", "power", "~4.8–5.0 V when VBUS on", "VOLT_DC", 4.4, 5.3, "Check REGN cap for short to GND"),
                IcPinEntry("I2C", "Pin 5/6 — SCL / SDA", "ctrl", "0.32–0.58 V (Diode)", "DIOD", 0.32, 0.58, "Communicates charge status to SoC"),
                IcPinEntry("E-Pad", "Center Thermal Ground Pad", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Solid GND bond required for 4.5A charging"),
            ],
        ),
        IcReferenceEntry(
            ic_id="switch_p13usb",
            part_number="P13USB",
            title="Pericom PI3USB30532 USB 3.0 / DisplayPort Alt-Mode Matrix Switch (Switch V1/V2/OLED)",
            platform="Switch",
            category="Video / USB-C Mux",
            package="QFN-40 (Exposed Thermal GND Pad)",
            diagram_kind="qfn40",
            pin_count=40,
            summary=(
                "High-speed 6:4 USB 3.0 + DisplayPort Alt-Mode crosspoint switch used on Switch V1/V2 and OLED "
                "(not installed on Switch Lite). Routes dock video out of the USB-C port; when internally shorted, "
                "it drags down 3.3V and causes No Power (0.42A stuck) or No TV Dock Output."
            ),
            power_rails=[
                "VDD (3.3V): Check the signature large decoupling cap directly above P13USB",
                "Center Thermal Pad (E-Pad): Ground",
            ],
            common_faults=[
                "No Dock Video (Green Dock LED Solid or Flashing): Check 4 EMI filters between USB-C & P13USB, then replace P13USB.",
                "Shorted Filter Cap Above P13USB: Dead P13USB pulling 3.3V rail to ground (console stuck at 0.42A or dead).",
                "No PC USB Detection (RCM/Normal) After USB-C Swap: Check P13USB and dual-line EMI chokes.",
            ],
            replacements="Diodes/Pericom PI3USB30532ZLE (QFN-40) — marked 'P13USB'. Not present on Switch Lite.",
            datasheet_url="https://www.diodes.com/assets/Datasheets/PI3USB30532.pdf",
            pins=[
                IcPinEntry("VDD_3V3", "3.3V Supply (Signature Cap Above IC)", "power", "0.35–0.65 V (Diode)", "DIOD", 0.35, 0.65, "First cap to check for P13USB short!"),
                IcPinEntry("TX_RX", "USB-C SuperSpeed / DP Lanes (via 4 EMI Filters)", "data", "0.32–0.54 V (Diode)", "DIOD", 0.32, 0.54, "Check continuity across all 4 tiny choke filters"),
                IcPinEntry("SBU", "SBU1 / SBU2 (DisplayPort AUX)", "data", "0.50–0.74 V (Diode)", "DIOD", 0.50, 0.74, "Open AUX line prevents TV dock handshake"),
                IcPinEntry("I2C", "SDA / SCL Control Bus", "ctrl", "0.32–0.58 V (Diode)", "DIOD", 0.32, 0.58, "Configures USB3 vs DP Alt-Mode mux"),
                IcPinEntry("E-Pad", "Center Thermal Ground Pad", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "High-speed ground reference"),
            ],
        ),
        IcReferenceEntry(
            ic_id="switch_max77620",
            part_number="MAX77620",
            title="Maxim Multi-Channel Main PMIC (Switch V1/V2/Lite/OLED)",
            platform="Switch",
            category="Power / PMIC",
            package="WLP-81 / BGA (Under/Beside Shield)",
            diagram_kind="pmic_block",
            pin_count=81,
            summary=(
                "Main Power Management IC powering the NVIDIA Tegra X1/X1+ SoC, LPDDR4 memory, 3.3V and 1.8V system "
                "rails, and multiple LDOs from the BQ24193 VSYS bus. Note: MAX77620A/H variants are firmware-configured "
                "for Switch — always order a Switch-compatible MAX77620A/H!"
            ),
            power_rails=[
                "VSYS Input: ~3.8–4.2V from BQ24193",
                "SD0 / SD1 / SD2 / SD3 Buck Rails: 1.8V, 1.35V/1.1V DRAM, SoC rails",
                "3.3V System Rail (powers M92T36, P13USB, Wi-Fi, eMMC)",
            ],
            common_faults=[
                "No Power / Stuck at 0.06–0.15A with Good M92 & BQ: Check MAX77620 buck coils for shorts or missing 1.8V/3.3V.",
                "Shorted Cap Next to MAX77620: Often indicates shorted rail downstream (Wi-Fi/SoC) OR dead MAX77620.",
                "Wrong Replacement Variant: Generic MAX77620 without Nintendo OTP config will NOT boot the Switch!",
            ],
            replacements="Maxim MAX77620A / MAX77620H (Nintendo Switch OTP pre-programmed variant only — NOT blank generic!).",
            datasheet_url="https://www.google.com/search?q=MAX77620A+Nintendo+Switch+PMIC+rails",
            pins=[
                IcPinEntry("VSYS_IN", "VSYS Main Input (From BQ24193)", "power", "0.30–0.55 V (Diode)", "DIOD", 0.30, 0.55, "Must be ~3.8–4.2V with battery/USB connected"),
                IcPinEntry("BUCK_3V3", "3.3V System Rail", "power", "0.32–0.60 V (Diode)", "DIOD", 0.32, 0.60, "Check if pulled low by M92/P13USB/Wi-Fi"),
                IcPinEntry("BUCK_1V8", "1.8V System / I/O Rail", "power", "0.28–0.55 V (Diode)", "DIOD", 0.28, 0.55, "Powers Tegra I/O, eMMC VCCQ, audio, Wi-Fi"),
                IcPinEntry("DRAM_1V1", "LPDDR4 Memory Rail (1.1V–1.35V)", "power", "0.08–0.35 V (Diode)", "DIOD", 0.08, 0.35, "Dead short (<0.02V) = shorted RAM or SoC"),
                IcPinEntry("CPU_GPU", "SoC Core Buck Rails (via MAX77621)", "power", "0.02–0.12 V (Low Z normal!)", "DIOD", 0.015, 0.15, "Very low diode drop is normal on Tegra core"),
            ],
        ),
        IcReferenceEntry(
            ic_id="switch_max17050",
            part_number="MAX17050",
            title="Maxim ModelGauge m3 Battery Fuel Gauge IC (All Switch Models)",
            platform="Switch",
            category="Power / Fuel Gauge",
            package="WLP-9 (Tiny 3x3 Glass BGA) / TDFN",
            diagram_kind="pmic_block",
            pin_count=9,
            summary=(
                "Tiny glass-package battery fuel gauge positioned near the battery connector. Measures battery voltage "
                "and current across a low-ohm shunt resistor and reports battery % to Horizon OS over I2C."
            ),
            power_rails=[
                "VBAT / BATT: Battery positive (3.2–4.2V)",
                "CSP / CSN: Current-sense resistor terminals",
                "I2C (SDA / SCL): 1.8V I2C bus to SoC",
            ],
            common_faults=[
                "Battery % Stuck at 1% or 100% / Instant Low-Battery Shutdown: Cracked/chipped MAX17050 glass die.",
                "Console Shows Empty Battery Icon Even With Charged Cell: Failed MAX17050 or open sense resistor.",
                "Easily Cracked During Battery Removal: Always use a plastic spudger near the battery connector.",
            ],
            replacements="Maxim MAX17050X+T (WLP-9 BGA) — handle gently; glass package chips easily with metal tweezers.",
            datasheet_url="https://www.analog.com/media/en/technical-documentation/data-sheets/MAX17050.pdf",
            pins=[
                IcPinEntry("BATT", "VBAT Sense Input", "power", "0.32–0.58 V (Diode)", "DIOD", 0.32, 0.58, "Measures battery cell voltage"),
                IcPinEntry("CSN_CSP", "Current Sense Shunt", "ctrl", "<= 0.05 V (Low-Ohm)", "DIOD", 0.0, 0.08, "Check nearby sense resistor for cracks"),
                IcPinEntry("I2C_SDA", "1.8V I2C Data", "ctrl", "0.30–0.58 V (Diode)", "DIOD", 0.30, 0.58, "Open I2C causes bogus battery percentage"),
                IcPinEntry("I2C_SCL", "1.8V I2C Clock", "ctrl", "0.30–0.58 V (Diode)", "DIOD", 0.30, 0.58, "Open I2C causes bogus battery percentage"),
                IcPinEntry("GND", "Ground Ball", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Ground reference"),
            ],
        ),
        IcReferenceEntry(
            ic_id="switch_cyw4356",
            part_number="CYW4356",
            title="Broadcom / Infineon BCM4356 / CYW4356 Wi-Fi + Bluetooth SoC (Switch)",
            platform="Switch",
            category="Wi-Fi / Bluetooth",
            package="WLBGA / BGA (Under RF Shield)",
            diagram_kind="pmic_block",
            pin_count=153,
            summary=(
                "Dual-band 802.11ac Wi-Fi + Bluetooth 4.1 combo IC (BCM4356 / CYW4356). Notorious on Nintendo Switch "
                "for causing the Solid Orange Screen of Death (OSOD) and Error 2107-0445 / 2110-1118 when cracked or "
                "internally shorted."
            ),
            power_rails=[
                "3.3V Wi-Fi Supply (check decoupling caps around RF shield)",
                "1.8V VIO Supply",
            ],
            common_faults=[
                "Solid Orange Screen of Death (OSOD): #1 cause is cracked solder joints or dead BCM4356/CYW4356 (reball or replace).",
                "Error 2107-0445 / 2110-1118: Wi-Fi/BT initialization timeout — reflow/replace CYW4356.",
                "Shorted 3.3V Rail After Drop: Check caps around CYW4356; a dead Wi-Fi IC can prevent the whole Switch from booting.",
            ],
            replacements="Cypress/Infineon CYW4356XKUBG or Broadcom BCM4356XKUBG (reball with 0.30 mm leaded solder balls).",
            datasheet_url="https://www.google.com/search?q=CYW4356+BCM4356+Nintendo+Switch+orange+screen",
            pins=[
                IcPinEntry("VDD_3V3", "3.3V Wi-Fi Power Caps", "power", "0.32–0.60 V (Diode)", "DIOD", 0.32, 0.60, "Shorted cap around RF shield = failed Wi-Fi IC"),
                IcPinEntry("VIO_1V8", "1.8V Digital I/O Rail", "power", "0.28–0.55 V (Diode)", "DIOD", 0.28, 0.55, "Check for short to GND"),
                IcPinEntry("SDIO_BT", "Wi-Fi SDIO / BT UART Bus", "data", "Internal BGA (Reflow/Replace)", "DIOD", None, None, "Cracked BGA balls trigger Orange Screen / 2107-0445"),
                IcPinEntry("GND", "RF Shield / Ground Plane", "gnd", "<= 0.025 V (GND)", "DIOD", 0.0, 0.025, "Shield ground"),
            ],
        ),
    ]


# =============================================================================
# LOCAL ATTACHMENTS & CUSTOM IC PERSISTENCE
# =============================================================================
def _app_data_root() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(local_app) / "PS5_Repair_Toolkit"


def get_ic_attachments_path() -> Path:
    return _app_data_root() / "ic_attachments.json"


def load_ic_attachments() -> dict[str, str]:
    p = get_ic_attachments_path()
    try:
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
    except Exception:
        pass
    return {}


def save_ic_attachment(ic_id: str, file_path: str) -> None:
    data = load_ic_attachments()
    if file_path.strip():
        data[ic_id] = file_path.strip()
    else:
        data.pop(ic_id, None)
    p = get_ic_attachments_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def get_custom_ics_dir() -> Path:
    return _app_data_root() / "ic_library"


def load_custom_ics() -> list[IcReferenceEntry]:
    cdir = get_custom_ics_dir()
    if not cdir.is_dir():
        return []
    out: list[IcReferenceEntry] = []
    for p in sorted(cdir.glob("*.json")):
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            pins = [IcPinEntry(**item) for item in raw.get("pins", [])]
            out.append(
                IcReferenceEntry(
                    ic_id=str(raw["ic_id"]),
                    part_number=str(raw["part_number"]),
                    title=str(raw.get("title", "")),
                    platform=str(raw.get("platform", "Shared")),
                    category=str(raw.get("category", "Custom")),
                    package=str(raw.get("package", "QFN")),
                    diagram_kind=str(raw.get("diagram_kind", "pmic_block")),
                    pin_count=int(raw.get("pin_count", len(pins))),
                    summary=str(raw.get("summary", "")),
                    power_rails=[str(x) for x in raw.get("power_rails", [])],
                    common_faults=[str(x) for x in raw.get("common_faults", [])],
                    replacements=str(raw.get("replacements", "")),
                    datasheet_url=str(raw.get("datasheet_url", "")),
                    pins=pins,
                    is_custom=True,
                )
            )
        except Exception:
            continue
    return out


def save_custom_ic(entry: IcReferenceEntry) -> Path:
    cdir = get_custom_ics_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", entry.ic_id).strip("_") or "custom_ic"
    out = cdir / f"{safe_id}.json"
    payload = asdict(entry)
    payload["is_custom"] = True
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out


def ic_to_dmm_template(entry: IcReferenceEntry) -> DiagnosticChartTemplate:
    """Convert an IC's key bench pins/rails into a live Bench Diagnostics (DMM) chart."""
    points: list[TestPointSpec] = []
    modes_seen: list[str] = []
    for p in entry.pins:
        modes_seen.append(p.mode)
        if p.pin_type == "gnd":
            exp_type = "gnd"
        elif p.min_val is not None or p.max_val is not None:
            exp_type = "range"
        else:
            exp_type = "any"
        points.append(
            TestPointSpec(
                pin_id=p.pin,
                signal=p.name,
                mode=p.mode,
                expected_type=exp_type,
                min_val=p.min_val,
                max_val=p.max_val,
                notes=p.notes or p.expected,
            )
        )
    default_mode = "DIOD" if modes_seen.count("DIOD") >= modes_seen.count("VOLT_DC") else "VOLT_DC"
    ref_photo = get_bundled_ic_photo(entry)
    return DiagnosticChartTemplate(
        template_id=f"ic_{entry.ic_id}",
        name=f"{entry.part_number} — Key Pins / Rails ({entry.platform})",
        platform=entry.platform,
        default_mode=default_mode,
        visual_type="rails",
        probe_instructions=(
            f"{entry.part_number} ({entry.package}): Check Mode column per row — Diode mode with console UNPOWERED "
            "(Red on GND, Black on Pin); DC Volts with AC power connected (Black on GND, Red on Pin)."
        ),
        points=points,
        is_custom=False,
        board_image_path=str(ref_photo) if ref_photo is not None else "",
        board_pins=dict(entry.reference_pins) if (ref_photo is not None and entry.reference_pins) else {},
    )
