"""Fallback: scrape a page for m3u8 / pdf links. Works on simple sites."""
import re
from urllib.parse import urlparse, urljoin

import aiohttp

from .base import Extractor, ExtractError, MediaItem

UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36"
PAT = re.compile(r'https?://[^\s"\'<>\\]+?\.(?:m3u8|pdf)(?:\?[^\s"\'<>\\]*)?', re.I)


class GenericExtractor(Extractor):
    name = "generic"
    needs_auth = False

    def matches(self, url):
        return True

    async def extract(self, url, token="", extra=None):
        headers = {"User-Agent": UA, "Referer": url}
        if token:
            headers["x-access-token"] = token
        async with aiohttp.ClientSession() as s:
            async with s.get(url, headers=headers, allow_redirects=True) as r:
                html = await r.text(errors="ignore")

        found, seen = [], set()
        for raw in PAT.findall(html):
            u = urljoin(url, raw)
            if u in seen:
                continue
            seen.add(u)
            kind = "video" if ".m3u8" in u.lower() else "pdf"
            name = u.split("?")[0].rstrip("/").split("/")[-1] or kind
            found.append(MediaItem(kind, name, u, headers=headers, referer=url))
        if not found:
            raise ExtractError(
                "Nothing found on that page. It probably needs a token — "
                "send /token and log in first, or paste a direct batch link."
            )
        return found
