"""Tự động tải lịch tin mạnh USD (CPI, Non-Farm, Fed...) từ ForexFactory feed."""
from datetime import datetime
import requests

from trading_bot.config import VN

FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"


def fetch_usd_high_impact():
    """Trả về danh sách mốc giờ VN ('YYYY-MM-DD HH:MM') của các tin USD High impact tuần này."""
    resp = requests.get(FF_URL, timeout=15)
    resp.raise_for_status()
    out = []
    for ev in resp.json():
        if ev.get("country") == "USD" and ev.get("impact") == "High" and ev.get("date"):
            dt = datetime.fromisoformat(ev["date"]).astimezone(VN)
            out.append({"time": dt.strftime("%Y-%m-%d %H:%M"), "title": ev.get("title", "USD High Impact")})
    return out
