"""Nintendo Switch (V1/V2, Lite, OLED) & Switch 2 (BEE-001) Fault Wizard, Error Code DB & Live USB Detector."""

from __future__ import annotations

import datetime
import json
import subprocess
from dataclasses import dataclass, field


SWITCH_MODELS = [
    "Switch V1 / V2 (HAC-001)",
    "Switch Lite (HDH-001)",
    "Switch OLED (HEG-001)",
    "Switch 2 (BEE-001)",
]

SWITCH1_MODELS = (
    "Switch V1 / V2 (HAC-001)",
    "Switch Lite (HDH-001)",
    "Switch OLED (HEG-001)",
)

SWITCH2_MODEL = "Switch 2 (BEE-001)"


@dataclass(frozen=True)
class SwitchFaultScenario:
    scenario_id: str
    title: str
    category: str  # "Current Draw", "Screen Color", "Video / Dock", "Storage / Wireless"
    models: tuple[str, ...]  # Applies to these models ("ALL" or specific model strings)
    suspects: tuple[str, ...]
    checks: tuple[str, ...]
    dmm_template_id: str
    ic_ids: tuple[str, ...]
    oled_note: str = ""
    lite_note: str = ""
    switch2_note: str = ""


@dataclass(frozen=True)
class SwitchErrorCode:
    code: str
    subsystem: str
    severity: str  # "fatal", "hardware", "storage", "wireless", "screen"
    summary: str
    checks: str
    ic_ids: tuple[str, ...] = ()
    generation: str = "Switch 1"  # "Switch 1", "Switch 2", or "Both"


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
        models=SWITCH1_MODELS,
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
        models=SWITCH1_MODELS,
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
        models=SWITCH1_MODELS,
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
        models=SWITCH1_MODELS,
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
        models=SWITCH1_MODELS,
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
        models=SWITCH1_MODELS,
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
        models=("Switch OLED (HEG-001)", "Switch V1 / V2 (HAC-001)", "Switch Lite (HDH-001)"),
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
    # -------------------------------------------------------------------------
    # NINTENDO SWITCH 2 (BEE-001 / BEE-CPU-01) DIAGNOSTIC SCENARIOS
    # -------------------------------------------------------------------------
    SwitchFaultScenario(
        scenario_id="s2_draw_0a",
        title="[Switch 2] 0.00 A / 0 V — Completely Dead on BOTH Top & Bottom USB-C Ports",
        category="Current Draw",
        models=(SWITCH2_MODEL,),
        suspects=(
            "Infineon CP10359AT (USB-C PD Controller & Charging Manager — #1 Switch 2 dead culprit)",
            "TI TPS2121 Dual-Port Power Mux / TPS25200 5V eFuse",
            "Shorted Ceramic Cap on VBUS / VSYS / 3.3V or Damaged USB-C Ports",
        ),
        checks=(
            "1. Test BOTH Top and Bottom USB-C ports with an official Switch 2 NGN-01 (60W) adapter & USB-C ammeter.",
            "2. Perform Hard Reset: Unplug charger 30s -> hold POWER 20s -> plug official NGN-01 directly into wall.",
            "3. Inspect BOTH USB-C ports under microscope for bent/crushed pins or shorted VBUS legs.",
            "4. Run 'Switch 2 Power / Charging Rails (Diode)' — probe VBUS_BOT, VBUS_TOP, TPS2121 mux, and CP10359AT 3.3V caps.",
            "5. Inspect CP10359AT (Side B) for heat/burn marks or shorted surrounding MLCCs (common after 3rd-party dock/surge).",
        ),
        dmm_template_id="switch2_power_ic_diode",
        ic_ids=("switch2_cp10359at", "switch2_max77986", "switch2_max77851", "switch2_max77801"),
        switch2_note="Switch 2 (BEE-CPU-01) uses Infineon CP10359AT + ADI MAX77986 + MAX77851SAWJ + Renesas DA9092 + MAX77801EWP+ (+7780) (NOT legacy M92T36/BQ24193/P13USB).",
    ),
    SwitchFaultScenario(
        scenario_id="s2_one_port_dead",
        title="[Switch 2] Only ONE USB-C Port Works (Top Charges / Bottom Dead, or Vice Versa)",
        category="Current Draw",
        models=(SWITCH2_MODEL,),
        suspects=(
            "Damaged Physical USB-C Receptacle (bent pins, cracked anchor joints, lifted pads)",
            "TI TPS2121 Dual-Input Power Mux / Port Input eFuse",
            "Infineon CP10359AT Single-Port CC / SBU Channel",
        ),
        checks=(
            "1. Remember Dual-Port Roles: Top port = charging + USB accessories ONLY (no TV video); Bottom port = charging + Dock DP Alt-Mode video.",
            "2. Run the 'Switch 2 USB-C 24-Pin Breakout' chart on the WORKING port first, then compare pin-by-pin against the DEAD port!",
            "3. Inspect the dead port's hidden row pins, mechanical anchor legs, and underlying motherboard traces under microscope.",
            "4. Verify continuity from the dead port's VBUS/CC1/CC2 pins to TI TPS2121 and Infineon CP10359AT.",
        ),
        dmm_template_id="switch2_usbc24_diode",
        ic_ids=("switch2_cp10359at", "switch2_max77986"),
        switch2_note="If only the Bottom port is damaged, the Top port will still fast-charge handheld, but TV Dock output stays disabled until Bottom port is repaired.",
    ),
    SwitchFaultScenario(
        scenario_id="s2_draw_5v_stuck",
        title="[Switch 2] Stuck at 5V (~0.05–0.45 A) — Never Negotiates 15V / 20V PD",
        category="Current Draw",
        models=(SWITCH2_MODEL,),
        suspects=(
            "Infineon CP10359AT (USB-C PD Negotiation / CC1-CC2 Fault)",
            "Analog Devices MAX77986 Battery Charger IC (Shorted Input/VSYS Cap)",
            "Non-OEM / Underpowered Charger or Deeply Discharged Battery Pack",
        ),
        checks=(
            "1. Verify with official Switch 2 NGN-01 (15V/20V 60W) charger on BOTH Top & Bottom ports.",
            "2. Check internal battery voltage (>3.6V); kickstart deeply discharged cells gently on a DC bench supply.",
            "3. Probe CC1 & CC2 on the Switch 2 USB-C 24-Pin Breakout (~0.42–0.62V diode). Short or OL = damaged port or CP10359AT.",
            "4. Check decoupling caps around MAX77986 and CP10359AT for dead shorts before pulling fine-pitch BGA ICs.",
        ),
        dmm_template_id="switch2_power_ic_diode",
        ic_ids=("switch2_cp10359at", "switch2_max77986", "switch_max17050"),
    ),
    SwitchFaultScenario(
        scenario_id="s2_draw_15v_0a",
        title="[Switch 2] 15V / 20V @ 0.00–0.05 A — PD Negotiated, Zero Charging Current",
        category="Current Draw",
        models=(SWITCH2_MODEL,),
        suspects=(
            "Analog Devices MAX77986 Battery Charger IC (VSYS / VBAT Gate Closed)",
            "Analog Devices MAX17050 Fuel Gauge (Cracked WLP-9 Glass Die)",
            "Battery Connector / Sense Shunt / Shorted Ceramic Cap on VSYS",
        ),
        checks=(
            "1. Reaching 15V/20V PD confirms CP10359AT handshake succeeded! Focus downstream on MAX77986, MAX17050, and battery.",
            "2. Unplug battery & charger, then measure CHG_VSYS and CHG_VBAT in diode mode (Switch 2 Power Rails chart).",
            "3. Inspect the tiny glass MAX17050 fuel gauge near the battery connector for hairline cracks or chipped corners.",
            "4. Verify battery voltage & thermistor/ID pins; test with a known-good Switch 2 battery if available.",
        ),
        dmm_template_id="switch2_power_ic_diode",
        ic_ids=("switch2_max77986", "switch_max17050", "switch2_max77851", "switch2_max77801"),
    ),
    SwitchFaultScenario(
        scenario_id="s2_boot_loop_short",
        title="[Switch 2] 15V @ 0.20–0.45 A Cycling / Drops to 0 A (Over-Current Protection Loop)",
        category="Current Draw",
        models=(SWITCH2_MODEL,),
        suspects=(
            "Shorted Secondary Rail / MLCC (3.3V, 1.8V, LPDDR5, or UFS 3.1)",
            "Analog Devices MAX77851SAWJ (Main PMIC) or Renesas DA9092 (Secondary PMIC)",
            "Analog Devices MAX77801 Buck-Boost or Shorted Peripheral (MT3681 / ALC5658)",
        ),
        checks=(
            "1. Cycling 0.20–0.45A -> 0A indicates the board tries to sequence on and trips PMIC short-circuit protection.",
            "2. Unplug battery & USB-C and sweep all major inductors on 'Switch 2 Power / Charging Rails (Diode)'.",
            "3. Pay close attention to 3.3V (PMIC_3V3 / MT3681_3V3), 1.8V (PMIC_1V8), VSYS, and DA9092 auxiliary buck coils.",
            "4. Use thermal camera or current-limited voltage injection (<= rail nominal V, <=1.5A) to pinpoint shorted MLCC vs BGA PMIC.",
            "5. Remember MAX77851SAWJ is a Nintendo custom OTP variant — never install a blank generic MAX77851!",
        ),
        dmm_template_id="switch2_power_ic_diode",
        ic_ids=("switch2_max77851", "switch2_da9092", "switch2_max77801", "switch2_max77986", "switch2_mt3681"),
    ),
    SwitchFaultScenario(
        scenario_id="s2_dock_no_video",
        title="[Switch 2] Docked No TV Video (Charges & Plays Fine Handheld)",
        category="Video / Dock",
        models=(SWITCH2_MODEL,),
        suspects=(
            "Underpowered Charger (Switch 2 Dock Requires Official NGN-01 20V / 60W PD Profile)",
            "Bottom USB-C Port (Bent/Lifted TX1/TX2/RX1/RX2/SBU Hidden-Row Pins)",
            "Infineon CP10359AT (DP Alt-Mode Handshake) or Faulty Switch 2 Dock Board",
        ),
        checks=(
            "1. FIRST: Verify the dock is powered by an official Switch 2 NGN-01 (60W / 20V PD) adapter — legacy Switch 1 39W adapters fail Switch 2 TV mode!",
            "2. Confirm you are docking via the BOTTOM USB-C port (the Top USB-C port does NOT output DisplayPort video).",
            "3. Run 'Switch 2 USB-C 24-Pin Breakout' on the Bottom port — check TX1/TX2, RX1/RX2, and SBU1/SBU2 symmetry.",
            "4. Inspect Bottom port mechanical anchors & hidden pins for dock-strain damage, then check CP10359AT if port & dock test good.",
        ),
        dmm_template_id="switch2_usbc24_diode",
        ic_ids=("switch2_cp10359at",),
    ),
    SwitchFaultScenario(
        scenario_id="s2_black_screen_alive",
        title="[Switch 2] Powers On / USB Detected / Dock Works — Black Screen or No Backlight",
        category="Video / Dock",
        models=(SWITCH2_MODEL,),
        suspects=(
            "LCD or Backlight FPC Connector (Unseated / Bent Pins / Torn Flex)",
            "Backlight Boost Rail / Driver IC or Shorted Display Power Cap",
            "Damaged 7.9\" 1080p 120Hz LCD Assembly",
        ),
        checks=(
            "1. Test docked TV video (Bottom port + NGN-01) OR connect to PC and run Sub-Tab 2 (USB Detector) to confirm Horizon OS booted.",
            "2. Shine a bright flashlight across the LCD at an angle — faint image confirms missing backlight only.",
            "3. Inspect LCD & backlight FPC connectors under microscope for bent pins, corrosion, or torn flex cables.",
            "4. Check display & backlight power rails around MAX77851SAWJ and DA9092 for shorts before swapping the LCD.",
        ),
        dmm_template_id="switch2_power_ic_diode",
        ic_ids=("switch2_max77851", "switch2_da9092", "switch2_max77801"),
    ),
    SwitchFaultScenario(
        scenario_id="s2_storage_sd_express",
        title="[Switch 2] Boot Crash / Storage Error (256 GB UFS 3.1 NAND or microSD Express)",
        category="Storage / Wireless",
        models=(SWITCH2_MODEL,),
        suspects=(
            "Incompatible / Corrupt microSD Card (Switch 2 Games Require microSD Express)",
            "Corrupt System Update (Recoverable via Maintenance Mode)",
            "SK hynix 256 GB UFS 3.1 NAND (HN8T15DEHKX075) or PI2SSD3212NCE Switch",
        ),
        checks=(
            "1. Power off completely (hold Power 12s), REMOVE any microSD card, and test booting without it.",
            "   -> Note: Standard UHS-I microSD cards do NOT run Switch 2 games; Switch 2 requires microSD Express.",
            "2. Boot Maintenance Mode: Hold Vol+ and Vol- together, tap Power, keep holding Vol+/Vol- -> Update or Initialize without deleting saves.",
            "3. If 2002-xxxx persists on clean boot, check MAX77851SAWJ / DA9092 1.8V & UFS power rails and inspect PI2SSD3212NCE.",
        ),
        dmm_template_id="switch2_power_ic_diode",
        ic_ids=("switch2_max77851", "switch2_da9092", "switch2_max77801"),
    ),
    SwitchFaultScenario(
        scenario_id="s2_wifi_bt_audio",
        title="[Switch 2] Wi-Fi 6 / Bluetooth / Joy-Con 2 Sync Failure or Audio Fault",
        category="Storage / Wireless",
        models=(SWITCH2_MODEL,),
        suspects=(
            "MediaTek MT3681 (Wi-Fi 6 / Bluetooth Combo IC)",
            "Magnetic Joy-Con 2 Side Connector Pins / Flex or Loose Antenna Coax",
            "Realtek ALC5658 Audio Codec / IG2200 Voice Processor",
        ),
        checks=(
            "1. Inspect magnetic Joy-Con 2 side connector pins for bent contacts, pocket debris, or torn ribbon flex.",
            "2. Check Wi-Fi/BT antenna coax connectors and measure MT3681 3.3V & 1.8V decoupling caps for shorts.",
            "3. For audio crashes / 2162-0002, check Realtek ALC5658 supply caps for shorts and verify 1.8V global rail.",
        ),
        dmm_template_id="switch2_power_ic_diode",
        ic_ids=("switch2_mt3681", "switch2_max77851"),
    ),
]


def get_scenarios_for_model(model: str) -> list[SwitchFaultScenario]:
    """Return fault scenarios matching the selected Switch 1 or Switch 2 model."""
    out = [s for s in SWITCH_FAULT_SCENARIOS if "ALL" in s.models or model in s.models]
    return out or list(SWITCH_FAULT_SCENARIOS)


SWITCH_ERROR_CODES: list[SwitchErrorCode] = [
    SwitchErrorCode(
        "2101-0001",
        "USB-C / PD IC",
        "fatal",
        "USB-C PD controller communication failure (I2C): Switch 1 = M92T36; Switch 2 = Infineon CP10359AT / MAX77986.",
        "Switch 1: Check USB-C pins, M92T36 3.3V cap, and replace M92T36 / P13USB. Switch 2: Test BOTH USB-C ports, check CP10359AT 3.3V/CC rails & TPS2121 mux.",
        ("switch_m92t36", "switch_p13usb", "switch2_cp10359at"),
        "Both",
    ),
    SwitchErrorCode(
        "2101-0002",
        "USB-C / Charging",
        "fatal",
        "Power/charging IC I2C communication error (Switch 1: M92T36/BQ24193; Switch 2: CP10359AT/MAX77986).",
        "Check charging IC power rails, I2C pull-ups, and replace suspect PD or battery charger IC.",
        ("switch_m92t36", "switch_bq24193", "switch2_cp10359at", "switch2_max77986"),
        "Both",
    ),
    SwitchErrorCode(
        "2107-0445",
        "Wi-Fi / BT",
        "wireless",
        "Wireless module initialization failure (Switch 1: CYW4356; Switch 2: MediaTek MT3681).",
        "Switch 1: Inspect CYW4356 caps & reflow/replace. Switch 2: Check MT3681 3.3V/1.8V caps & antenna coax seating.",
        ("switch_cyw4356", "switch2_mt3681"),
        "Both",
    ),
    SwitchErrorCode(
        "2110-1118",
        "Wi-Fi / BT",
        "wireless",
        "Cannot connect / Wi-Fi hardware module not responding (Switch 1: CYW4356; Switch 2: MT3681).",
        "Check Wi-Fi IC power rails (3.3V/1.8V), antenna coax seating, and reflow/replace CYW4356 (Switch 1) or MT3681 (Switch 2).",
        ("switch_cyw4356", "switch2_mt3681"),
        "Both",
    ),
    SwitchErrorCode(
        "2002-2634",
        "Game Card",
        "hardware",
        "Game card reader / Lotus IC communication error.",
        "Inspect game card slot bent pins, clean FPC connector to motherboard, or replace game card daughterboard.",
        (),
        "Both",
    ),
    SwitchErrorCode(
        "2002-3580",
        "eMMC / UFS Storage",
        "storage",
        "Internal NAND read/write failure (Switch 1: eMMC bad blocks; Switch 2: 256 GB UFS 3.1 / microSD Express).",
        "Remove microSD first. Switch 1: Back up eMMC/keys & check OLED DAT0/CMD/CLK/RST. Switch 2: Check Maintenance Mode & MAX77851/DA9092 UFS rails.",
        ("switch_max77620", "switch2_max77851"),
        "Both",
    ),
    SwitchErrorCode(
        "2002-4057",
        "Storage / FS",
        "storage",
        "System storage / filesystem corruption or failing NAND / microSD card.",
        "Test without microSD card first (Switch 2 requires microSD Express for games); if persistent, suspect failing eMMC/UFS NAND.",
        (),
        "Both",
    ),
    SwitchErrorCode(
        "2002-4364",
        "Storage / OS",
        "storage",
        "Corrupt system data / boot partition failure.",
        "Try Maintenance Mode (Power off 12s -> hold Vol+ & Vol- + tap Power) -> Update or Initialize; recurring failure points to failing NAND.",
        (),
        "Both",
    ),
    SwitchErrorCode(
        "2162-0002",
        "System / Audio / Power",
        "hardware",
        "General hardware fatal (Switch 1: ALC5639 Audio / M92T36 / Wi-Fi; Switch 2: ALC5658 Audio / CP10359AT / MT3681).",
        "Check audio codec decoupling caps for shorts, test with Joy-Con disconnected, and inspect USB-C PD & Wi-Fi ICs.",
        ("switch_m92t36", "switch_cyw4356", "switch2_cp10359at", "switch2_mt3681"),
        "Both",
    ),
    SwitchErrorCode(
        "2168-0002",
        "System Crash",
        "hardware",
        "Kernel/system exception (corrupt OS, failing microSD, Wi-Fi IC, or internal NAND).",
        "Remove microSD card and test; try Maintenance Mode; if persists on clean boot, check Wi-Fi IC and NAND health.",
        ("switch_cyw4356", "switch2_mt3681"),
        "Both",
    ),
    SwitchErrorCode(
        "S2 DEAD (0.00A)",
        "Switch 2 PD / Power",
        "fatal",
        "Switch 2 (BEE-001) completely dead on BOTH Top & Bottom USB-C ports.",
        "Check official NGN-01 60W adapter & 20s hard reset; inspect Infineon CP10359AT (Side B), TI TPS2121 dual-port mux, and MAX77986 caps for shorts.",
        ("switch2_cp10359at", "switch2_max77986", "switch2_max77851"),
        "Switch 2",
    ),
    SwitchErrorCode(
        "S2 DOCK 20V PD",
        "Switch 2 Dock / Video",
        "hardware",
        "Switch 2 charges handheld but shows No Video in TV Dock.",
        "Confirm official Switch 2 NGN-01 (60W / 20V PD) adapter on dock (legacy 39W Switch 1 charger fails 20V dock mode!) and test BOTTOM USB-C TX/RX/SBU pins.",
        ("switch2_cp10359at",),
        "Switch 2",
    ),
    SwitchErrorCode(
        "S2 SD EXPRESS",
        "Switch 2 Storage",
        "storage",
        "Switch 2 microSD card rejected or storage read errors.",
        "Switch 2 requires microSD Express (SDEX) cards for game storage — standard UHS-I microSD cards are NOT supported for Switch 2 software.",
        (),
        "Switch 2",
    ),
    SwitchErrorCode(
        "S2 PMIC LOOP",
        "Switch 2 PMIC Short",
        "fatal",
        "Switch 2 draws 15V @ 0.20–0.45A then drops to 0A repeatedly (protection loop).",
        "Sweep Switch 2 Power Rails (Diode) around MAX77851SAWJ, Renesas DA9092, MAX77801EWP+ (+7780), and MT3681 for shorted MLCCs or secondary rails.",
        ("switch2_max77851", "switch2_da9092", "switch2_max77801", "switch2_max77986"),
        "Switch 2",
    ),
    SwitchErrorCode(
        "BLUE SCREEN",
        "APU / RAM BGA",
        "screen",
        "Solid Blue Screen (BSOD) — cracked solder joints under Tegra APU or LPDDR4 RAM.",
        "Test gentle thumb pressure on APU/RAM while booting; requires board-level BGA reball/reflow.",
        ("switch_max77620",),
        "Switch 1",
    ),
    SwitchErrorCode(
        "ORANGE SCREEN",
        "Wi-Fi / BT",
        "screen",
        "Solid Orange Screen (OSOD) — failed CYW4356 / BCM4356 Wi-Fi/BT IC.",
        "Check 3.3V/1.8V caps near Wi-Fi IC and replace CYW4356.",
        ("switch_cyw4356",),
        "Switch 1",
    ),
    SwitchErrorCode(
        "PURPLE SCREEN",
        "eMMC / CMD",
        "screen",
        "Solid Purple Screen — broken/missing 4.7 kΩ CMD pull-up resistor (OLED) or eMMC CMD fault.",
        "Measure CMD line in diode mode (OLED eMMC chart) and inspect 4.7 kΩ CMD resistor.",
        (),
        "Switch 1",
    ),
]


def detect_switch_apx_devices() -> SwitchUsbStatus:
    """Detect NVIDIA Tegra RCM/APX (VID_0955) or Nintendo Switch / Switch 2 USB (VID_057E) via Windows PnP."""
    ps = r"""
$devs = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object {
    $_.InstanceId -match 'VID_0955&PID_7321' -or
    ($_.InstanceId -match 'VID_0955' -and $_.FriendlyName -match 'APX') -or
    $_.InstanceId -match 'VID_057E&PID_2000' -or
    $_.InstanceId -match 'VID_057E&PID_20[0-9A-F]{2}'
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
            "No Nintendo Switch / Switch 2 / Tegra APX Detected on USB",
            "Connect via a known-good USB-C data cable and press Power (Switch 2: try BOTH Top and Bottom USB-C ports independently; Switch 1 RCM: Vol+ + Power with jig).",
            [],
        )

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return SwitchUsbStatus("NONE", "No Nintendo Switch / Switch 2 / Tegra APX Detected on USB", "", [])

    if isinstance(parsed, dict):
        parsed = [parsed]

    apx_list: list[str] = []
    norm_s1_list: list[str] = []
    norm_other_list: list[str] = []
    for item in parsed:
        iid = str(item.get("InstanceId") or "")
        fname = str(item.get("FriendlyName") or "USB Device")
        status = str(item.get("Status") or "")
        label = f"{fname} [{status}] ({iid})"
        iu = iid.upper()
        if "VID_0955&PID_7321" in iu or ("VID_0955" in iu and "APX" in fname.upper()):
            apx_list.append(label)
        elif "VID_057E&PID_2000" in iu:
            norm_s1_list.append(label)
        elif "VID_057E" in iu:
            norm_other_list.append(label)

    if apx_list:
        return SwitchUsbStatus(
            "APX_RCM",
            "TEGRA RCM / APX MODE DETECTED (VID_0955)",
            "Bench Meaning: NVIDIA Tegra APU, Main PMIC, DRAM, and USB-C D+/D- lines are ALIVE! "
            "On a stock black-screen Switch 1 stuck at ~0.42A, suspect dead/corrupt eMMC NAND or broken OLED CMD/DAT0.",
            apx_list,
        )
    if norm_s1_list:
        return SwitchUsbStatus(
            "NORMAL_SWITCH",
            "NINTENDO SWITCH NORMAL OS USB DETECTED (VID_057E PID_2000)",
            "Bench Meaning: Console booted into Horizon OS! If the screen is black, focus on LCD/OLED ribbon, backlight driver, or P13USB/dock port.",
            norm_s1_list,
        )
    if norm_other_list:
        return SwitchUsbStatus(
            "NORMAL_SWITCH",
            "NINTENDO USB DEVICE DETECTED (VID_057E — Switch / Switch 2)",
            "Bench Meaning: Nintendo console/peripheral enumerated over USB! If testing a black-screen Switch 2 (BEE-001), "
            "the SoC booted and this USB-C port's D+/D- lines work — focus on LCD/backlight FPC, display rails, or test docked output via Bottom port.",
            norm_other_list,
        )
    return SwitchUsbStatus("NONE", "No Nintendo Switch / Switch 2 / Tegra APX Detected on USB", "", [])


def format_switch_checklist_report(
    model: str,
    scenario: SwitchFaultScenario,
    customer_prefix: str = "",
) -> str:
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "=" * 84,
        "CONSOLE REPAIR TOOLKIT — NINTENDO SWITCH / SWITCH 2 DIAGNOSTIC CHECKLIST",
        "=" * 84,
        f"Date / Time    : {now_str}",
        f"Console Model  : {model}",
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
    if "Switch 2" in model and scenario.switch2_note:
        lines.append(f"\nMODEL NOTE: {scenario.switch2_note}")
    return "\n".join(lines) + "\n"
