"""Offline Xbox One & Series X|S POST / SMC / SP / Retail E-Code diagnostic database."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class XboxCodeInfo:
    code: str
    name: str
    subsystem: str
    severity: str  # "fatal", "thermal", "reset", "hardware", "boot", "retail", "info"
    description: str
    checks: str


# Exact documented Xbox One / Series X|S POST, SMC, SP/PSP & Retail E-Codes
# Sources: community xboxoneresearch/errorcodes & Xbox bench repair references
XBOX_EXACT_CODES: dict[str, XboxCodeInfo] = {
    # -------------------------------------------------------------------------
    # SMC FATAL POWER & HARDWARE CODES (0xE0xx)
    # -------------------------------------------------------------------------
    "E001": XboxCodeInfo(
        "E001",
        "SMC_FATAL_V12",
        "SMC",
        "fatal",
        "Main 12V power rail failure or short circuit.",
        "Test PSU 12V output under load; check main 12V input MOSFETs, fuses, and bulk decoupling caps for short to GND.",
    ),
    "E002": XboxCodeInfo(
        "E002",
        "SMC_FATAL_V5",
        "SMC",
        "fatal",
        "5V standby/system power rail failure.",
        "Measure 5V rail resistance to GND; inspect 5V buck regulator IC, inductor, USB port VBUS shorts, and HDMI 5V boost IC.",
    ),
    "E003": XboxCodeInfo(
        "E003",
        "SMC_FATAL_V3P3_PWRGPA",
        "SMC",
        "fatal",
        "3.3V standby / Power Group A regulator failure.",
        "Check 3.3V rail resistance to GND; inspect 3.3V buck regulator, Southbridge power input, Wi-Fi/RF board, and retimer 3.3V supply.",
    ),
    "E004": XboxCodeInfo(
        "E004",
        "SMC_FATAL_SBPOWERUP2",
        "SMC",
        "fatal",
        "Southbridge power-up stage 2 failed.",
        "Check secondary Southbridge rails (1.8V / 1.1V / 3.3V PG signals) and inspect Southbridge BGA & surrounding passive resistors.",
    ),
    "E005": XboxCodeInfo(
        "E005",
        "SMC_FATAL_CPUGFX_STARTUP_PWRGPB",
        "SMC",
        "fatal",
        "CPU/GFX startup or Power Group B rail failed to come up.",
        "Check V_CPU, V_GFX, V_SOC, and V_DRAM power stages, DrMOS ICs, gate drivers, and PWM controller enable/PGOOD lines.",
    ),
    "E006": XboxCodeInfo(
        "E006",
        "SMC_FATAL_CPUGFX / WIFI_UNRESET",
        "SMC",
        "fatal",
        "CPU/GFX / Power Group B rail fault (Series X|S: V_DRAM1P8, V_SOC1P8, V_SOCPHY) or Wi-Fi unreset failure.",
        "Check V_DRAM1P8, V_SOC1P8, and V_SOCPHY buck regulators/caps (e.g., Series X U681/U7/U129/U57) and test with Wi-Fi board disconnected.",
    ),
    "E007": XboxCodeInfo(
        "E007",
        "SMC_FATAL_FAN_STARTUP",
        "SMC",
        "fatal",
        "Cooling fan failed to spin up or tach signal missing at startup.",
        "Verify fan connector seating, 12V/PWM/Tach pins, fan motor resistance, and fan control MOSFET/resistors.",
    ),
    "E008": XboxCodeInfo(
        "E008",
        "SMC_FATAL_SBPOWERUP1",
        "SMC",
        "fatal",
        "Southbridge power-up stage 1 failed.",
        "Check standby rails feeding the Southbridge (V3P3_STBY, V1P8_STBY, V1P1_STBY) and 25 MHz crystal oscillator.",
    ),
    "E009": XboxCodeInfo(
        "E009",
        "SMC_FATAL_UNKNOWN",
        "SMC",
        "fatal",
        "Unclassified SMC fatal power or hardware shutdown.",
        "Check all standby and main power rails for brief shorts or missing PGOOD signals; inspect for liquid damage or missing SMDs.",
    ),
    "E00A": XboxCodeInfo(
        "E00A",
        "SMC_FATAL_FAN_RUN",
        "SMC",
        "fatal",
        "Cooling fan stopped or lost tach feedback while running.",
        "Test fan under external 12V/PWM, inspect fan header solder joints, and check tach pull-up line to Southbridge.",
    ),
    "E010": XboxCodeInfo(
        "E010",
        "SMC_FATAL_POWER_STABILIZE_RETRY",
        "SMC",
        "fatal",
        "Power rail stabilization retries exhausted during power-on.",
        "Use oscilloscope/multimeter to watch PGOOD and VRM rails during power-on pulse; check PSU stability and VRM controller.",
    ),
    "E011": XboxCodeInfo(
        "E011",
        "SMC_THERMAL_OVERTEMP_THRESHOLD",
        "SMC",
        "thermal",
        "Thermal over-temperature threshold breached.",
        "Check APU thermal paste/heatsink clamp pressure, fan operation, and TMP/thermal diode lines between APU and Southbridge.",
    ),
    "E046": XboxCodeInfo(
        "E046",
        "SMC_FATAL_GFXCPU_I2C_UNREACHABLE",
        "SMC",
        "fatal",
        "SMC cannot communicate with CPU/GPU VRM controller over I2C.",
        "Check I2C SDA/SCL pull-up resistors and continuity between Southbridge and main VRM PWM controller (e.g., NCP81227/XDPE/MP2888).",
    ),
    "E04B": XboxCodeInfo(
        "E04B",
        "SMC_FATAL_MEMIOCD",
        "SMC",
        "fatal",
        "Memory I/O power controller (V_MEMIO / V_MEMPHY) fatal fault.",
        "Inspect memory VRM controller, phase MOSFETs, feedback resistors, and check V_MEMIO rail for low-ohm short.",
    ),
    "E081": XboxCodeInfo(
        "E081",
        "SMC_FATAL_V12_HW_FAILURE",
        "SMC",
        "fatal",
        "12V rail hardware failure detected by SMC.",
        "Check 12V input path, high-side VRM MOSFETs (shorted drain-to-source), and PSU 12V rail.",
    ),
    "E082": XboxCodeInfo(
        "E082",
        "SMC_FATAL_V5_HW_FAILURE",
        "SMC",
        "fatal",
        "5V rail hardware failure detected by SMC.",
        "Check 5V regulator IC, Schottky/MOSFET switches, USB ports, and rear I/O ESD protection diodes.",
    ),
    "E083": XboxCodeInfo(
        "E083",
        "SMC_FATAL_V3P3_HW_FAILURE",
        "SMC",
        "fatal",
        "3.3V rail hardware failure detected by SMC.",
        "Inject limited current (<=1V) if shorted; check 3.3V buck IC, Ethernet/Wi-Fi IC, HDMI retimer, and Southbridge.",
    ),
    "E084": XboxCodeInfo(
        "E084",
        "SMC_FATAL_CPUGFX_HW_FAILURE",
        "SMC",
        "fatal",
        "CPU/GFX VRM hardware failure detected by SMC.",
        "Check each CPU/GFX DrMOS phase for shorted high-side/low-side FETs and inspect VRM controller VCC/EN pins.",
    ),
    "E085": XboxCodeInfo(
        "E085",
        "SMC_FATAL_WIFI_HW_FAILURE",
        "SMC",
        "fatal",
        "Wi-Fi / Bluetooth module hardware fault.",
        "Disconnect Wi-Fi/BT daughterboard or inspect board-to-board connector and 3.3V power feed.",
    ),
    "E086": XboxCodeInfo(
        "E086",
        "SMC_FATAL_WIFI_UNRESET",
        "SMC",
        "fatal",
        "Wi-Fi module failed to release from reset.",
        "Test without Wi-Fi board attached; check reset line and 3.3V regulator feeding the Wi-Fi module.",
    ),
    "E092": XboxCodeInfo(
        "E092",
        "SMC_FATAL_V_MEMIO",
        "SMC",
        "fatal",
        "Memory I/O voltage rail (V_MEMIO) failure.",
        "Check V_MEMIO buck regulator (e.g., U32 / U480 on Series X), inductor, feedback divider, and GDDR6 power pins for shorts.",
    ),
    # -------------------------------------------------------------------------
    # SMC THERMAL CODES (0xE4xx)
    # -------------------------------------------------------------------------
    "E421": XboxCodeInfo(
        "E421",
        "SMC_THERMAL_21",
        "SMC",
        "thermal",
        "APU-to-Southbridge thermal trip (sensor 21).",
        "Check heatsink contact/thermal paste, inspect thermal sensor lines & resistors, or suspect cracked APU/Southbridge solder balls.",
    ),
    "E422": XboxCodeInfo(
        "E422",
        "SMC_THERMAL_22",
        "SMC",
        "thermal",
        "APU/Board thermal trip (sensor 22).",
        "Inspect thermal pads/paste, check board thermistors and Southbridge ADC thermal sense lines for open/shorted resistors.",
    ),
    # -------------------------------------------------------------------------
    # SMC RESET / TIMEOUT CODES (0xEAxx)
    # -------------------------------------------------------------------------
    "EA01": XboxCodeInfo(
        "EA01",
        "SMC_RESET_PSPACK_MISSING",
        "SMC",
        "reset",
        "Platform Security Processor (PSP) acknowledgment missing during boot.",
        "Verify APU core/SOC rails come up cleanly, check APU-to-Southbridge clock/reset lines, and inspect SPI/NOR or SSD connectivity.",
    ),
    "EA02": XboxCodeInfo(
        "EA02",
        "SMC_RESET_FATAL_THERMAL_PENDING",
        "SMC",
        "thermal",
        "Reset triggered due to pending fatal thermal event.",
        "Check thermal shutdown history, cooling fan, heatsink contact, and temperature sense circuit.",
    ),
    "EA03": XboxCodeInfo(
        "EA03",
        "SMC_RESET_TIMEOUT",
        "SMC",
        "reset",
        "SMC boot sequence watchdog timeout.",
        "Look at the immediately preceding POST code to identify which rail, RAM bank, or storage step hung.",
    ),
    "EA04": XboxCodeInfo(
        "EA04",
        "SMC_RESET_PIMACK_FAIL",
        "SMC",
        "reset",
        "Power/Interface Management acknowledgment failed.",
        "Check Southbridge-to-APU handshake lines, standby/main clocks, and power-good sequencing.",
    ),
    # -------------------------------------------------------------------------
    # SECURITY PROCESSOR (SP / PSP) & HARDWARE INIT CODES
    # -------------------------------------------------------------------------
    "00B1": XboxCodeInfo(
        "00B1",
        "SP_SVID_MISS",
        "SP / PSP",
        "hardware",
        "SVID communication failure between APU and main VRM power controller.",
        "Check SVID CLK/DATA/ALERT resistors (e.g., Series X R288, R219, R220, R808) and main VRM controller IC (e.g., U57).",
    ),
    "01A3": XboxCodeInfo(
        "01A3",
        "SP_DECRYPT_2",
        "SP / PSP",
        "hardware",
        "Boot decryption / authentication failure (often SSD raw 1 GB partition or storage fault).",
        "Inspect internal NVMe SSD (Series X|S) or HDD (Xbox One), verify unique raw 1 GB security partition clone, and check PCIe coupling caps.",
    ),
    "AA00": XboxCodeInfo(
        "AA00",
        "SP_RAM_ERR_BANK_0",
        "SP / PSP",
        "hardware",
        "Memory training / communication failure on RAM bank 0.",
        "Inspect GDDR6/DDR3 chip for bank 0, check V_MEM/V_MEMIO rails, or suspect cracked solder balls under RAM or APU.",
    ),
    "AA01": XboxCodeInfo(
        "AA01",
        "SP_RAM_ERR_BANK_E / 1",
        "SP / PSP",
        "hardware",
        "Memory training / communication failure on RAM bank (commonly Bank E / 1).",
        "Check GDDR6 chip & surrounding termination resistors for the reported bank, check V_MEM rails, or reball/replace faulty RAM IC.",
    ),
    "AA02": XboxCodeInfo(
        "AA02",
        "SP_RAM_ERR_BANK_2",
        "SP / PSP",
        "hardware",
        "Memory training / communication failure on RAM bank 2.",
        "Inspect GDDR6 chip for bank 2, verify memory power rails, and check for knocked-off SMD caps/resistors around the IC.",
    ),
    "AA03": XboxCodeInfo(
        "AA03",
        "SP_RAM_ERR_BANK_3",
        "SP / PSP",
        "hardware",
        "Memory training / communication failure on RAM bank 3.",
        "Inspect GDDR6 chip for bank 3 and check memory VRM/APU solder joints.",
    ),
    # -------------------------------------------------------------------------
    # RETAIL ON-SCREEN XBOX ERROR CODES (E100 - E308)
    # -------------------------------------------------------------------------
    "E100": XboxCodeInfo(
        "E100",
        "RETAIL_E100_HW_UPDATE_FAIL",
        "Retail E-Code",
        "retail",
        "Hardware/update authentication failure (frequently optical drive daughterboard mismatch on disc consoles, or SSD/flash failure).",
        "On disc consoles verify original paired Blu-ray daughterboard is connected; check SSD health/raw partition & run OSU1.",
    ),
    "E101": XboxCodeInfo(
        "E101",
        "RETAIL_E101_OSU_APPLY_FAIL",
        "Retail E-Code",
        "retail",
        "Offline System Update (OSU) failed to apply (version mismatch or unreadable storage).",
        "Confirm OSU1 is newer than or equal to console OS build (Insider consoles require newer build); if still failing, test/replace SSD/HDD.",
    ),
    "E102": XboxCodeInfo(
        "E102",
        "RETAIL_E102_OS_BOOT_FAIL",
        "Retail E-Code",
        "retail",
        "Console failed to load OS from internal storage.",
        "Try Factory Reset + OSU1 via Startup Troubleshooter (Pair + Power). Recurring E102 strongly indicates failing SSD/HDD.",
    ),
    "E105": XboxCodeInfo(
        "E105",
        "RETAIL_E105_STORAGE_IO_FAIL",
        "Retail E-Code",
        "retail",
        "Local storage read/write failure during boot or game launch.",
        "Classic failing internal HDD (Xbox One) or degraded NVMe SSD (Series X|S). Back up Raw 1 GB partition immediately before SSD dies.",
    ),
    "E106": XboxCodeInfo(
        "E106",
        "RETAIL_E106_OS_VERSION_MISMATCH",
        "Retail E-Code",
        "retail",
        "OS partition corrupt or out-of-sync with flash/recovery version.",
        "Apply latest OSU1 via NTFS USB ($SystemUpdate). If E106 persists after OSU, test internal storage drive health.",
    ),
    "E200": XboxCodeInfo(
        "E200",
        "RETAIL_E200_STARTUP_UPDATE_ERR",
        "Retail E-Code",
        "retail",
        "Generic startup or system update verification failure.",
        "Power cycle and run Startup Troubleshooter -> Reset or OSU1. Persistent E200 points to failing internal SSD/HDD or bad sectors.",
    ),
    "E203": XboxCodeInfo(
        "E203",
        "RETAIL_E203_UPDATE_PACKAGE_ERR",
        "Retail E-Code",
        "retail",
        "Error unpacking or verifying system update manifest/package.",
        "Re-download fresh OSU1 onto a known-good NTFS USB drive; if persistent, check internal storage drive SMART/bad blocks.",
    ),
    "E204": XboxCodeInfo(
        "E204",
        "RETAIL_E204_UPDATE_RETRY_ERR",
        "Retail E-Code",
        "retail",
        "System update interrupted or failed to commit.",
        "Run Offline System Update (OSU1) and test internal storage drive if error loops.",
    ),
    "E205": XboxCodeInfo(
        "E205",
        "RETAIL_E205_SYSTEM_FILE_ERR",
        "Retail E-Code",
        "retail",
        "System OS container/file verification error.",
        "Perform Factory Reset or OSU1; check SSD/HDD health if error recurs.",
    ),
    "E206": XboxCodeInfo(
        "E206",
        "RETAIL_E206_STORAGE_WRITE_ERR",
        "Retail E-Code",
        "retail",
        "Failed writing update files to internal storage.",
        "Inspect internal SSD/HDD health and PCIe/SATA connector.",
    ),
    "E207": XboxCodeInfo(
        "E207",
        "RETAIL_E207_STORAGE_VERIFY_ERR",
        "Retail E-Code",
        "retail",
        "Post-write verification of OS files failed.",
        "Strong indicator of bad NAND blocks on SSD or bad sectors on HDD.",
    ),
    "E208": XboxCodeInfo(
        "E208",
        "RETAIL_E208_BOOT_CONFIG_ERR",
        "Retail E-Code",
        "retail",
        "Boot configuration / update state corrupted.",
        "Run Startup Troubleshooter -> Offline System Update (OSU1); check storage if it fails.",
    ),
    "E305": XboxCodeInfo(
        "E305",
        "RETAIL_E305_UPDATE_STAGE_FAIL",
        "Retail E-Code",
        "retail",
        "Failed during late system update staging or hardware check.",
        "Verify all internal ribbon cables (Wi-Fi, optical drive, front panel), check SSD health, and retry OSU1.",
    ),
    "E308": XboxCodeInfo(
        "E308",
        "RETAIL_E308_RECOVERY_FAIL",
        "Retail E-Code",
        "retail",
        "Recovery environment failed to launch or repair OS.",
        "Attempt OSU1 from USB; if recovery cannot mount internal storage, inspect/replace SSD or HDD.",
    ),
}


def normalize_xbox_code(raw: str) -> str:
    """Normalize '0xE006', 'e006', 'E102' -> 'E006' or 'E102'."""
    s = raw.strip().upper()
    if s.startswith("0X"):
        s = s[2:]
    s = re.sub(r"[^0-9A-F]", "", s)
    if len(s) in (1, 2, 3) and not raw.strip().upper().startswith("E"):
        s = s.zfill(4)
    return s


def lookup_xbox_code(raw_code: str) -> XboxCodeInfo:
    """Look up an Xbox POST / SMC / SP / Retail E-code with smart range fallbacks."""
    norm = normalize_xbox_code(raw_code)
    if not norm:
        return XboxCodeInfo(raw_code, "UNKNOWN", "Unknown", "info", "Unrecognized code.", "")

    if norm in XBOX_EXACT_CODES:
        return XBOX_EXACT_CODES[norm]

    # Prefix / range decoders for undocumented or board-specific POST codes
    if len(norm) == 4:
        hi = norm[:2]
        if hi == "E0":
            return XboxCodeInfo(
                norm,
                f"SMC_FATAL_0x{norm}",
                "SMC",
                "fatal",
                "SMC Fatal hardware or power-rail error (check errors.xboxresearch.com for exact board mapping).",
                "Check all standby and main power rails (12V, 5V, 3.3V, 1.8V, V_MEM, V_CPU/GFX) and PGOOD signals.",
            )
        if hi == "E4":
            return XboxCodeInfo(
                norm,
                f"SMC_THERMAL_0x{norm}",
                "SMC",
                "thermal",
                "SMC Thermal sensor or over-temperature fault.",
                "Check APU thermal paste, heatsink mounting pressure, fan operation, and thermal sense resistors.",
            )
        if hi == "EA":
            return XboxCodeInfo(
                norm,
                f"SMC_RESET_0x{norm}",
                "SMC",
                "reset",
                "SMC Reset / timeout / missing power-sequence acknowledgment.",
                "Inspect the POST code immediately prior to this reset to see which stage stalled.",
            )
        if hi == "EB":
            return XboxCodeInfo(
                norm,
                f"SMC_BOOT_0x{norm}",
                "SMC",
                "boot",
                "SMC boot initialization stage checkpoint.",
                "Normal during power-on; only a fault if boot consistently hangs right at this code.",
            )
        if hi == "EC":
            return XboxCodeInfo(
                norm,
                f"SMC_RUNTIME_0x{norm}",
                "SMC",
                "hardware",
                "SMC runtime error event.",
                "Check power stability, fan tach, and peripherals/boards attached to Southbridge.",
            )
        if hi == "AA":
            return XboxCodeInfo(
                norm,
                f"SP_RAM_ERR_0x{norm}",
                "SP / PSP",
                "hardware",
                f"Memory training / RAM bank error (bank/channel index 0x{norm[2:]}).",
                "Check GDDR6/DDR3 power rails (V_MEM, V_MEMIO), inspect corresponding RAM chip, or suspect APU/RAM solder joints.",
            )
        if hi in ("00", "01", "02", "03"):
            return XboxCodeInfo(
                norm,
                f"SP_POST_0x{norm}",
                "SP / PSP",
                "boot",
                "Security Processor / PSP early boot checkpoint (or fault if console stalls here).",
                "If console hangs here, look up exact hex on errors.xboxresearch.com (often SVID, RAM, or SSD auth).",
            )
        if norm[0] in ("1", "2"):
            return XboxCodeInfo(
                norm,
                f"CPU_POST_0x{norm}",
                "CPU",
                "boot",
                "CPU / early bootloader POST checkpoint.",
                "Normal boot progress unless console stalls/reboots repeatedly at this code.",
            )
        if norm[0] == "F":
            return XboxCodeInfo(
                norm,
                f"OS_POST_0x{norm}",
                "OS",
                "boot",
                "OS / Hypervisor handoff POST checkpoint.",
                "Hardware passed early POST; stalls here usually point to SSD/OS corruption or GPU/HDMI handoff.",
            )

    if norm.startswith("E") and len(norm) == 4 and norm[1:].isdigit():
        return XboxCodeInfo(
            norm,
            f"RETAIL_{norm}",
            "Retail E-Code",
            "retail",
            "Xbox on-screen startup / system update error code.",
            "Try Startup Troubleshooter (Pair + Power) and Offline System Update (OSU1); test SSD/HDD health if persistent.",
        )

    return XboxCodeInfo(
        norm,
        f"POST_0x{norm}",
        "POST",
        "info",
        "Xbox POST progress or diagnostic code (not in local offline table — check errors.xboxresearch.com).",
        "Right-click this row to search Google or open errors.xboxresearch.com.",
    )


# Matches explicit 0xABCD tokens or standalone 4-hex POST lines from PicoDurangoPOST
_HEX_PREFIX_RE = re.compile(r"\b0x([0-9A-Fa-f]{4})\b")
_BARE_POST_LINE_RE = re.compile(
    r"^\s*(?:(?:\[[^\]]+\]\s*)|(?:POST\s*[:=>]\s*)|(?:CODE\s*[:=>]\s*))?([0-9A-Fa-f]{4})\s*$",
    re.IGNORECASE,
)


def parse_pico_post_line(line: str) -> list[str]:
    """Extract normalized 4-digit hex POST codes from a PicoDurangoPOST serial line.

    Supports both '0xE006' prefixed streams and bare 4-hex lines like 'E006' or 'POST: E006',
    while ignoring REPL help/banner prose lines.
    """
    stripped = line.strip()
    if not stripped:
        return []

    explicit = [m.upper() for m in _HEX_PREFIX_RE.findall(stripped)]
    if explicit:
        return explicit

    m = _BARE_POST_LINE_RE.match(stripped)
    if m:
        token = m.group(1).upper()
        # Avoid false-positive English 4-letter hex-only words like 'CAFE', 'DEAD', 'FEED', 'BEEF', 'FACE', 'FADE', 'BABE', 'CEDE'
        if token not in {"CAFE", "DEAD", "FEED", "BEEF", "FACE", "FADE", "BABE", "CEDE", "DEAF", "BEAD", "BADE"}:
            return [token]
    return []


def all_catalog_entries() -> list[XboxCodeInfo]:
    """Return all built-in offline Xbox codes sorted cleanly for the Lookup tab."""
    order = {"fatal": 0, "thermal": 1, "reset": 2, "hardware": 3, "retail": 4, "boot": 5, "info": 6}
    return sorted(XBOX_EXACT_CODES.values(), key=lambda c: (order.get(c.severity, 9), c.code))
