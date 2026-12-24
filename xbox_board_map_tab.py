"""Xbox Sub-Tab 6: Interactive Per-Console Power Rails, Liquid-Damage Triage & Local Board Photo Pin-Map."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk

from ps5_board_map_tab import Ps5BoardMapTab
from xbox_board_rails import (
    REPAIR_WIKI_SERIES_S_URL,
    REPAIR_WIKI_SERIES_X_URL,
    RETROSIX_SERIES_S_URL,
    WIKIMEDIA_XBOX_ONE_X_URL,
    get_xbox_board_revisions,
    get_xbox_bundled_board_photo,
    get_xbox_default_board_pins,
    xbox_revision_rails_to_dmm_template,
)


class XboxBoardMapTab(Ps5BoardMapTab):
    """Interactive Xbox Power Rails & Board Map (Series S default, Series X, One X/S/OG + CC0 Wikimedia photos)."""

    def __init__(
        self,
        parent: ttk.Frame,
        root: tk.Tk,
        make_help_button,
        on_send_to_dmm,
        store_path: Path | None = None,
    ) -> None:
        super().__init__(
            parent=parent,
            root=root,
            make_help_button=make_help_button,
            on_send_to_dmm=on_send_to_dmm,
            store_path=store_path,
            platform_name="Xbox",
            help_section="xbox_rails",
            help_tooltip="Xbox Power Rails & Board Map Help (Series S Liquid-Damage Triage, Standby Sequence & Local Photos)",
            revisions_provider=get_xbox_board_revisions,
            bundled_photo_resolver=get_xbox_bundled_board_photo,
            default_pins_resolver=get_xbox_default_board_pins,
            dmm_template_builder=xbox_revision_rails_to_dmm_template,
            side_labels=("Front (APU)", "Back (SB / Rear)"),
            third_filter_label="Short Checks",
            third_stage_heading="3. UNPOWERED SHORT CHECKS (DIOD)",
            table_heading="2. Standby / Power-On Rails & Liquid-Damage Short Checks",
            bundled_credit_text="Wikimedia Commons CC0 / Public Domain",
            footer_links=[
                ("Wikimedia (One X CC0)", WIKIMEDIA_XBOX_ONE_X_URL),
                ("RetroSix (Series S)", RETROSIX_SERIES_S_URL),
                ("Repair.wiki (Series X)", REPAIR_WIKI_SERIES_X_URL),
                ("Repair.wiki (Series S)", REPAIR_WIKI_SERIES_S_URL),
            ],
        )
