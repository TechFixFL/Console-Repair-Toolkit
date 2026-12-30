"""Built-in README & Per-Tab Help Guide popup for PS5 Repair Toolkit."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

# Ordered sections: (section_key, tab_title, list of (block_type, text))
# block_type: "h1", "h2", "item", "body", "tip", "warn"
HELP_SECTIONS: list[tuple[str, str, list[tuple[str, str]]]] = [
    (
        "overview",
        "Overview & Job Naming",
        [
            ("h1", "Console Repair Toolkit (PS5 & Xbox) — Quick Guide & README"),
            (
                "body",
                "All-in-one Windows bench utility with dedicated main tabs for PlayStation 5 (NOR info, live UART, "
                "CH341A SPI flasher, Realtek -> MN864739 HDMI patcher, and 2 MB diff) and Xbox One / Series X|S "
                "(Raspberry Pi Pico 2 live I2C POST/SMC code monitor, offline error/E-code lookup, and Pico 2 UF2 flasher).",
            ),
            ("tip", "Shortcut: Press F1 at any time to open the Help section for the tab you are currently viewing."),
            ("h2", "Active Customer / Job Bar (Top of Window)"),
            (
                "item",
                "Customer Name & Asset ID  —  Automatically prefixes every file saved from any tab using "
                "CustomerName_AssetID (spaces become underscores and illegal filename characters are stripped). "
                "Example: 'John Doe' + '10428' -> John_Doe_10428_NOR_Read1.bin, John_Doe_10428_UART_ErrorLog.txt.",
            ),
            (
                "item",
                "Clear Job  —  Resets Customer Name and Asset ID for the next repair without clearing your "
                "saved Base Save Folder.",
            ),
            (
                "item",
                "Base Save Folder (Optional)  —  Choose a root repair directory (remembered across restarts). "
                "Every Save dialog automatically opens inside this folder, and Browse dialogs start here too.",
            ),
            (
                "item",
                "Auto-create CustomerName_AssetID subfolder  —  When checked, files are automatically organized "
                "into <BaseFolder>\\<CustomerName_AssetID>\\. Click 'Open Folder' to jump straight to it in Explorer.",
            ),
            ("h2", "Recommended Bench Workflow"),
            (
                "item",
                "1. Enter Customer Name & Asset ID at the top before saving any files.",
            ),
            (
                "item",
                "2. Check Live UART (Tab 2) or dump the 2 MB NOR chip twice in Tab 3 (Read1 + Read2 verified 100%).",
            ),
            (
                "item",
                "3. Inspect console info & decoded error history in Tab 1.",
            ),
            (
                "item",
                "4. If replacing the HDMI encoder or repairing NOR identity/checksum, patch a COPY in Tab 4 "
                "(original customer dumps are never overwritten silently).",
            ),
            (
                "item",
                "5. Write & Auto-Verify in Tab 3, or compare two dumps byte-for-byte in Tab 5.",
            ),
            (
                "warn",
                "Hardware Safety: Always unplug AC power before clipping onto the NOR chip (3.3V-modded CH341A only). "
                "For Live UART, connect only 3.3V TTL TX, RX, and GND with AC standby power connected.",
            ),
        ],
    ),
    (
        "tab1",
        "1. NOR Info & Log",
        [
            ("h1", "Tab 1 — NOR Info & Offline UART Error Log"),
            (
                "body",
                "Extracts hardware identity metadata and decodes the 64-slot EMC/Southbridge UART error history "
                "directly from any 2 MB (2,097,152-byte) PS5 NOR dump without needing the console powered on.",
            ),
            ("h2", "Loading a Dump"),
            (
                "item",
                "Browse & Extract...  —  Open any 2 MB PS5 NOR .bin file.",
            ),
            (
                "item",
                "Use Pulled Dump from Diff Tab  —  Instantly loads the Newly Pulled BIN selected in Tab 5.",
            ),
            ("h2", "Console & NOR Summary Fields"),
            (
                "item",
                "Motherboard & Board ID  —  Detects board family (EDM-010/020/03X/04X, VSM-010 Pro, etc.).",
            ),
            (
                "item",
                "HDMI IC / ID Csum  —  Reads offset 0x1C4062 (Realtek RTD2175P = 0x01 vs Panasonic/Nuvoton MN864739 = 0xFF) "
                "and verifies the 16-bit checksum at 0x1C41FE across 0x1C4000-0x1C41FD.",
            ),
            (
                "item",
                "Edition / Slot, SKU, Serials, Firmware, MACs  —  Shows Disc/Digital/Slim edition, active boot slot, "
                "console & motherboard serial numbers, current/factory/min firmware, LAN & Wi-Fi MACs, and MD5.",
            ),
            ("h2", "Error Log Controls & Right-Click Menu"),
            (
                "item",
                "Log Bank (Auto / Primary 0x1C5100 / Mirror 0x1CE100)  —  PS5 maintains two error-log banks. "
                "'Auto (Newest Bank)' automatically picks whichever bank has more recent entries and warns if they differ.",
            ),
            (
                "item",
                "RTC Epoch & Local Time  —  Converts the 32-bit RTC timestamp. If the CMOS battery was disconnected "
                "or uninitialized (pre-2020), the date displays as 'Unsynced (+Xd XXh XXm)' uptime instead of a bogus 2012 date.",
            ),
            (
                "item",
                "Sort / Hide Empty / Search Filter  —  Order by Reverse Slot, Slot order, or RTC Newest First; "
                "hide blank FFFFFFFF slots; filter live by error code, description, sequence step, or state.",
            ),
            (
                "item",
                "Right-Click (or Ctrl+C) on any row  —  Copy the 8-digit error code, copy full entry details, "
                "or launch a Google search for 'PS5 UART Error <CODE>'.",
            ),
            (
                "item",
                "Copy / Export TXT / Export CSV  —  Save formatted text reports or spreadsheet-ready CSV logs "
                "automatically named with the active Customer_AssetID prefix.",
            ),
        ],
    ),
    (
        "tab2",
        "2. Live UART",
        [
            ("h1", "Tab 2 — Live UART Reader (USB-TTL Serial)"),
            (
                "body",
                "Communicates directly with the PS5 Southbridge UART diagnostic console at 115200 baud (8N1) "
                "using a 3.3V USB-to-TTL adapter (CP2102, FT232RL, CH340, etc.).",
            ),
            ("warn", "Use 3.3V logic ONLY (never 5V). Cross TX <-> RX, connect GND, and leave console on AC Standby."),
            ("h2", "Connection & Pinouts"),
            (
                "item",
                "COM Port / Refresh / Baud / Connect  —  Select your USB-TTL adapter (default 115200 baud) and connect.",
            ),
            (
                "item",
                "UART Pinouts (By Board)  —  Opens the visual pinout diagram window covering EDM-010/020, "
                "EDM-03x, EDM-04x, VSM-010 (Pro) / EDM-052, and SOIC-8 NOR clip pinouts.",
            ),
            ("h2", "Diagnostic Commands"),
            (
                "item",
                "Read Error Logs (errlog 0..3F)  —  Queries all 64 error slots from the live console and decodes "
                "every error code, power state, sequence step, and SoC/Environment temperature.",
            ),
            (
                "item",
                "Read Console Info  —  Queries live UART identity commands (version, serial, MACs, model/board "
                "where supported by the board's Southbridge firmware) and displays the summary bar.",
            ),
            (
                "item",
                "EMC Version (version)  —  Quick communication test to confirm TX/RX wiring is working.",
            ),
            (
                "item",
                "Clear Error Log  —  Sends 'errlog clear' to permanently erase stored UART history on the console "
                "(export a backup first if needed).",
            ),
            (
                "item",
                "Export TXT / Export CSV  —  Saves decoded live UART entries using the active Customer_AssetID prefix.",
            ),
            ("h2", "Raw Console & Right-Click Actions"),
            (
                "item",
                "Manual Command Box + Auto-append :XX Checksum  —  Send any Sony EMC command directly; "
                "leaving Auto-append checked automatically calculates and appends the required ':XX' checksum.",
            ),
            (
                "item",
                "Right-Click any decoded error row  —  Copy the error code, copy full details, or run a Google "
                "search for 'PS5 UART Error <CODE>'.",
            ),
        ],
    ),
    (
        "tab3",
        "3. NOR Programmer",
        [
            ("h1", "Tab 3 — NOR Programmer (CH341A SPI Flasher)"),
            (
                "body",
                "Reads, writes, and verifies 2 MB (16 Mbit) PS5 SPI NOR chips natively using the bundled 64-bit "
                "CH341DLLA64.DLL driver interface — no external flasher app required.",
            ),
            (
                "warn",
                "Unplug PS5 AC power before attaching a SOIC-8 clip. Use a 3.3V-modded CH341A (jumper on pins 1-2). "
                "If a 1.8V flash chip is detected, stop and use a 1.8V level-shifter adapter.",
            ),
            ("h2", "1. Hardware & Chip Detection"),
            (
                "item",
                "Detect Chip (JEDEC ID)  —  Confirms USB programmer communication and identifies the flash chip. "
                "Typical PS5 NOR: EF 40 15 (Winbond W25Q16JV, 2 MB, 3.3V). Reading FF FF FF or 00 00 00 means "
                "poor clip contact, reversed Pin 1, or Southbridge contention.",
            ),
            (
                "item",
                "SOIC-8 / CH341A Wiring Guide  —  Opens the SOIC-8 pinout and orientation reference.",
            ),
            ("h2", "2A. Read 2 MB NOR (Backup from Chip)"),
            (
                "item",
                "Read NOR Twice, Save Both Files (_Read1 / _Read2) & Compare  —  Recommended before any modification. "
                "Reads the chip twice, saves BOTH _Read1.bin and _Read2.bin, and compares them byte-for-byte. "
                "If they differ, both files are still saved with a prominent MISMATCH WARNING and a one-click option "
                "to inspect the differing bytes in Tab 5.",
            ),
            (
                "item",
                "Open Dump in Tab 1 / Send to Patcher / Compare Read 1 vs 2  —  One-click handoff of your "
                "freshly dumped files to the other tabs.",
            ),
            ("h2", "2B. Write / Verify 2 MB BIN on Chip"),
            (
                "item",
                "Browse BIN... / Use Last Patched  —  Select the 2 MB image to verify or flash (automatically "
                "validates size and logs board/HDMI/checksum health).",
            ),
            (
                "item",
                "Auto-Verify After Write  —  Reads the entire 2 MB chip back after programming and checks 100% match.",
            ),
            (
                "item",
                "Skip Blank (0xFF) Pages  —  Speeds up writing by skipping 256-byte pages that are already erased (0xFF).",
            ),
            (
                "item",
                "Verify Chip vs BIN  —  Read-only check comparing the physical chip against a selected .bin file.",
            ),
            (
                "item",
                "Erase & Write BIN to Chip  —  Performs full chip erase, programs all pages, and auto-verifies. "
                "Use Cancel to stop safely at the next page boundary.",
            ),
        ],
    ),
    (
        "tab4",
        "4. Realtek / Patcher",
        [
            ("h1", "Tab 4 — Realtek / HDMI IC, Checksum & Identity Patcher"),
            (
                "body",
                "Applies safe, checksum-verified modifications to a 2 MB PS5 NOR dump and always writes to a "
                "new output file so your original customer backup stays untouched.",
            ),
            ("h2", "Source Dump Selection"),
            (
                "item",
                "Browse... / Use Loaded Dump from Tab 1  —  Loads the source 2 MB NOR and displays its current "
                "HDMI IC byte (0x1C4062) and identity block checksum status (0x1C41FE).",
            ),
            ("h2", "2A. Realtek -> Panasonic / Nuvoton MN864739 HDMI Patch"),
            (
                "item",
                "Full Patch (Recommended)  —  Converts a Realtek RTD2175P (0x01) NOR dump to Panasonic/Nuvoton "
                "MN864739 (0x1C4062 = 0xFF), resets the 20-byte HDMI pairing block (0x1C40C6) and conversion flag "
                "(0x1C4923) to 0xFF, increments the NVS write counter (0x1C49BE +1 BE), and recalculates the 16-bit LE "
                "checksum at 0x1C41FE.",
            ),
            (
                "item",
                "Minimal Patch  —  Sets 0x1C4062 = 0xFF and recalculates the 0x1C41FE checksum only, leaving the "
                "extra pairing/flag/counter bytes untouched.",
            ),
            (
                "item",
                "Preview Byte Changes  —  Shows exact offset, old byte, and new byte values in the log before "
                "writing anything to disk.",
            ),
            (
                "item",
                "Fix Checksum Only  —  Recalculates 0x1C41FE without changing the HDMI IC byte (helpful if "
                "a dump was previously hex-edited without updating the checksum).",
            ),
            ("h2", "2B. Edition, Serial & Donor Identity Transplant"),
            (
                "item",
                "Console Edition (Disc / Digital / Slim)  —  Patches the model/edition flag at 0x1C7010.",
            ),
            (
                "item",
                "Console Serial Number  —  Updates the 17-character ASCII console serial at 0x1C7210.",
            ),
            (
                "item",
                "Donor NOR Identity Transplant  —  Copies the customer's unique identity block (console serial, "
                "optional motherboard serial & LAN/Wi-Fi MACs) onto a known-good Donor base NOR and recalculates "
                "the identity block checksum automatically.",
            ),
            ("tip", "After saving a patched file, switch to Tab 3 and click 'Use Last Patched' to flash it immediately."),
        ],
    ),
    (
        "tab5",
        "5. NOR Diff & Verify",
        [
            ("h1", "Tab 5 — NOR Diff & Patch Verification"),
            (
                "body",
                "Performs a full byte-by-byte comparison between any two 2 MB PS5 NOR dumps and explains which "
                "functional regions of the NOR changed.",
            ),
            ("h2", "Common Uses"),
            (
                "item",
                "Verify a Double-Read Mismatch  —  Compare _Read1.bin vs _Read2.bin to see whether differences "
                "are isolated bit flips (noisy clip) or whole blocks.",
            ),
            (
                "item",
                "Verify a Patched Dump  —  Compare Original vs Patched to confirm only the expected HDMI byte "
                "(0x1C4062), checksum (0x1C41FE), or edition/serial offsets changed.",
            ),
            (
                "item",
                "Compare Before & After Boot  —  Compare your flashed Reference BIN against a Newly Pulled dump "
                "after powering on the console to confirm the patch held and see newly written UART error slots.",
            ),
            ("h2", "Actions"),
            (
                "item",
                "Compare NOR Dumps & Verify Patch  —  Computes MD5 hashes, checks HDMI/Identity & Config blocks, "
                "and lists every differing offset range with its PS5 NOR region label.",
            ),
            (
                "item",
                "Inspect Pulled Dump Errors ->  —  Sends the second file straight to Tab 1 to inspect its "
                "decoded UART error history.",
            ),
            (
                "item",
                "Export Report (.txt)  —  Saves the full comparison report using the active Customer_AssetID prefix.",
            ),
        ],
    ),
    (
        "ps5_rails",
        "6. PS5 Power Rails",
        [
            ("h1", "PS5 Sub-Tab 6 — Per-Revision Power Rails, Fuses & Interactive Board Photo Map"),
            (
                "body",
                "Interactive Standby vs. Power-On voltage rail guide and local board-photo annotator covering "
                "EDM-010, EDM-020, EDM-030, EDM-040 (Slim), EDM-052, and VSM-010 (PS5 Pro).",
            ),
            (
                "warn",
                "Check SMD Fuses (0 Ω Continuity) with AC power UNPLUGGED. Measure Standby DC Volts with AC connected "
                "(before pressing Power), and Power-On DC Volts after pressing Power (Black probe on GND, Red on test point).",
            ),
            ("h2", "Using Your Own Board Photos & Pin Markers"),
            (
                "item",
                "Attach Board Photo (PNG/JPG)  —  Link your own overhead motherboard photo (Front or Back) for any "
                "PS5 revision. Photo paths and pin coordinates are stored privately in %LOCALAPPDATA%\\PS5_Repair_Toolkit\\board_maps.json.",
            ),
            (
                "item",
                "Place Selected Pin on Click  —  Select any rail/fuse row (e.g., 5V_STBY or F7002), enable 'Place Selected Pin on Click', "
                "and click that component on your board photo. Pins stay locked to the exact spot at any zoom level (scroll to zoom, right-drag to pan).",
            ),
            (
                "item",
                "Pop Out Map & Send to DMM Tab ->  —  Pop out your annotated board map as an Always-on-Top window and "
                "click 'Send to DMM Tab ->' to open the board photo live alongside the DMM table and probe every Standby, "
                "Power-On, or Fuse test point with your SCPI Meter (or Manual Mode).",
            ),
            (
                "item",
                "12V DCPS Quick Signatures  —  Healthy standby pulses ~320 mA then rests at ~7 mA; ~35 mA points to "
                "1.9V/2.0V short; 175–225 mA points to SSD controller / F7520 short.",
            ),
        ],
    ),
    (
        "ps5_qa_usb",
        "PS5 7: QA USB Creator",
        [
            ("h1", "PS5 Sub-Tab 7 — PS5 QA USB Drive Creator (256 GB+ bmap Flasher + Companion exFAT Stick)"),
            (
                "body",
                "Built-in replacement for balenaEtcher for creating the two-drive PS5 QA diagnostic kit: "
                "(1) a bmap-aware raw USB flasher for QA_256GB.zip (streaming directly from .zip with zero 256 GB temp extraction "
                "and per-range SHA-256 read-back verification), and (2) an exFAT companion USB stick prep tool for usb_root.zip.",
            ),
            (
                "warn",
                "Windows OS/Boot drives (C:) are permanently hidden and hard-blocked from both flashing and formatting. "
                "Step 1 requires Administrator privileges and typing 'DISK <N>' to confirm before erasing the target drive.",
            ),
            ("h2", "Step 1 — Flash Drive 1 (256 GB+ USB 3.0 Extended Storage)"),
            (
                "item",
                "Why >= 256 GB Is Mandatory  —  PlayStation 5 OS enforces a strict 250 GB minimum for USB Extended Storage "
                "and encrypts UFS2 filesystem metadata all the way to byte 256,060,514,304. Use a 256 GB+ USB 3.0 SSD/HDD "
                "(256 GB SATA/NVMe SSD in a USB enclosure, 500 GB, or 1 TB drive).",
            ),
            (
                "item",
                "Fast bmap Streaming  —  Reads .meta/image.bmap inside QA_256GB.zip and writes only the ~1.15 GiB of mapped "
                "blocks (skipping 99.5% empty space), then verifies every single written range against its SHA-256 checksum.",
            ),
            (
                "item",
                "Ignore Windows Format Prompt  —  Because PS5 Extended Storage is encrypted raw, Windows may pop up "
                "'You need to format the disk' after flashing completes. Click CANCEL and safely eject.",
            ),
            ("h2", "Step 2 — Prepare Drive 2 (Companion exFAT USB Stick)"),
            (
                "item",
                "Format exFAT & Copy usb_root.zip  —  Any size USB flash drive formatted exFAT (PS5 cannot read NTFS). "
                "Extracts usb_root.zip directly to the drive root (<Drive>:\\data\\...) while preserving empty directories "
                "and zero-byte startup marker files.",
            ),
            ("h2", "Step 3 — Running on the PS5"),
            (
                "item",
                "Plug Drive 1 (256 GB+ QA) into a rear SuperSpeed USB 3.0 port and Drive 2 (exFAT usb_root) into a second "
                "USB port on the PS5, power on, wait for Extended Storage to mount, and launch the QA diagnostic tool.",
            ),
        ],
    ),
    (
        "xbox_post",
        "Xbox 1: Live POST",
        [
            ("h1", "Xbox Sub-Tab 1 — Live POST / SMC Monitor (Pico 2)"),
            (
                "body",
                "Connects to a Raspberry Pi Pico 2 (RP2350) or Pico (RP2040) running PicoDurangoPOST over USB Serial "
                "(115200 baud) to capture live Xbox One and Xbox Series X|S boot/fault POST codes.",
            ),
            (
                "warn",
                "Always unplug Xbox AC power before soldering SDA (GP0), SCL (GP1), and GND wires to the board. "
                "Never connect 5V or 12V console rails to any Pico 2 GPIO pin (3.3V logic only).",
            ),
            ("h2", "Connection & Capture"),
            (
                "item",
                "COM Port / Refresh / Connect  —  Automatically highlights Raspberry Pi Pico / Pico 2 ports at the "
                "top of the list. Click Connect, then plug Xbox AC power in and power on the console.",
            ),
            (
                "item",
                "Wiring & Pinouts  —  Opens the visual Pico 2, Series X|S (AARDVARK), and Xbox One (FACET) diagrams.",
            ),
            (
                "item",
                "Last / Hang Code Banner  —  Highlights the most recent code captured so you can immediately see "
                "where the console stalled or shut down.",
            ),
            (
                "item",
                "Mark New Power Cycle  —  Inserts a divider row and resets the +ms timer before retrying power-on.",
            ),
            (
                "item",
                "Pico Menu (Ctrl+C) & Resume POST ('post')  —  Enters or exits the interactive PicoDurangoPOST "
                "serial REPL menu.",
            ),
            (
                "item",
                "Right-Click any code (or Ctrl+C)  —  Copy the hex code, copy bench checks, Google search "
                "'Xbox POST error <CODE>', or open errors.xboxresearch.com directly.",
            ),
            (
                "item",
                "Export TXT / CSV  —  Saves the captured session using your active CustomerName_AssetID prefix.",
            ),
        ],
    ),
    (
        "xbox_lookup",
        "Xbox 2: Code Lookup",
        [
            ("h1", "Xbox Sub-Tab 2 — Offline Error & Retail E-Code Lookup"),
            (
                "body",
                "Built-in offline reference covering Xbox One and Xbox Series X|S POST / SMC / SP hex codes "
                "plus on-screen Retail E-codes (E100–E308) with bench troubleshooting checklists.",
            ),
            ("h2", "How to Use"),
            (
                "item",
                "Filter & Category  —  Search live by hex code (e.g., E006, 00B1, AA01), retail error (E102), "
                "or symptom keyword (12V, RAM, SVID, SSD, thermal).",
            ),
            (
                "item",
                "Decode Any Hex  —  Type any 4-digit hex code not listed verbatim to decode its SMC/SP/CPU/OS "
                "range prefix (0xE0xx Fatal, 0xE4xx Thermal, 0xEAxx Reset, 0xEBxx Boot, 0xAAxx RAM).",
            ),
            (
                "item",
                "Right-Click or errors.xboxresearch.com  —  Copy notes or jump straight to the live community DB.",
            ),
        ],
    ),
    (
        "xbox_pico",
        "Xbox 3: Pico 2 Flasher",
        [
            ("h1", "Xbox Sub-Tab 3 — Pico 2 (.uf2) Flasher & Wiring"),
            (
                "body",
                "Flashes PicoDurangoPOST firmware onto your Raspberry Pi Pico 2 (RP2350) or Pico (RP2040) "
                "and displays built-in wiring diagrams for every Xbox board family.",
            ),
            ("h2", "Flashing PicoDurangoPOST to Pico 2"),
            (
                "item",
                "1. Download Firmware  —  Click 'Download PicoDurangoPOST (.uf2)' and grab the *_pico2.uf2 "
                "(RP2350) release for a Raspberry Pi Pico 2.",
            ),
            (
                "item",
                "2. Enter BOOTSEL Mode  —  Unplug your Pico 2, hold the white BOOTSEL button, and plug it into USB. "
                "Click 'Scan BOOTSEL Drives' to verify it mounts as RP2350.",
            ),
            (
                "item",
                "3. Browse & Flash  —  Select the .uf2 file (the tool validates the UF2 header and warns if an "
                "RP2040 file is chosen for a Pico 2) and click 'Flash .uf2 to Pico'. The board automatically reboots "
                "into USB COM port mode ready for Xbox Sub-Tab 1.",
            ),
        ],
    ),
    (
        "xbox_hdd",
        "Xbox 4: One HDD Prep",
        [
            ("h1", "Xbox Sub-Tab 4 — Xbox One Replacement HDD / SSD Prep & OSU1"),
            (
                "body",
                "Prepares brand-new or replacement SATA HDDs/SSDs for Xbox One, Xbox One S, and Xbox One X "
                "natively on Windows — no external Linux VM or gdisk required.",
            ),
            (
                "warn",
                "Wiping and writing GPT GUIDs requires Administrator privileges (click 'Relaunch as Administrator' "
                "when needed). Windows OS/Boot drives (C:) are permanently blocked, and you must type 'DISK <N>' "
                "to confirm before wiping any drive.",
            ),
            ("h2", "1. Prepare Replacement Drive"),
            (
                "item",
                "Auto Standard / 500 GB / 1 TB / 2 TB  —  Creates the exact 5 retail NTFS partitions (Temp Content 41 GiB, "
                "User Content 365/781/1664 GiB, System Support 40 GiB, System Update 12 GiB, System Update 2 7 GiB) "
                "with no MSR partition, patches the official Xbox One Disk GUID and all 5 Partition Unique GUIDs into "
                "both Primary & Backup GPT headers, and verifies CRC32s.",
            ),
            (
                "item",
                "Non-Standard / Autosize  —  Uses all remaining GiB on non-standard drives (e.g., 480/512/960 GB SSDs). "
                "Note: future factory resets or official OSU1 updates can occasionally fail on non-standard sizes.",
            ),
            (
                "item",
                "Verify Xbox GPT  —  Read-only check confirming whether any connected drive has valid Xbox One GPT "
                "headers, CRCs, Disk GUID, and 5 Partition GUIDs.",
            ),
            ("h2", "2A. Copy OSU1 ($SystemUpdate)"),
            (
                "item",
                "NTFS USB Stick (Recommended)  —  Extracts OSU1.zip or copies $SystemUpdate into \\$SystemUpdate on an "
                "NTFS USB stick (warns if FAT32/exFAT) for Xbox Startup Troubleshooter -> Offline System Update.",
            ),
            (
                "item",
                "Xbox 'System Update' Partition  —  Copies OSU1 files directly onto the drive's System Update partition "
                "and stages updater.xvd into A\\ and B\\ slots.",
            ),
            ("h2", "2B. Old-to-New Drive Data Copy"),
            (
                "item",
                "System Update & User Content Transfer  —  Copies data from an old readable Xbox One drive onto the "
                "newly prepared drive. Uses bad-sector resilience so unreadable files on a failing drive are logged "
                "and skipped without aborting the rest of the copy.",
            ),
        ],
    ),
    (
        "xbox_series_ssd",
        "Xbox 5: Series X|S SSD",
        [
            ("h1", "Xbox Sub-Tab 5 — Xbox Series X | S Raw NVMe SSD Sector Cloner"),
            (
                "body",
                "Backs up and clones the married 1 GiB RAW ('SFBX' / XBFS) boot & security partition from a "
                "failing Xbox Series X or Series S internal NVMe SSD to a compatible replacement SSD (such as WD CH SN530).",
            ),
            (
                "warn",
                "Always click 'Step A: Backup Source Sectors to .img File' FIRST before writing to a replacement drive! "
                "Windows OS/Boot (C:) drives are permanently blocked, and writing requires typing 'DISK <N>' as Administrator.",
            ),
            ("h2", "Recommended Repair Workflow"),
            (
                "item",
                "1. Inspect Source ('SFBX' Check)  —  Connect the bad Series X|S SSD via a USB-NVMe adapter and click "
                "Inspect Source. Confirms the 'SFBX' boot header is readable in the first 32 MiB.",
            ),
            (
                "item",
                "2. Step A: Backup to .img File  —  Reads the first 1 GiB (or 2 GiB) read-only into a customer-named "
                ".img file with SHA-256 verification. If the failing SSD hits bad NAND sectors, the reader automatically "
                "drops down to single-sector retries and logs any unreadable LBAs.",
            ),
            (
                "item",
                "3. Step B: Clone / Write to Replacement SSD  —  Writes the verified 1 GiB raw partition to a compatible "
                "replacement SSD (e.g., WD CH SN530 / Seagate XA1) and performs a full SHA-256 read-back verification.",
            ),
            (
                "item",
                "4. Run OSU1 on the Console  —  Install the cloned SSD into the Xbox Series X|S, boot to Troubleshooter, "
                "and run the Official Offline System Update (OSU1) from an NTFS USB stick (prepable via Sub-Tab 4).",
            ),
        ],
    ),
    (
        "xbox_rails",
        "Xbox 6: Power Rails",
        [
            ("h1", "Xbox Sub-Tab 6 — Power Rails, Liquid-Damage Triage & Board Map"),
            (
                "body",
                "Interactive Standby vs. Power-On rail reference, unpowered diode/short triage, 12V DCPS current signatures, "
                "and local board photo pin-map annotator covering Xbox Series S (default), Xbox Series X, Xbox One X "
                "(bundled CC0 Front & Back photos), Xbox One S, and Xbox One Original (bundled Public Domain Front photo).",
            ),
            (
                "warn",
                "Liquid-Damaged Boards: ALWAYS check unpowered diode/resistance on 12V_MAIN, 5V_STBY, 3.3V_STBY (TPS56C215), "
                "1.8V_STBY (U34), and 1.1V_STBY coils BEFORE plugging in PSU or injecting 12V! When voltage-injecting a shorted "
                "rail, NEVER exceed that rail's nominal voltage (e.g. max 1.0–1.5 V on 1.8V/12V shorts, 1.5–2 A limit).",
            ),
            ("h2", "Xbox Series S Standby Enable Sequence"),
            (
                "item",
                "12V_MAIN -> V_5P0STBY (QL=8E / QL=7F) -> V_1P1STBY -> V_1P8STBY (U34) -> V_3P3STBY (TPS56C215, EN ~1.8V).",
            ),
            (
                "item",
                "Healthy 12V DCPS Cold Plug-In (Bare Board + Power Board): Brief cap spark -> 3–4 A (few sec) -> ~2.5 A "
                "(brief init) -> settles to ~10 mA silent idle sleep.",
            ),
            ("h2", "Attaching Bench Photos, Placing Pins & Live DMM Handoff"),
            (
                "item",
                "Attach Board Photo...  —  No CC0 Wikimedia photo exists for Xbox Series S/X yet; snap an overhead photo "
                "of the board on your bench and attach Front & Back locally (saved in %LOCALAPPDATA%).",
            ),
            (
                "item",
                "Send to DMM Tab ->  —  Opens the selected Xbox rail list alongside your board photo in Bench Diagnostics "
                "with live Green/Yellow/Red measured values and annotated PNG export.",
            ),
        ],
    ),
    (
        "switch_diag",
        "Switch / Switch 2",
        [
            ("h1", "Nintendo Switch & Switch 2 (BEE-001) — Fault Wizard, Current-Draw & Error Codes"),
            (
                "body",
                "Guided bench triage for Nintendo Switch V1/V2 (HAC-001), Switch Lite (HDH-001), Switch OLED "
                "(HEG-001), and Nintendo Switch 2 (BEE-001 / BEE-CPU-01). Combines USB-C ammeter current-draw "
                "patterns, dual Top/Bottom USB-C port diagnostics, solid-color screens, one-click DMM charts, "
                "floating IC pinouts, and offline error code lookup.",
            ),
            ("warn", "Always unplug the USB-C charger AND disconnect the internal battery before Diode-Mode probing!"),
            ("h2", "Sub-Tab 1 — Fault & Current-Draw Wizard (Switch 1 & Switch 2)"),
            (
                "item",
                "Model & Symptom Selector  —  Pick Switch V1/V2, Lite, OLED, or Switch 2 (BEE-001). The symptom list "
                "and DMM shortcuts automatically switch between Switch 1 (M92T36/BQ24193/P13USB/MAX77620) and "
                "Switch 2 (Infineon CP10359AT, TI TPS2121, ADI MAX77986, MAX77851SAWJ, Renesas DA9092, MediaTek MT3681).",
            ),
            (
                "item",
                "Switch 2 Bench Highlights  —  Test BOTH Top & Bottom USB-C ports (Top = charging/data only, Bottom = "
                "charging + DP Alt-Mode dock video), confirm official NGN-01 (60W / 20V PD) adapter for TV dock mode, "
                "and remember Switch 2 uses 256 GB UFS 3.1 NAND and requires microSD Express cards for games.",
            ),
            (
                "item",
                "One-Click DMM & IC Pop-Out Jumps  —  Launch Switch 1 or Switch 2 USB-C 24-Pin Breakout, Power/Charging "
                "Rails, or OLED eMMC charts in Bench Diagnostics, or pop out always-on-top pinouts for M92T36, BQ24193, "
                "P13USB, MAX77620, MAX17050, CYW4356, CP10359AT, MAX77986, MAX77851SAWJ, DA9092, MAX77801EWP+ (+7780 photo), and MT3681.",
            ),
            (
                "item",
                "Save Checklist (.txt)  —  Exports the selected triage plan named with your active CustomerName_AssetID prefix.",
            ),
            ("h2", "Sub-Tab 3 — Switch & Switch 2 Error Codes / Screens"),
            (
                "item",
                "Offline Lookup & Generation Filter  —  Filter All / Switch 1 / Switch 2 for 2101-0001 (M92T36 / CP10359AT), "
                "2107-0445 / 2110-1118 (CYW4356 / MT3681 Wi-Fi), 2002-3580 (eMMC / UFS 3.1), 2162-0002 (Audio/PMIC), "
                "Switch 2 Dock 20V PD / Dead 0.00A / microSD Express faults, and Switch 1 Blue/Orange/Purple screens.",
            ),
        ],
    ),
    (
        "switch_apx",
        "Switch: USB / APX",
        [
            ("h1", "Nintendo Switch & Switch 2 — Tegra APX / RCM & USB Detector"),
            (
                "body",
                "Live Windows USB PnP detector requiring ZERO extra hardware — just a standard USB-C data cable. "
                "Instantly confirms whether a black-screen Switch 1 or Switch 2 has a live SoC & working USB-C data path.",
            ),
            ("h2", "What the Detector Checks"),
            (
                "item",
                "VID_0955 (NVIDIA Tegra APX / RCM — PID_7321 on Switch 1)  —  Confirms the Tegra SoC is powered, clocking, "
                "and communicating over USB D+/D-. If a stock Switch 1 drops straight into APX without a jig, "
                "suspect corrupt/dead eMMC (or loose OLED DAT0 adapter) rather than a dead M92/BQ power chain.",
            ),
            (
                "item",
                "VID_057E (Nintendo Switch / Switch 2 Normal OS USB)  —  Confirms Horizon OS booted normally even if the "
                "display is black! Focus on backlight IC/boost, LCD/OLED flex connector, or screen. On Switch 2 (BEE-001), "
                "test BOTH Top and Bottom USB-C ports independently to isolate a damaged USB-C receptacle.",
            ),
            (
                "item",
                "Not Detected  —  Flip the USB-C cable 180° (tests both D+/D- orientations), verify a data-capable "
                "cable, and run the Switch 1 or Switch 2 USB-C 24-Pin Diode Chart to check D+/D- and CC1/CC2.",
            ),
        ],
    ),
    (
        "dmm_diag",
        "Bench DMM Charts",
        [
            ("h1", "Main Tab 4 — Bench Diagnostics (SCPI Meter & Manual Diode/Voltage Charts)"),
            (
                "body",
                "Guided Pass/Fail diode-mode and DC-voltage diagnostic charts for PS5, Xbox, and Nintendo Switch "
                "(HDMI 19-pin, USB-C 24-pin breakout, M92T36/BQ/P13USB rails, OLED eMMC, and main power rails). "
                "Works completely manually (no meter needed) and live with any SCPI Meter over USB-Serial (9600–115200 baud) "
                "or LAN TCP (IP:5025).",
            ),
            ("warn", "Always unplug AC power completely before performing Diode-Mode measurements on a motherboard."),
            ("h2", "1. Connecting a SCPI Meter vs. Manual Entry"),
            (
                "item",
                "Manual Mode (No Meter Required)  —  Click any pin on the interactive HDMI diagram, Live Board Map, or table, "
                "type a reading (e.g. '.750v', '0.782', 'OL', or '0.000'), and press Enter (or click the OL / 0.000 quick buttons). "
                "The row highlights Green/Yellow/Red and automatically advances to the next pin.",
            ),
            (
                "item",
                "SCPI Meter Auto-Capture (USB-Serial or LAN)  —  Select your SCPI Meter's COM port & Baud rate (or type "
                "'IP:5025' for LAN SCPI meters) and click Connect SCPI Meter. The app auto-detects MEAS1?/MEAS?/READ?/FETC? "
                "and switches the meter to CONF:DIOD or CONF:VOLT:DC for the active chart.",
            ),
            (
                "item",
                "Live Board Photo Map  —  Charts sent from PS5 '6. Power Rails & Board Map' automatically open their board "
                "photo side-by-side (or pop it out Always-on-Top). Pins update live in Green/Yellow/Red with measured values, "
                "and you can export an annotated PNG snapshot for customer tickets.",
            ),
            (
                "item",
                "Auto-Capture on Stable (Hands-Free)  —  Touch a pin until the reading settles (~0.55 s); the app "
                "plays a Pass/Fail chime, records the value, advances to the next pin, and waits for OL (probe lift) "
                "to re-arm. Enable 'Skip GND Pins' to fly straight across signal pins.",
            ),
            (
                "item",
                "Space / Foot-Pedal Capture  —  Tap Spacebar (or a USB foot pedal mapped to Space) to lock the live "
                "meter value immediately — ideal for DC voltage rails that do not return to OL.",
            ),
            ("h2", "2. Pass / Warn / Fail & Meter Calibration"),
            (
                "item",
                "Green (PASS) / Yellow (WARN) / Red (FAIL)  —  Checks min/max range, shorts (< 0.025 V), open lines (OL), "
                "and HDMI TMDS differential pair symmetry (Pins 1/3, 4/6, 7/9, 10/12 within 25 mV).",
            ),
            (
                "item",
                "Save as Custom Reference  —  Measure a known-good board once with your own meter and save it as a "
                "calibrated JSON template (±12% window) tailored to your meter's exact diode test current.",
            ),
            (
                "item",
                "Export Report (.txt / .csv)  —  Saves a full Pass/Fail diagnostic report (with flagged pins and "
                "suspect components) named with your active CustomerName_AssetID prefix.",
            ),
        ],
    ),
    (
        "ic_ref",
        "IC Reference",
        [
            ("h1", "Main Tab 5 — IC / Datasheet Reference Library"),
            (
                "body",
                "Searchable bench library of common PS5, Xbox, Nintendo Switch, and shared repair ICs (MN864739, "
                "RTD2175P, W25Q16JV, DA9081, TLV62090, TDP158, NB7NQ621M, M92T36, BQ24193, P13USB, MAX77620, "
                "MAX17050, CYW4356, plus your own custom entries).",
            ),
            ("h2", "Key Features"),
            (
                "item",
                "Pop Out Window (Always on Top)  —  Detaches the selected IC pinout diagram and bench table "
                "into a floating window so you can keep MN864739 or TDP158 visible right over Bench Diagnostics (DMM) "
                "or Live UART while probing.",
            ),
            (
                "item",
                "Send to DMM Tab ->  —  Loads the selected IC's key power/control pins directly into Bench "
                "Diagnostics (DMM) as an interactive Pass/Fail chart.",
            ),
            (
                "item",
                "Attach Local PDF / Pinout Image  —  Link your own local PDF datasheets or annotated microscope "
                "photos to any IC entry for one-click opening.",
            ),
            (
                "item",
                "+ Add Custom IC  —  Add any new chip (e.g., M92T36, MP2888, NCP81227) stored as editable JSON "
                "in %LOCALAPPDATA%\\PS5_Repair_Toolkit\\ic_library\\.",
            ),
        ],
    ),
]


def attach_tooltip(widget: tk.Widget, text: str) -> None:
    """Attach a lightweight, non-intrusive hover tooltip to a Tkinter widget."""
    tip_win: dict[str, tk.Toplevel | None] = {"win": None}

    def _show(_event=None) -> None:
        if tip_win["win"] is not None:
            return
        try:
            x = widget.winfo_rootx() + 14
            y = widget.winfo_rooty() + widget.winfo_height() + 6
        except tk.TclError:
            return
        tw = tk.Toplevel(widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        tk.Label(
            tw,
            text=text,
            bg="#1f2937",
            fg="#f9fafb",
            relief="solid",
            borderwidth=1,
            font=("Segoe UI", 8),
            padx=7,
            pady=3,
        ).pack()
        tip_win["win"] = tw

    def _hide(_event=None) -> None:
        tw = tip_win["win"]
        tip_win["win"] = None
        if tw is not None:
            try:
                tw.destroy()
            except tk.TclError:
                pass

    widget.bind("<Enter>", _show, add="+")
    widget.bind("<Leave>", _hide, add="+")
    widget.bind("<ButtonPress>", _hide, add="+")


class PS5HelpGuideWindow(tk.Toplevel):
    """Singleton non-modal Help & README window with dedicated per-tab sections."""

    def __init__(self, master: tk.Misc, initial_section: str = "overview"):
        super().__init__(master)
        self.title("Console Repair Toolkit — Help & README Guide")
        self.geometry("880x640")
        self.minsize(720, 500)

        self._section_frames: dict[str, ttk.Frame] = {}

        top = ttk.Frame(self, padding=(12, 10, 12, 4))
        top.pack(fill="x")
        ttk.Label(
            top,
            text="Console Repair Toolkit (PS5 & Xbox) — Built-In README & Tab Reference",
            font=("Segoe UI", 11, "bold"),
        ).pack(side="left")
        ttk.Label(
            top,
            text="Tip: Press F1 in the main window for active-tab help",
            font=("Segoe UI", 8),
            foreground="#4b5563",
        ).pack(side="right")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(4, 8))

        for key, title, blocks in HELP_SECTIONS:
            frame = ttk.Frame(self.notebook, padding=8)
            self.notebook.add(frame, text=f"  {title}  ")
            self._section_frames[key] = frame
            self._populate_section(frame, blocks)

        bottom = ttk.Frame(self, padding=(12, 0, 12, 10))
        bottom.pack(fill="x")
        ttk.Label(
            bottom,
            text="Full offline reference — see README.md in the toolkit folder for a printable copy.",
            font=("Segoe UI", 8),
            foreground="#6b7280",
        ).pack(side="left")
        ttk.Button(bottom, text="Close", width=12, command=self.destroy).pack(side="right")

        self.bind("<Escape>", lambda _e: self.destroy())
        self.select_section(initial_section)

    def _populate_section(self, parent: ttk.Frame, blocks: list[tuple[str, str]]) -> None:
        wrap = ttk.Frame(parent)
        wrap.pack(fill="both", expand=True)

        text = tk.Text(
            wrap,
            wrap="word",
            font=("Segoe UI", 9),
            bg="#ffffff",
            fg="#111827",
            relief="flat",
            padx=12,
            pady=10,
            spacing1=2,
            spacing3=4,
        )
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=vsb.set)
        text.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        text.tag_configure("h1", font=("Segoe UI", 12, "bold"), foreground="#111827", spacing3=6)
        text.tag_configure("h2", font=("Segoe UI", 10, "bold"), foreground="#1a73e8", spacing1=10, spacing3=3)
        text.tag_configure("body", font=("Segoe UI", 9), foreground="#1f2937")
        text.tag_configure("item_lead", font=("Segoe UI", 9, "bold"), foreground="#111827")
        text.tag_configure("item_body", font=("Segoe UI", 9), foreground="#374151")
        text.tag_configure("tip", font=("Segoe UI", 9, "bold"), foreground="#0f766e", background="#ecfdf5", lmargin1=8, lmargin2=8, rmargin=8, spacing1=6, spacing3=6)
        text.tag_configure("warn", font=("Segoe UI", 9, "bold"), foreground="#991b1b", background="#fef2f2", lmargin1=8, lmargin2=8, rmargin=8, spacing1=6, spacing3=6)

        for kind, content in blocks:
            if kind == "item":
                text.insert("end", "  • ", "item_lead")
                if "  —  " in content:
                    lead, rest = content.split("  —  ", 1)
                    text.insert("end", lead, "item_lead")
                    text.insert("end", f"  —  {rest}\n", "item_body")
                else:
                    text.insert("end", f"{content}\n", "item_body")
            elif kind == "tip":
                text.insert("end", f" TIP: {content} \n", "tip")
            elif kind == "warn":
                text.insert("end", f" WARNING: {content} \n", "warn")
            else:
                text.insert("end", f"{content}\n", kind)

        text.configure(state="disabled")

    def select_section(self, section_key: str) -> None:
        frame = self._section_frames.get(section_key) or self._section_frames.get("overview")
        if frame is not None:
            self.notebook.select(frame)


_HELP_WINDOW_REF: PS5HelpGuideWindow | None = None


def open_help_window(parent: tk.Misc, initial_section: str = "overview") -> PS5HelpGuideWindow:
    """Open (or focus and switch section on) the built-in Help & README window."""
    global _HELP_WINDOW_REF
    if _HELP_WINDOW_REF is not None:
        try:
            if _HELP_WINDOW_REF.winfo_exists():
                _HELP_WINDOW_REF.select_section(initial_section)
                _HELP_WINDOW_REF.lift()
                _HELP_WINDOW_REF.focus_force()
                return _HELP_WINDOW_REF
        except tk.TclError:
            pass
    _HELP_WINDOW_REF = PS5HelpGuideWindow(parent, initial_section=initial_section)
    return _HELP_WINDOW_REF
