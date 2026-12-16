import re, time, os

def human(n):
    if not n:
        return "0 B"
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} PB"

def safe_name(s, maxlen=90):
    s = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", s or "")
    s = re.sub(r"\s+", " ", s).strip()
    return (s[:maxlen] or "untitled")

def now():
    return int(time.time())

def ts_name():
    return time.strftime("%Y%m%d-%H%M%S")

def cleanup(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except Exception:
        pass
