"""Cấu hình, đường dẫn và tiện ích múi giờ dùng chung."""
import json
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "state.json"
CSV_FILE = ROOT / "signals.csv"
VN = ZoneInfo("Asia/Ho_Chi_Minh")
HOUR = timedelta(hours=1)


def load_config():
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def asset_cfg(cfg, name):
    merged = {**cfg, **cfg["assets"][name], "symbol": name}
    merged.pop("assets", None)
    return merged


def to_vn(server_epoch, mode):
    """MT5 trả giờ server dưới dạng epoch. mode: EU (GMT+2/+3 theo EU) hoặc US (New York + 7)."""
    naive = datetime.fromtimestamp(server_epoch, timezone.utc).replace(tzinfo=None)
    if mode == "US":
        aware = (naive - timedelta(hours=7)).replace(tzinfo=ZoneInfo("America/New_York"))
    else:
        aware = naive.replace(tzinfo=ZoneInfo("Europe/Athens"))
    return aware.astimezone(VN)


def at(day, hhmm):
    return datetime.combine(day, time.fromisoformat(hhmm), VN)


def server_date(t, mode="EU"):
    """Ngày theo giờ server (ngược của to_vn): mỗi lần sang ngày là một đêm tính phí."""
    if mode == "US":
        return (t.astimezone(ZoneInfo("America/New_York")) + timedelta(hours=7)).date()
    return t.astimezone(ZoneInfo("Europe/Athens")).date()


def exit_time(day, cfg):
    normal = at(day, "23:00")
    early = cfg["early_close"].get(day.isoformat())  # giờ VN thị trường đóng sớm
    return min(normal, at(day, early) - timedelta(minutes=15)) if early else normal
