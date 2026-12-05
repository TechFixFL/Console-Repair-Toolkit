# Console Repair Toolkit (PlayStation 5, Xbox & Nintendo Switch)

> [!IMPORTANT]
> **Active Development Notice:**
> This project is **actively being developed**, so **bugs, rough edges, and missing or incomplete features are expected.** Please test carefully on non-critical hardware first and report any issues you encounter.

> [!WARNING]
> **AI-Generated Software Notice (Google Gemini):**
> This application, its source code, and its documentation were produced with the assistance of **Google Gemini** (Antigravity). While tested against real PlayStation 5 NOR dumps and verified with automated test suites, **always review outputs carefully, double-read and verify backups before flashing any console, and use at your own risk.** No warranty is expressed or implied (see [LICENSE](LICENSE)).

> [!CAUTION]
> **Hardware Safety Warnings:**
> - **PS5 SPI NOR Programming (CH341A):** Always **unplug PS5 AC power** before attaching a SOIC-8 clip or desoldering the NOR IC. Use a **3.3V-modded CH341A** (jumper on pins 1–2). Never apply 5V logic to a 3.3V or 1.8V SPI flash chip.
> - **PS5 Live UART:** Use a **3.3V USB-to-TTL serial adapter ONLY** (never 5V). Cross **TX ↔ RX**, connect **GND**, and leave the PS5 plugged into **AC Standby** power.
> - **Xbox POST / I2C (Raspberry Pi Pico 2):** Always **unplug Xbox AC power** before soldering SDA (`GP0`), SCL (`GP1`), and `GND` wires. Never connect 5V or 12V console rails to any Pico 2 GPIO pin (3.3V native logic).
> - **Nintendo Switch Diode Probing:** Always **unplug the USB-C charger AND disconnect the internal battery** before performing diode-mode measurements.
> - **Always Back Up Twice:** Always take two verified NOR dumps (`_Read1.bin` and `_Read2.bin`) before modifying or writing anything to a customer's console.

---

## Overview

**Console Repair Toolkit** is an all-in-one, standalone Windows bench repair utility organized into five main platform tabs — **PlayStation 5**, **Xbox**, **Nintendo Switch**, **Bench Diagnostics (DMM)**, and **IC Reference** — under a single shared **Active Customer / Job** bar so every saved dump, log, and report stays organized automatically.

### Shared Active Customer / Job Bar (Top of Window)
- **Customer Name & Asset ID:** Automatically prefixes every file saved from any PS5 or Xbox tab as `CustomerName_AssetID_<Suffix>.<ext>` (spaces become `_` and illegal Windows characters are stripped).
- **Base Save Folder (Optional):** Persisted across launches in `%LOCALAPPDATA%\PS5_Repair_Toolkit\settings.json`.
- **Auto-create `CustomerName_AssetID` subfolder:** Automatically creates and opens `<BaseFolder>\<CustomerName_AssetID>\` in every Save dialog (and defaults Browse dialogs to it when present).
- **Unobtrusive Built-In Help (`?` & `F1`):** Small `?` button in the top-right corner and inside every sub-tab — or press `F1` anywhere to jump directly to the help section for the active tab.

---

## Main Tab 1: PlayStation 5 (6 Sub-Tabs)

### 1. NOR Info & Offline UART Error Log
- Inspects any 2 MB (`2,097,152`-byte) PS5 NOR dump: motherboard revision & Board ID, HDMI IC byte (`0x1C4062`: Realtek `RTD2175P` `0x01` vs Panasonic/Nuvoton `MN864739` `0xFF`) & `0x1C41FE` checksum, edition, active boot slot, SKU/region, serials, firmware versions, LAN/Wi-Fi MACs, and MD5.
- Reads both **Primary (`0x1C5100`)** and **Mirror (`0x1CE100`)** error banks with **Auto (Newest Bank)** detection and unsynced CMOS RTC handling (`Unsynced (+Xd XXh XXm)`).
- Offline database of 483+ PS5 UART error codes, 280+ EMC sequence IDs, and dynamic GDDR6 bank bitmasks (`80801101`–`808011FF`), with right-click Copy / Google Search and TXT/CSV export.

### 2. Live UART Reader (USB-TTL Serial)
- Thread-safe `115200` 8N1 serial client with Sony `:XX` checksum, `errlog 0..3F`, live console info query, `errlog clear`, raw console, right-click Copy/Google Search, TXT/CSV export, and visual **UART Pinouts (By Board)** (`EDM-010/020`, `EDM-03x`, `EDM-04x`, `VSM-010 Pro / EDM-052`, and `SOIC-8`).

### 3. NOR Programmer (CH341A SPI Flasher)
- Native 64-bit CH341A SPI flasher using WCH's `CH341DLLA64.DLL` (`CH341W64.SYS` driver) with JEDEC detection (`EF 40 15` W25Q16JV, 1.8V warning).
- **Read NOR Twice, Save Both Files (`_Read1` / `_Read2`) & Compare:** Saves both reads regardless of match; on mismatch shows a warning with both MD5s and offers one-click comparison in Sub-Tab 5.
- Supports **Use Last Patched**, **Auto-Verify After Write**, **Skip Blank (`0xFF`) Pages**, **Verify Chip vs BIN**, and **Erase & Write BIN to Chip**.

### 4. Realtek / HDMI IC & NOR Patcher
- **Realtek `RTD2175P` (`0x01`) → Panasonic / Nuvoton `MN864739` (`0xFF`) HDMI Patch:**
  - **Full Patch (Recommended):** Sets `0x1C4062 = 0xFF`, resets HDMI pairing block (`0x1C40C6`), conversion flag (`0x1C4923`), and write counter (`0x1C49BE` `+1` BE), and recalculates `0x1C41FE`.
  - **Minimal Patch:** Sets `0x1C4062 = 0xFF` and recalculates `0x1C41FE` only.
- Also includes **Preview Byte Changes**, **Fix Checksum Only**, **Console Edition (`0x1C7010`)**, **Console Serial (`0x1C7210`)**, and **Donor NOR Identity Transplant**.

### 5. NOR Diff & Verify
- Byte-by-byte 2 MB NOR comparison with MD5 hashes, HDMI/Identity & Config block checks, PS5 NOR region mapping, handoff to Sub-Tab 1, and TXT export.

### 6. Power Rails & Board Map (Per-Revision Standby / Power-On / Fuses)
- Covers **`EDM-010`**, **`EDM-020`**, **`EDM-030`**, **`EDM-040` (Slim)**, **`EDM-052`**, and **`VSM-010` (PS5 Pro)** with filterable **Standby DC Volts**, **Power-On Switched Rails**, **SMD Fuses** (`F7001`, `F7002`, `F7003`, `F7501`, `F7520`, `F3501`, `F5401/F5402`), and **12V DCPS** current-draw signatures.
- **Interactive Local Board Photo Annotator:** Attach your own Front/Back motherboard photos (PNG/JPG/WEBP), zoom/pan smoothly, and click to drop persistent normalized pin markers (saved privately in `%LOCALAPPDATA%\PS5_Repair_Toolkit\board_maps.json` — never committed to Git).
- **Bench Handoff:** Includes an **Always-on-Top Pop-Out Map**, one-click **`Send to DMM Tab ->`** (which opens the board photo live alongside your DMM table with live PASS/FAIL value overlays for SCPI Meter or manual probing), and quick-links to public Repair.wiki, RetroSix, and PSDevWiki reference pages.

---

## Main Tab 2: Xbox (5 Sub-Tabs)

### 1. Live POST / SMC Monitor (Pico 2)
- Connects to a **Raspberry Pi Pico 2 (RP2350)** or **Pico (RP2040)** running **`PicoDurangoPOST`** over USB Serial (`115200` baud; Pico acts as I2C slave `0x38` emulating `MAX6958`).
- Auto-highlights Raspberry Pi Pico / Pico 2 COM ports, captures real-time 4-digit hex POST/SMC/SP/CPU/OS codes with elapsed `+ms` timing, power-cycle dividers, color-coded severity rows, and a highlighted **Last / Hang Code** banner.
- Right-click (or `Ctrl+C`) to copy the code, copy bench checks, search Google (`Xbox POST error <CODE>`), or open `errors.xboxresearch.com`.
- Interactive REPL controls (`Pico Menu (Ctrl+C)`, `Resume POST ('post')`, manual command entry) and TXT/CSV export auto-named `<CustomerName_AssetID>_Xbox_POSTLog`.

### 2. Offline Error & Retail E-Code Lookup
- Built-in offline catalog of Xbox One & Series X|S **SMC Fatal Power (`0xE0xx`)**, **Thermal (`0xE4xx`/`E011`)**, **Reset (`0xEAxx`)**, **SP/RAM/SVID/SSD (`00B1`, `01A3`, `AAxx`)**, and **Retail On-Screen E-Codes (`E100`–`E308`)** with bench diagnostic checks, plus a **Decode Any Hex** range decoder.

### 3. Pico 2 Flasher & Wiring
- **One-Click `.uf2` Flasher:** Scans for a Pico 2 (`RP2350`) or Pico (`RP2040`) mounted in `BOOTSEL` mode, validates `.uf2` magic headers, warns if a non-`pico2`/`rp2350` file is selected for a Pico 2, and flashes cleanly.
- **Verified 4-Tab Visual Pinout Diagrams:** Color-coded (`Orange = I2C DAT / GP0`, `Yellow = I2C CLK / GP1`, `Black = GND / Pin 3`) diagrams for **Raspberry Pi Pico / Pico 2**, **Xbox Series S (`J404 DEBUG SMBUS` 2×2 SMD)**, **Xbox Series X (`J8 I2C` 2×2 SMD)**, and **Xbox One OG / S / X (`J403` 26-pin)**.

### 4. Xbox One HDD Prep (Standard, Non-Standard, OSU1 & Old-to-New Copy)
- **Native Windows GPT Partitioning & GUID Patcher:** Prepares replacement SATA HDDs/SSDs for Xbox One, One S, and One X without a Linux VM or external `gdisk`. Supports **Standard 500 GB / 1 TB / 2 TB** and **Non-Standard / Autosize** drives, creates 5 pure GPT NTFS partitions (no MSR partition), patches official Xbox One Disk & Partition GUIDs into Primary & Backup GPT headers, and verifies CRC32s.
- **Safety Locks:** Hard-blocks Windows OS/Boot (`C:`) drives, keeps UAC elevation optional (**Relaunch as Administrator** button), and requires typing `DISK <N>` before wiping.
- **OSU1 (`$SystemUpdate`) Staging:** Extracts `OSU1.zip` or copies `$SystemUpdate` to an **NTFS USB stick** (warns if FAT32/exFAT) or directly to the **Xbox `System Update` partition** (with `A/` and `B/` slot staging).
- **Old-to-New Drive Data Copy:** Transfers `System Update` and/or `User Content` from an old readable drive with bad-sector resilience (logs & skips unreadable files without aborting).

### 5. Series X|S SSD Cloner (Raw 1 GiB `SFBX` Boot Partition)
- **Source `SFBX` / XBFS Header Inspection:** Scans the first 32 MiB of a failing Xbox Series X|S NVMe SSD (or saved `.img` backup) to confirm the married `SFBX` boot header is readable before cloning.
- **Backup to `.img` & Direct Clone (1 GiB / 2 GiB / 100 MiB):** Supports read-only backup to a customer-named `.img` file, direct SSD-to-SSD cloning, and restore from `.img` — with **bad-sector fallback recovery** (drops from 1 MiB blocks to single-sector retries and flags any unreadable LBAs inside the critical 32 MiB boot area) and **SHA-256 read-back verification**.
- **Hardware & Safety Protections:** Hard-blocks Windows OS/Boot (`C:`) drives, blocks `Source == Target`, requires typing `DISK <N>` to write, checks target OEM compatibility (e.g., `WD CH SN530`), and links straight to **OSU1 USB Prep**.

---

## Main Tab 3: Nintendo Switch (3 Sub-Tabs)

### 1. Fault & Current-Draw Wizard
- Model-aware bench triage for **Switch V1/V2 (`HAC-001`)**, **Switch Lite (`HDH-001`)**, and **Switch OLED (`HEG-001`)**.
- Select a USB-C ammeter pattern (`0.00A` dead, `5V @ 0.42A` stuck, `15V @ 0.00–0.05A`, `15V @ 0.40A` black screen, no TV dock video, slow charge / one-side charge, or solid **Blue / Orange / Purple** screens) to get ranked suspect ICs, step-by-step checks, one-click jumps into Switch DMM diode charts, floating IC pinouts, and `.txt` checklist export.

### 2. Tegra APX / RCM USB Detector
- Zero-extra-hardware live Windows USB PnP detector that distinguishes **NVIDIA Tegra RCM / APX (`VID_0955&PID_7321`)** from **Normal Horizon OS USB (`VID_057E&PID_2000`)** — immediately separating healthy SoC/eMMC/backlight faults from dead power-chain or USB-C data faults.

### 3. Switch Error Codes & Screens
- Offline lookup for common hardware error codes (`2101-0001` M92T36, `2107-0445` / `2110-1118` CYW4356 Wi-Fi, `2002-3580` eMMC, `2162-0002` Audio/PMIC, plus Blue/Orange/Purple screens) with right-click Copy, Google Search, and one-click suspect IC Pop-Out.

---

## Main Tab 4: Bench Diagnostics (DMM)
- **Universal SCPI Meter (USB-Serial & LAN) + Full Manual Mode:** Works immediately in Manual Mode (type values like `.750v` or `0.782` + `Enter`, or click `OL`/`0.000` quick buttons) and connects natively to **SCPI Meters** over USB-Serial COM (`9600`–`115200` baud) or raw **LAN TCP (`IP:5025`)** with automatic `MEAS1?`/`MEAS?`/`READ?`/`FETC?` detection and two-way `CONF:DIOD`/`CONF:VOLT:DC`/`CONF:CONT` switching.
- **Live-Updating Board Photo Map:** When a board chart is sent from PS5 **`6. Power Rails & Board Map`** (or attached directly), the board image opens side-by-side (or popped out Always-on-Top) with smooth zoom/pan, two-way pin selection, **live Green/Yellow/Red PASS/FAIL + measured value labels**, and one-click **Export Board PNG** for customer repair tickets.
- **Hands-Free Probing:** Supports **Auto-Capture on Stable Reading** (re-arms on `OL` probe lift, optional **Skip GND Pins** unchecked by default, and **Pass/Fail Audio Chime**) as well as **Spacebar / USB Foot-Pedal** capture.
- **Interactive HDMI Visual Map & Built-In Charts:** Includes **PS5 HDMI 19-Pin Diode**, **Xbox Series X|S HDMI 19-Pin Diode** (straight left-to-right `Pin 1 -> Pin 19` rear-legs/breakout diagram), **PS5 & Xbox Power Rails**, **Switch USB-C 24-Pin Breakout Diode**, **Switch M92T36/BQ24193/P13USB Rails**, and **Switch OLED eMMC (`DAT0`/`CMD`/`CLK`/`RST`)** charts with live **Green (PASS) / Yellow (WARN / differential pair Δ > 25 mV) / Red (FAIL)** highlighting.
- **Custom Meter Calibration & Reports:** Measure any known-good board and click **Save as Custom Ref...** to save a calibrated JSON template for your exact meter, then export formatted `.txt` / `.csv` reports auto-named via the Customer/Job bar.

---

## Main Tab 5: IC Reference (Datasheets & Pinouts)
- **Starter Bench Library (13 Built-In ICs):** Preloaded with PS5 (`MN864739` full 80-pin + `E-Pad`, `RTD2175P`, `DA9081`, `TLV62090`), Xbox (`TDP158`, `NB7NQ621M`), Nintendo Switch (`M92T36`, `BQ24193`, `P13USB`, `MAX77620`, `MAX17050`, `CYW4356`), and Shared (`W25Q16JV`) components with interactive color-coded **SOIC-8 / QFN-38 / QFN-40 / QFN-80 / PMIC** diagrams, pin-type filter, verified power rails, common fault symptoms, and replacement notes.
- **Pop-Out Floating Window (`Always on Top`):** Detach any IC pinout into a floating reference window to keep it visible right alongside **Bench Diagnostics (DMM)**, **Nintendo Switch**, or **Live UART** while probing.
- **One-Click `Send to DMM Tab ->`:** Loads an IC's key rails/pins directly into **Bench Diagnostics (DMM)** as a guided Pass/Fail measurement chart.
- **Local PDF / Image Attachments & Custom ICs:** Link your own local PDF datasheets or annotated boardview PNGs to any chip, or click **`+ Add Custom IC...`** to grow your library.

---

## Installation & Building From Source

### Standalone Windows Executable (Recommended)
1. Download **`Console_Repair_Toolkit.exe`** from the [**Releases**](../../releases) page.
2. Double-click to run — Python runtime, `pyserial`, and 64-bit `CH341DLLA64.DLL` are bundled inside.
3. Hardware drivers: WCH `CH341PAR` (`CH341W64.SYS`) for PS5 CH341A flashing; 3.3V USB-TTL driver for PS5 UART; `PicoDurangoPOST` (`*_pico2.uf2`) for Xbox POST reading.

### Run or Build From Source (Python 3.10+ on Windows 64-bit)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python ps5_repair_toolkit_gui.py

# Build standalone Console_Repair_Toolkit.exe:
.\build_exe.ps1
```

---

## License & Disclaimer

Released under the [MIT License](LICENSE). PlayStation/PS5 and Xbox are trademarks of their respective owners. This independent repair utility is not affiliated with Sony Interactive Entertainment or Microsoft Corporation.
