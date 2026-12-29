"""Gói Discord bot: client, lệnh slash, báo cáo và lưu trữ."""
from trading_bot.bot.client import Bot, SignalBot, main, run_io
from trading_bot.bot.reports import (
    EMOJI_FOLLOW,
    EMOJI_SKIP,
    build_report_embed,
    summarize_rows,
)
from trading_bot.bot.storage import (
    FIELDS,
    append_csv_row,
    load_state,
    read_csv_rows,
    save_state,
    update_csv_rows,
)

__all__ = [
    "Bot",
    "EMOJI_FOLLOW",
    "EMOJI_SKIP",
    "FIELDS",
    "SignalBot",
    "append_csv_row",
    "build_report_embed",
    "load_state",
    "main",
    "read_csv_rows",
    "run_io",
    "save_state",
    "summarize_rows",
    "update_csv_rows",
]
