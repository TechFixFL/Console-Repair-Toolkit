# Console Repair Toolkit (PlayStation 5, Xbox & Nintendo Switch) — v1.0.0

> **Active Development Notice:** This toolkit is **actively being developed** — bugs and missing/incomplete features are expected.
> **AI Notice:** This release and its source code were produced with the assistance of **Google Gemini**. Always double-read and verify backups before writing to any console flash chip or drive.

## Included Binary
- **`Console_Repair_Toolkit.exe`** (Windows 64-bit standalone executable — includes Python runtime, Tkinter UI, `pyserial`, and 64-bit `CH341DLLA64.DLL`)
- **SHA-256:** `C4713430B9ECF957ABAA99AADB07760CA5B5A112762668BC4296F036C0184D5C`

## Highlights
- **Shared Active Customer / Job Bar:** Automatically names all saved PS5, Xbox, Switch, and DMM dumps, patched BINs, logs, and reports as `CustomerName_AssetID_<Suffix>.<ext>` inside an optional auto-created `<BaseFolder>\<CustomerName_AssetID>\` subfolder.
- **Main Tab 1 — PlayStation 5 (5 Sub-Tabs):**
  1. **NOR Info & Offline UART Error Log:** Full hardware metadata, Primary (`0x1C5100`) & Mirror (`0x1CE100`) banks, unsynced CMOS RTC detection, 483+ offline error codes, right-click Copy & Google Search, and TXT/CSV export.
  2. **Live UART Reader:** 115200 8N1 USB-TTL client with Sony `:XX` checksum, live error log & console info queries, raw console, and visual board-specific UART pinout diagrams (`EDM-010/020`, `EDM-03x`, `EDM-04x`, `VSM-010 Pro / EDM-052`).
  3. **NOR Programmer (CH341A):** Native 64-bit SPI read/write/verify with **Double-Read Save Both (`_Read1` / `_Read2`) & Compare** and one-click mismatch inspection in Sub-Tab 5.
  4. **Realtek / HDMI IC & NOR Patcher:** Realtek `RTD2175P` (`0x01`) → Panasonic/Nuvoton `MN864739` (`0xFF`) patch (Full Patch or Minimal Patch) with automatic `0x1C41FE` checksum recalculation, Fix Checksum Only, Edition/Serial editors, and Donor Identity Transplant.
  5. **NOR Diff & Verify:** Byte-by-byte 2 MB comparison with PS5 NOR region mapping and TXT report export.
- **Main Tab 2 — Xbox (5 Sub-Tabs):**
  1. **Live POST / SMC Monitor (Pico 2):** Connects to Raspberry Pi Pico 2 (`RP2350`) / Pico (`RP2040`) running `PicoDurangoPOST` at `115200` baud, decodes live POST/SMC/SP/CPU/OS codes with elapsed `+ms` timing, power-cycle dividers, Last/Hang Code banner, right-click Copy/Google/`errors.xboxresearch.com`, REPL controls, and TXT/CSV export.
  2. **Offline Error & E-Code Lookup:** Searchable offline Xbox POST/SMC/SP & Retail E-code (`E100`–`E308`) catalog with bench repair checks + custom 4-hex prefix decoder.
  3. **Pico 2 Flasher & Wiring:** One-click `BOOTSEL` `.uf2` flasher (with `RP2350` vs `RP2040` check) and verified 4-tab color-coded wiring diagrams for Pico/Pico 2 (`GP0`/`GP1`/`GND`), Xbox Series S (`J404 DEBUG SMBUS` 2×2 SMD), Xbox Series X (`J8 I2C` 2×2 SMD), and Xbox One OG/S/X (`J403` 26-pin).
  4. **Xbox One HDD Prep:** Native Windows replacement HDD/SSD preparation (Standard 500 GB / 1 TB / 2 TB + Non-Standard Autosize, 5 pure GPT NTFS partitions with zero MSR, Primary & Backup GPT Disk/Partition GUID patching & CRC32 verification, OS/C: drive hard-block, optional UAC elevation), OSU1 (`$SystemUpdate`) staging to NTFS USB or `System Update` partition (`A/` & `B/`), and bad-sector resilient Old-to-New `System Update` / `User Content` data copy.
  5. **Series X|S SSD Cloner:** Raw 1 GiB / 2 GiB / 100 MiB `SFBX` boot-partition inspection, `.img` backup, direct NVMe SSD-to-SSD clone, and restore with bad-sector single-sector fallback recovery, SHA-256 read-back verification, OEM compatibility check (`WD CH SN530`), and OS/C: drive hard-block.
- **Main Tab 3 — Nintendo Switch (3 Sub-Tabs):**
  1. **Fault & Current-Draw Wizard:** V1/V2 (`HAC-001`), Lite (`HDH-001`), and OLED (`HEG-001`) symptom & USB-C ammeter triage with one-click jumps to Switch DMM diode charts, floating IC pinouts, and `.txt` checklist export.
  2. **Tegra APX / RCM USB Detector:** Zero-extra-hardware live Windows USB PnP detection for `VID_0955&PID_7321` (NVIDIA Tegra APX/RCM) and `VID_057E&PID_2000` (Normal Switch OS).
  3. **Switch Error Codes & Screens:** Offline lookup for `2101-0001`, `2107-0445`, `2002-3580`, `2162-0002`, and Blue/Orange/Purple screens with right-click Copy, Google Search, and suspect IC Pop-Out.
- **Main Tab 4 — Bench Diagnostics (DMM):** Guided diode-mode and DC-voltage diagnostic charts (PS5 & Xbox 19-pin HDMI straight left-to-right breakout diagram, PS5/Xbox power rails, Switch USB-C 24-pin breakout, Switch M92T36/BQ24193/P13USB rails, and Switch OLED eMMC `DAT0`/`CMD`/`CLK`/`RST`) with full **Manual Mode** and native **OWON XDM1041** SCPI USB-Serial auto-capture (stable-reading lock, `OL` re-arm, optional Skip GND unchecked by default, Space/Foot-pedal, Pass/Fail chimes, differential pair Δ check, custom meter reference calibration, and TXT/CSV export).
- **Main Tab 5 — IC Reference:** Searchable PS5/Xbox/Switch/Shared IC library (13 built-in ICs including full 80-pin + `E-Pad` `MN864739`, `RTD2175P`, `W25Q16JV`, `DA9081`, `TLV62090`, `TDP158`, `NB7NQ621M`, `M92T36`, `BQ24193`, `P13USB`, `MAX77620`, `MAX17050`, and `CYW4356`, plus custom JSON ICs) with interactive package/block diagrams, pin-type filter, `Always on Top` Pop-Out floating windows, local PDF/image attachments, and one-click `Send to DMM Tab ->` handoff.
- **Built-In Help & README Guide:** Subtle `?` buttons in the top-right corner and inside every sub-tab (plus `F1` shortcut, 15 sections).
