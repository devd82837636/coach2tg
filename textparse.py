"""Parse a pasted/uploaded txt into MediaItems. Tolerates many formats."""
import re
from urllib.parse import urlparse
from extractors.base import MediaItem

URL = re.compile(r'https?://[^\s"\'<>|,]+')
TAG = re.compile(r"\[(pdf|video|vid)\]|\((pdf|video)\)", re.I)
NUM = re.compile(r"^\s*(?:\d+[\).\-\s]+|[-*•]\s*)")


def classify(url):
    p = urlparse(url).path.lower()
    if p.endswith(".pdf"):
        return "pdf"
    if p.endswith(".m3u8") or p.endswith(".mp4") or ".m3u8" in url.lower():
        return "video"
    return "video"


def parse_txt(text):
    items, seen = [], set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = URL.search(line)
        if not m:
            continue
        url = m.group(0).rstrip(".,;)")
        if url in seen:
            continue
        seen.add(url)

        title = URL.sub("", line)
        title = TAG.sub("", title)
        title = NUM.sub("", title).strip(" -|:\t")
        if not title:
            title = url.split("?")[0].rstrip("/").split("/")[-1] or "file"

        kind = classify(url)
        tag = TAG.search(line)
        if tag:
            kind = "pdf" if "pdf" in (tag.group(1) or tag.group(2)).lower() else "video"

        items.append(MediaItem(kind, title[:90], url))
    return items
