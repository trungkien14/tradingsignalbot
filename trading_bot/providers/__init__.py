"""Chọn nguồn dữ liệu giá theo cấu hình (mt5, twelvedata, binance)."""


def get_provider(cfg):
    source = cfg.get("data_source", "mt5")
    if source == "twelvedata":
        from trading_bot.providers import twelvedata
        return twelvedata
    if source == "binance":
        from trading_bot.providers import binance
        return binance
    from trading_bot.providers import mt5
    return mt5
