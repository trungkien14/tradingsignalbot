"""Đọc/ghi trạng thái state.json (nguyên tử) và lịch sử signals.csv."""
import csv
import json
import logging
import os

from trading_bot.config import CSV_FILE, STATE_FILE

log = logging.getLogger("bot")

FIELDS = [
    "date", "time", "symbol", "direction", "entry", "sl", "tp", "lot",
    "risk", "reward", "margin", "spread", "result", "exit_price",
    "exit_time", "pnl", "followed",
]


def load_state():
    if STATE_FILE.exists():
        raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if "assets" in raw:
            return raw
    return {"assets": {}}


def save_state(state):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, STATE_FILE)  # ghi nguyên tử: mất điện không làm hỏng file


def read_csv_rows():
    if not CSV_FILE.exists():
        return []
    with CSV_FILE.open("r", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def append_csv_row(row):
    try:
        is_new = not CSV_FILE.exists()
        if not is_new:
            with CSV_FILE.open("r", newline="", encoding="utf-8-sig") as f:
                header = next(csv.reader(f), [])
            if header != FIELDS:
                rows = read_csv_rows()
                tmp = CSV_FILE.with_suffix(".tmp")
                with tmp.open("w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.DictWriter(f, FIELDS, extrasaction="ignore")
                    writer.writeheader()
                    writer.writerows(rows)
                os.replace(tmp, CSV_FILE)
        with CSV_FILE.open("a", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, FIELDS, extrasaction="ignore")
            if is_new:
                writer.writeheader()
            writer.writerow(row)
        return True
    except OSError:
        log.exception("Không ghi được signals.csv (đang mở bằng Excel?): %s", row)
        return False


def update_csv_rows(predicate, updates):
    if not CSV_FILE.exists():
        return
    try:
        rows = read_csv_rows()
        changed = False
        for r in rows:
            if predicate(r):
                r.update(updates)
                changed = True
        if not changed:
            return
        tmp = CSV_FILE.with_suffix(".tmp")
        with tmp.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp, CSV_FILE)
    except OSError:
        log.exception("Không cập nhật được signals.csv")
