"""Telegram control: /pause, /resume and /set KEY VALUE (saved in STATE_DIR/control.json and
applied again on every run). Only the settings listed in EDITABLE can be changed."""
import json
import logging
import os

import config as C

log = logging.getLogger(__name__)
PATH = os.path.join(C.STATE_DIR, "control.json")
EDITABLE = ["CAPITAL", "RISK_PER_TRADE_PCT", "MAX_LOSS_PER_TRADE", "MAX_POSITION_PCT_SWING",
            "MAX_POSITION_PCT_INTRADAY", "MAX_OPTION_PREMIUM_PCT", "MAX_ALERTS_PER_DAY",
            "MAX_SL_HITS_PER_DAY", "DAILY_LOSS_LIMIT_PCT", "MIN_RR", "MIN_RR_SWING",
            "MAX_OPEN_RISK_PCT", "MAX_SECTOR_RISK_PCT", "MAX_PER_SECTOR", "MIN_SCORE",
            "WATCH_SCORE", "SEND_WATCHLIST", "MIN_WIN_RATE", "MIN_WIN_SAMPLES", "VIX_HIGH",
            "VOLATILE_MODE", "VOLATILE_SIZE_MULT", "TRAILING_SL", "SKIP_SWING_BEFORE_RESULTS",
            "ENABLE_INTRADAY", "ENABLE_SWING", "ENABLE_OPTIONS_BUY", "ENABLE_OPTIONS_SELL",
            "ENABLE_OPTIONS_SWING", "ENABLE_NEWS", "ENABLE_WIN_RATIO", "INTRA_SETUPS",
            "SWING_SETUPS", "INTRA_SUPERTREND"]


def _load():
    try:
        with open(PATH) as f:
            return json.load(f)
    except Exception:
        return {"paused": False, "overrides": {}}


def _save(d):
    try:
        os.makedirs(C.STATE_DIR, exist_ok=True)
        with open(PATH, "w") as f:
            json.dump(d, f)
    except Exception as e:
        log.warning("Could not save control: %s", e)


def _cast(key, raw):
    cur = getattr(C, key)
    if isinstance(cur, bool):
        v = str(raw).strip().lower()
        if v not in ("true", "false", "on", "off", "1", "0", "yes", "no"):
            raise ValueError("use true / false")
        return v in ("true", "on", "1", "yes")
    if isinstance(cur, set):
        return {x.strip().upper() for x in str(raw).split(",") if x.strip()}
    if isinstance(cur, int):
        return int(float(raw))
    if isinstance(cur, float):
        return float(raw)
    return str(raw).strip().upper()


def apply():
    """Apply saved /set values on startup."""
    for k, v in _load().get("overrides", {}).items():
        if k in EDITABLE:
            try:
                setattr(C, k, _cast(k, v))
            except Exception as e:
                log.warning("Override %s ignored: %s", k, e)


def paused():
    return _load().get("paused", False)


def set_paused(flag):
    d = _load()
    d["paused"] = flag
    _save(d)


def set_value(key, raw):
    key = key.upper()
    if key not in EDITABLE:
        return f"❌ {key} cannot be changed here. Editable: " + ", ".join(EDITABLE)
    try:
        val = _cast(key, raw)
    except Exception as e:
        return f"❌ Bad value for {key}: {e}"
    setattr(C, key, val)
    d = _load()
    d.setdefault("overrides", {})[key] = ",".join(sorted(val)) if isinstance(val, set) else val
    _save(d)
    return f"✅ {key} = {raw} (saved; applies from now and on later runs)"


def reset():
    d = _load()
    d["overrides"] = {}
    _save(d)
    return "✅ Telegram overrides cleared. Restart (next run) uses BOT_SETTINGS / defaults."


def settings_text():
    lines = ["⚙️ <b>Settings</b> (change: /set KEY VALUE · /setreset)"]
    ov = _load().get("overrides", {})
    for k in EDITABLE:
        v = getattr(C, k)
        if isinstance(v, set):
            v = ",".join(sorted(v))
        lines.append(f"{k} = {v}{' *' if k in ov else ''}")
    lines.append("<i>* changed from Telegram</i>")
    return "\n".join(lines)
