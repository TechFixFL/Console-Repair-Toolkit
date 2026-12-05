"""Nintendo Switch (V1/V2, Lite, OLED) Fault Wizard, Error Code DB & Live Tegra APX/RCM USB Detector."""

from __future__ import annotations

import datetime
import json
import subprocess
from dataclasses import dataclass, field


SWITCH_MODELS = [
    "Switch V1 / V2 (HAC-001)",
    "Switch Lite (HDH-001)",
    "Switch OLED (HEG-001)",
]


@dataclass(frozen=True)
class SwitchFaultScenario:
    scenario_id: str
    title: str
    category: str  # "Current Draw", "Screen Color", "Video / Dock"
    models: tuple[str, ...]  # Applies to these models ("ALL" or specific keywords)
    suspects: tuple[str, ...]
    checks: tuple[str, ...]
    dmm_template_id: str
    ic_ids: tuple[str, ...]
    oled_note: str = ""
    lite_note: str = ""


@dataclass(frozen=True)
class SwitchErrorCode:
    code: str
    subsystem: str
    severity: str  # "fatal", "hardware", "storage", "wireless", "screen"
    summary: str
    checks: str
    ic_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class SwitchUsbStatus:
    state: str  # "APX_RCM", "NORMAL_SWITCH", "NONE", "ERROR"
    headline: str
    detail: str
    devices: list[str] = field(default_factory=list)


SWITCH_FAULT_SCENARIOS: list[SwitchFaultScenario] = [
    SwitchFaultScenario(
        scenario_id="draw_0a",
        title="0.00 A — Completely Dead / Zero Draw on USB-C",
        category="Current Draw",
        models=("ALL",),
        suspects=("USB-C Port (bent/shorted pins)", "Main Input Fuse (above USB-C)", "M92T36 (shorted VBUS / 3.3V)"),
        checks=(
            "1. Inspect USB-C port interior under microscope for bent/crushed pins or bridged pads.",
            "2. Run the USB-C 24-Pin Breakout Diode Chart — check VBUS (~0.45–0.55V) and CC1/CC2 (~0.48–0.52V).",
            "3. Check continuity across the main fuse directly above the USB-C connector.",
            "4. Check capacitors surrounding M92T36 for dead shorts (0.000V); if VBUS or 3.3V cap is shorted, pull M92T36.",
        ),
        dmm_template_id="switch_usbc24_diode",
        ic_ids=("switch_m92t36", "switch_bq24193"),
    ),
    SwitchFaultScenario(
        scenario_id="draw_5v_low",
        title="5V @ 0.06–0.15 A — Stuck at 5V (Never Negotiates 15V PD)",
        category="Current Draw",
        models=("ALL",),
        suspects=("M92T36 (CC1/CC2 or 3.3V internal LDO dead)", "USB-C Port (CC1/CC2 open/short)", "Dead/Deeply Discharged Battery"),
        checks=(
            "1. Test with a known-good charged battery (>3.7V) first — some dead batteries stall PD handshake.",
            "2. Probe CC1 & CC2 on USB-C breakout (~0.48–0.52V diode). Short or OL on CC1/CC2 = bad port or M92T36.",
            "3. Check the 3.3V filter cap next to M92T36 (Pin 5/6 area) for short to GND — #1 sign of fried M92T36.",
            "4. Verify M92T36 solder joints and replace M92T36 if CC lines or 3.3V rail fail.",
        ),
        dmm_template_id="switch_usbc24_diode",
        ic_ids=("switch_m92t36",),
    ),
    SwitchFaultScenario(
        scenario_id="draw_15v_0a",
        title="15V @ 0.00–0.05 A — Negotiates 15V PD, Zero Charging Current",
        category="Current Draw",
        models=("ALL",),
        suspects=("BQ24193 Battery Charger IC", "MAX17050 Fuel Gauge", "Battery / Connector (or bad thermistor/ID pin)"),
        checks=(
            "1. M92T36 successfully negotiated 15V PD! Focus downstream on BQ24193 and battery circuit.",
            "2. Check battery voltage (>3.3V) and inspect battery connector pins & center thermistor/sense pins.",
            "3. Check VSYS and VBAT around BQ24193 in diode mode (should NOT read 0.000V short).",
            "4. Inspect MAX17050 fuel gauge (cracked glass WLP chip near battery/BQ) — bad MAX17050 stops charging.",
        ),
        dmm_template_id="switch_power_ic_diode",
        ic_ids=("switch_bq24193", "switch_max17050", "switch_m92t36"),
    ),
    SwitchFaultScenario(
        scenario_id="draw_042a_stuck",
        title="15V (or 5V) @ 0.42–0.47 A — Stuck Current / Black Screen",
        category="Current Draw",
        models=("ALL",),
        suspects=("Tegra RCM / Dead or Corrupt eMMC", "M92T36 / BQ24193 / P13USB short", "MAX77620 Main PMIC / Shorted Secondary Rail"),
        checks=(
            "1. FIRST: Connect Switch to PC via USB-C and run Sub-Tab 2 (Tegra APX / RCM Detector)!",
            "   -> If APX (0955:7321) IS detected: APU, PMIC, RAM, and USB D+/D- are ALIVE! Focus on eMMC / OLED CMD/DAT0.",
            "   -> If APX is NOT detected: Check M92T36, BQ24193, P13USB (3.3V cap), and MAX77620/MAX77621 rails for shorts.",
            "2. Check D+/D- filter choke below USB-C port (open choke breaks fast-charge negotiation & USB detection).",
            "3. Verify SYS, 3.3V, 1.8V, and 1.35V DRAM rails around MAX77620.",
        ),
        dmm_template_id="switch_power_ic_diode",
        ic_ids=("switch_m92t36", "switch_p13usb", "switch_bq24193", "switch_max77620"),
        oled_note="OLED Tip: Check DAT0, CMD (4.7kΩ resistor), CLK, and RST diode readings if stuck at ~0.42A or in APX mode!",
        lite_note="Lite Tip: Switch Lite has no P13USB video chip — focus on M92T36, BQ24193, MAX77620, and eMMC.",
    ),
    SwitchFaultScenario(
        scenario_id="dock_no_video",
        title="Docked No Video (Charges & Works Fine in Handheld)",
        category="Video / Dock",
        models=("Switch V1 / V2 (HAC-001)", "Switch OLED (HEG-001)"),
        suspects=("P13USB (PI3USB30532) Video Switch IC", "4x Common-Mode Filter Chokes behind USB-C", "USB-C Port (broken hidden row TX/RX/SBU pins)"),
        checks=(
            "1. Run the USB-C 24-Pin Breakout Diode Chart — check TX1/TX2, RX1/RX2 (~0.35–0.48V) & SBU1/SBU2 (~0.55–0.68V).",
            "2. Measure continuity across all 4 common-mode filter chokes between USB-C and P13USB.",
            "3. Check the 3.3V filter cap directly beside P13USB for a short to GND.",
            "4. Replace P13USB (PI3USB30532) if filter chokes are good and USB-C breakout shows asymmetric/shorted TX/RX pairs.",
        ),
        dmm_template_id="switch_usbc24_diode",
        ic_ids=("switch_p13usb", "switch_m92t36"),
        lite_note="Note: Switch Lite does not support docked video output and has no P13USB IC.",
    ),
    SwitchFaultScenario(
        scenario_id="blue_screen",
        title="Blue Screen of Death (BSOD)",
        category="Screen Color",
        models=("ALL",),
        suspects=("Cracked Solder Balls Under Tegra APU or RAM (Board Flex)", "Corrupt eMMC / Boot Failure"),
        checks=(
            "1. Gently apply light thumb pressure on the APU / RAM shields while powering on — if it boots, confirms BGA crack.",
            "2. Inspect board for drop/bend warp near the APU and LPDDR4 RAM packages.",
            "3. Verify 1.35V DRAM and APU core rails are clean before attempting APU/RAM reflow or reball.",
        ),
        dmm_template_id="switch_power_ic_diode",
        ic_ids=("switch_max77620",),
    ),
    SwitchFaultScenario(
        scenario_id="orange_screen",
        title="Orange Screen of Death (OSOD)",
        category="Screen Color",
        models=("ALL",),
        suspects=("CYW4356 / BCM4356 Wi-Fi & Bluetooth IC", "M92T36 (rare I2C/power glitch)"),
        checks=(
            "1. Orange Screen is overwhelmingly caused by a failed or cracked CYW4356 (BCM4356) Wi-Fi/BT BGA chip.",
            "2. Check 3.3V and 1.8V decoupling caps around the Wi-Fi IC for shorts to GND.",
            "3. Reflow or replace the CYW4356 Wi-Fi/BT IC (reball/replace if reflow only fixes it temporarily).",
        ),
        dmm_template_id="switch_power_ic_diode",
        ic_ids=("switch_cyw4356", "switch_m92t36"),
    ),
    SwitchFaultScenario(
        scenario_id="purple_screen",
        title="Purple Screen (Especially Switch OLED)",
        category="Screen Color",
        models=("Switch OLED (HEG-001)", "ALL"),
        suspects=("Damaged/Missing 4.7 kΩ CMD Pull-Up Resistor (OLED)", "Broken eMMC CMD Trace or Faulty eMMC NAND"),
        checks=(
            "1. On Switch OLED, inspect the tiny 4.7 kΩ CMD resistor (often knocked off or damaged near APU/eMMC area).",
            "2. Run the Switch OLED eMMC (DAT0 / CMD / CLK / RST) Diode Chart — CMD should read ~0.50–0.75V (not OL).",
            "3. Check continuity from CMD test point to 1.8V pull-up and eMMC pad.",
        ),
        dmm_template_id="switch_oled_emmc_diode",
        ic_ids=("switch_max77620",),
    ),
    SwitchFaultScenario(
        scenario_id="no_backlight",
        title="No Backlight / Dim Image (Visible with Flashlight)",
        category="Video / Dock",
        models=("Switch V1 / V2 (HAC-001)", "Switch Lite (HDH-001)"),
        suspects=("Backlight Connector (bent pin / torn ribbon)", "Backlight Driver IC / Boost Diode / Fuse (~16–18V rail)"),
        checks=(
            "1. Inspect the narrow 4-pin backlight FPC connector under microscope for bent pins or unseated ribbon.",
            "2. Check backlight boost voltage when powered on (typically ~16V–18V across anode/cathode).",
            "3. Check diode mode on backlight anode pin (shorted cap or blown boost diode/IC).",
        ),
        dmm_template_id="switch_power_ic_diode",
        ic_ids=("switch_max77620",),
        oled_note="OLED Note: Switch OLED displays are self-emissive (no separate backlight FPC); check OLED ±power rails & FPC instead.",
    ),
]


SWITCH_ERROR_CODES: list[SwitchErrorCode] = [
    SwitchErrorCode(
        "2101-0001",
        "USB-C / M92T36",
        "fatal",
        "M92T36 USB-C PD controller communication failure (I2C) or shorted USB-C / M92T36.",
        "Check USB-C pins, M92T36 3.3V cap, and replace M92T36. Also check P13USB if docked short occurred.",
        ("switch_m92t36", "switch_p13usb"),
    ),
    SwitchErrorCode(
        "2101-0002",
        "USB-C / Charging",
        "fatal",
        "Power/charging IC I2C communication error (M92T36 / BQ24193).",
        "Check M92T36 & BQ24193 power rails, I2C pull-ups, and replace suspect charging IC.",
        ("switch_m92t36", "switch_bq24193"),
    ),
    SwitchErrorCode(
        "2107-0445",
        "Wi-Fi / BT",
        "wireless",
        "Wireless module (CYW4356) initialization or communication failure.",
        "Inspect CYW4356 Wi-Fi/BT IC decoupling caps and reflow/replace CYW4356.",
        ("switch_cyw4356",),
    ),
    SwitchErrorCode(
        "2110-1118",
        "Wi-Fi / BT",
        "wireless",
        "Cannot connect / Wi-Fi hardware module not responding.",
        "Check CYW4356 power rails (3.3V/1.8V), antenna coax seating, and replace CYW4356 if unresponsive.",
        ("switch_cyw4356",),
    ),
    SwitchErrorCode(
        "2002-2634",
        "Game Card",
        "hardware",
        "Game card reader / Lotus IC communication error.",
        "Inspect game card slot bent pins, clean FPC connector to motherboard, or replace game card daughterboard.",
        (),
    ),
    SwitchErrorCode(
        "2002-3580",
        "eMMC / Storage",
        "storage",
        "Internal eMMC NAND read/write failure (bad blocks or failing eMMC).",
        "Back up eMMC / keys immediately if possible; check OLED DAT0/CMD/CLK/RST diode readings & eMMC power rails.",
        ("switch_max77620",),
    ),
    SwitchErrorCode(
        "2002-4057",
        "eMMC / Storage",
        "storage",
        "System storage / eMMC filesystem corruption or failing NAND.",
        "Test without microSD card first; if persistent, suspect failing eMMC NAND or loose V1/V2 eMMC module connector.",
        (),
    ),
    SwitchErrorCode(
        "2002-4364",
        "eMMC / OS",
        "storage",
        "Corrupt system data / boot partition failure.",
        "Try Maintenance Mode (Vol+ & Vol- + Power) -> Initialize; recurring failure points to failing eMMC.",
        (),
    ),
    SwitchErrorCode(
        "2162-0002",
        "System / Audio / Power",
        "hardware",
        "General hardware fatal (commonly ALC5639 Audio IC, Bluetooth, or USB-C/M92T36 glitch).",
        "Check ALC5639 audio IC caps for shorts, test Joy-Con rails disconnected, and inspect M92T36/Wi-Fi IC.",
        ("switch_m92t36", "switch_cyw4356"),
    ),
    SwitchErrorCode(
        "2168-0002",
        "System Crash",
        "hardware",
        "Kernel/system exception (corrupt OS, failing microSD, Wi-Fi IC, or eMMC).",
        "Remove microSD card and test; if persists on clean boot, check Wi-Fi IC and eMMC health.",
        ("switch_cyw4356",),
    ),
    SwitchErrorCode(
        "BLUE SCREEN",
        "APU / RAM BGA",
        "screen",
        "Solid Blue Screen (BSOD) — cracked solder joints under Tegra APU or LPDDR4 RAM.",
        "Test gentle thumb pressure on APU/RAM while booting; requires board-level BGA reball/reflow.",
        ("switch_max77620",),
    ),
    SwitchErrorCode(
        "ORANGE SCREEN",
        "Wi-Fi / BT",
        "screen",
        "Solid Orange Screen (OSOD) — failed CYW4356 / BCM4356 Wi-Fi/BT IC.",
        "Check 3.3V/1.8V caps near Wi-Fi IC and replace CYW4356.",
        ("switch_cyw4356",),
    ),
    SwitchErrorCode(
        "PURPLE SCREEN",
        "eMMC / CMD",
        "screen",
        "Solid Purple Screen — broken/missing 4.7 kΩ CMD pull-up resistor (OLED) or eMMC CMD fault.",
        "Measure CMD line in diode mode (OLED eMMC chart) and inspect 4.7 kΩ CMD resistor.",
        (),
    ),
]


def detect_switch_apx_devices() -> SwitchUsbStatus:
    """Detect NVIDIA Tegra RCM / APX (VID_0955&PID_7321) or Normal Switch (VID_057E&PID_2000) via Windows PnP."""
    ps = r"""
$devs = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object {
    $_.InstanceId -match 'VID_0955&PID_7321' -or $_.InstanceId -match 'VID_057E&PID_2000'
} | Select-Object FriendlyName, Status, InstanceId
$devs | ConvertTo-Json -Depth 3
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = proc.stdout.strip()
    except Exception as exc:
        return SwitchUsbStatus("ERROR", "USB Scan Error", str(exc), [])

    if not raw:
        return SwitchUsbStatus(
            "NONE",
            "No Nintendo Switch / Tegra APX Detected on USB",
            "Connect the Switch via a known-good USB-C data cable and press Power (or insert an RCM jig + Vol+ + Power).",
            [],
        )

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return SwitchUsbStatus("NONE", "No Nintendo Switch / Tegra APX Detected on USB", "", [])

    if isinstance(parsed, dict):
        parsed = [parsed]

    apx_list: list[str] = []
    norm_list: list[str] = []
    for item in parsed:
        iid = str(item.get("InstanceId") or "")
        fname = str(item.get("FriendlyName") or "USB Device")
        status = str(item.get("Status") or "")
        label = f"{fname} [{status}] ({iid})"
        if "VID_0955&PID_7321" in iid.upper():
            apx_list.append(label)
        elif "VID_057E&PID_2000" in iid.upper():
            norm_list.append(label)

    if apx_list:
        return SwitchUsbStatus(
            "APX_RCM",
            "TEGRA RCM / APX MODE DETECTED (VID_0955 PID_7321)",
            "Bench Meaning: Tegra APU, Main PMIC, DRAM, and USB-C D+/D- lines are ALIVE! "
            "If this is a stock black-screen Switch stuck at ~0.42A, suspect dead/corrupt eMMC NAND or broken OLED CMD/DAT0.",
            apx_list,
        )
    if norm_list:
        return SwitchUsbStatus(
            "NORMAL_SWITCH",
            "NINTENDO SWITCH NORMAL OS USB DETECTED (VID_057E PID_2000)",
            "Bench Meaning: Console booted into Horizon OS! If the screen is black, focus on LCD/OLED ribbon, backlight driver, or P13USB.",
            norm_list,
        )
    return SwitchUsbStatus("NONE", "No Nintendo Switch / Tegra APX Detected on USB", "", [])


def format_switch_checklist_report(
    model: str,
    scenario: SwitchFaultScenario,
    customer_prefix: str = "",
) -> str:
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 84,
        "CONSOLE REPAIR TOOLKIT — NINTENDO SWITCH DIAGNOSTIC CHECKLIST",
        "=" * 84,
        f"Date / Time    : {now_str}",
        f"Switch Model   : {model}",
        f"Symptom / Draw : {scenario.title}",
    ]
    if customer_prefix:
        lines.append(f"Customer / Job : {customer_prefix}")
    lines.append("-" * 84)
    lines.append("RANKED SUSPECT COMPONENTS:")
    for idx, s in enumerate(scenario.suspects, start=1):
        lines.append(f"  {idx}. {s}")
    lines.append("")
    lines.append("STEP-BY-STEP BENCH CHECKS:")
    for chk in scenario.checks:
        lines.append(f"  {chk}")
    if "OLED" in model and scenario.oled_note:
        lines.append(f"\nMODEL NOTE: {scenario.oled_note}")
    if "Lite" in model and scenario.lite_note:
        lines.append(f"\nMODEL NOTE: {scenario.lite_note}")
    return "\n".join(lines) + "\n"
