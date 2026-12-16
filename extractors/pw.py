"""PhysicsWallah (pw.live / penpencil)."""
import re
from urllib.parse import urlparse

import aiohttp

from .base import Extractor, ExtractError, MediaItem

UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36"
API = "https://api.penpencil.co"
WEB = "https://www.pw.live"
BASIC = "Basic dGVzdDp0ZXN0"


class PWExtractor(Extractor):
    name = "pw"
    needs_auth = True

    def matches(self, url):
        host = (urlparse(url).hostname or "").lower()
        return "pw.live" in host or "penpencil" in host

    def _h(self, token=None):
        h = {"User-Agent": UA, "Origin": WEB, "Referer": WEB + "/",
             "Content-Type": "application/json", "client-type": "WEB",
             "client-version": "1.0"}
        if token:
            h["Authorization"] = f"Bearer {token}"
        return h

    async def send_otp(self, phone):
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{API}/v3/users/otp", headers=self._h(),
                              json={"phone": phone, "countryCode": "+91"}) as r:
                d = await r.json(content_type=None)
        if not d.get("success"):
            raise ExtractError(d.get("message") or "OTP request failed")
        return {"sessionId": (d.get("data") or {}).get("sessionId", ""), "phone": phone}

    async def verify_otp(self, phone, otp, ticket):
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{API}/v3/users/otp/verify", headers=self._h(),
                              json={"phone": phone, "otp": otp,
                                    "sessionId": ticket.get("sessionId", "")}) as r:
                d = await r.json(content_type=None)
        if not d.get("success"):
            raise ExtractError(d.get("message") or "Wrong OTP")
        return {"token": (d.get("data") or {}).get("accessToken", "")}

    async def check_token(self, token):
        async with aiohttp.ClientSession() as s:
            async with s.get(f"{API}/v3/users/me", headers=self._h(token)) as r:
                if r.status != 200:
                    raise ExtractError("Token rejected")
        return {}

    async def extract(self, url, token="", extra=None):
        m = re.search(r"([0-9a-f]{24})", url) or re.search(r"batch(?:es)?/([0-9a-zA-Z]+)", url)
        if not m:
            raise ExtractError("No batch id found in that link")
        batch_id = m.group(1)

        out, seen = [], set()
        async with aiohttp.ClientSession() as s:
            async with s.get(f"{API}/v3/batches/{batch_id}/details",
                             headers=self._h(token),
                             params={"page": 1, "limit": 60}) as r:
                if r.status == 401:
                    raise ExtractError("Token expired — log in again with /token")
                d = await r.json(content_type=None)

        for sub in (d.get("data") or {}).get("subjects", []):
            for sec in sub.get("sections", []):
                for sch in sec.get("schedule", []):
                    v = (sch.get("videoDetails") or {}).get("videoUrl")
                    if v and v not in seen:
                        seen.add(v)
                        out.append(MediaItem("video", sch.get("topic", "video"), v,
                                             headers={"User-Agent": UA,
                                                      "Referer": WEB + "/"},
                                             referer=WEB + "/"))
                    for hw in sch.get("homeworkIds", []) or []:
                        for att in hw.get("attachmentIds", []) or []:
                            base = att.get("baseUrl")
                            key = att.get("key")
                            if base and key:
                                u = base + key
                                if u not in seen:
                                    seen.add(u)
                                    out.append(MediaItem("pdf", hw.get("subject", "pdf"), u,
                                                         headers={"User-Agent": UA,
                                                                  "Referer": WEB + "/"},
                                                         referer=WEB + "/"))
        if not out:
            raise ExtractError("Nothing found (empty batch, DRM-only, or bad token)")
        return out
