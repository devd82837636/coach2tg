"""
Adapter for the Classplus white-label family.

Covers: classplusapp, khanglobalstudies (KGS), appx, rojgarwithankit (RWA),
selectionway, vidyagram, careerwill.

All of them expose the same /v2/auth + /v2/course/preview shape on their own
API host. Only the host map and the orgId differ.
"""
import json
import re
from urllib.parse import urlparse

import aiohttp

from .base import Extractor, ExtractError, MediaItem

UA = ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36")

SITES = {
    "classplusapp":        ("https://api.classplusapp.com",        "https://web.classplusapp.com"),
    "khanglobalstudies":   ("https://api.khanglobalstudies.com",   "https://app.khanglobalstudies.com"),
    "appx":                ("https://api.appx.co.in",              "https://www.appx.co.in"),
    "rojgarwithankit":     ("https://api.rojgarwithankit.co.in",   "https://rojgarwithankit.co.in"),
    "selectionway":        ("https://api.selectionway.com",        "https://www.selectionway.com"),
    "vidyagram":           ("https://api.vidyagram.online",        "https://www.vidyagram.online"),
    "careerwill":          ("https://api.careerwill.com",          "https://web.careerwill.com"),
}

BATCH_RE = re.compile(r"(?:course|batch|store|learn)[^0-9a-z]{0,4}([0-9]{3,8})", re.I)


class ClassplusExtractor(Extractor):
    needs_auth = True

    def __init__(self, site):
        self.site = site
        self.api, self.web = SITES[site]
        self.name = f"classplus:{site}"

    def matches(self, url):
        host = (urlparse(url).hostname or "").lower()
        return self.site in host

    # ---------- helpers ----------
    def _h(self, token=None, extra=None):
        h = {
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
            "Origin": self.web,
            "Referer": self.web + "/",
            "Content-Type": "application/json",
        }
        if token:
            h["x-access-token"] = token
        if extra:
            if extra.get("orgId"):
                h["x-tenant"] = str(extra["orgId"])
            if extra.get("uid"):
                h["user-details"] = json.dumps(
                    {"id": extra["uid"], "orgId": extra.get("orgId", "")}
                )
        return h

    # ---------- auth ----------
    async def send_otp(self, phone):
        async with aiohttp.ClientSession() as s:
            async with s.post(
                f"{self.api}/v2/auth/otp",
                headers=self._h(),
                json={"countryExt": "91", "phone": phone},
            ) as r:
                d = await r.json(content_type=None)
        if d.get("status") != "success":
            raise ExtractError(d.get("message") or "OTP request failed")
        return {"sessionId": d.get("data", {}).get("sessionId", ""),
                "phone": phone}

    async def verify_otp(self, phone, otp, ticket):
        payload = {"countryExt": "91", "phone": phone, "otp": otp,
                   "sessionId": ticket.get("sessionId", "")}
        async with aiohttp.ClientSession() as s:
            async with s.post(
                f"{self.api}/v2/auth/verifyOtp",
                headers=self._h(),
                json=payload,
            ) as r:
                d = await r.json(content_type=None)
        if d.get("status") != "success":
            raise ExtractError(d.get("message") or "Wrong OTP")
        data = d.get("data", {})
        return {"token": data.get("token", ""),
                "uid": str(data.get("user", {}).get("id", "")),
                "orgId": str(data.get("user", {}).get("orgId", ""))}

    async def check_token(self, token):
        """Classplus tokens don't carry orgId, so recover it from /v2/users/me."""
        async with aiohttp.ClientSession() as s:
            async with s.get(f"{self.api}/v2/users/me", headers=self._h(token)) as r:
                if r.status != 200:
                    raise ExtractError("Token rejected")
                d = await r.json(content_type=None)
        u = (d.get("data") or {}).get("user") or d.get("data") or {}
        return {"uid": str(u.get("id", "")), "orgId": str(u.get("orgId", ""))}

    # ---------- content ----------
    async def extract(self, url, token="", extra=None):
        extra = extra or {}
        m = BATCH_RE.search(url)
        if not m:
            raise ExtractError("No batch id found in that link")
        course_id = m.group(1)
        out, seen = [], set()
        async with aiohttp.ClientSession() as s:
            await self._walk(s, token, extra, course_id, None, out, seen, 0)
        if not out:
            raise ExtractError("No videos or PDFs found (batch empty, or token expired)")
        return out

    async def _walk(self, s, token, extra, course_id, folder_id, out, seen, depth):
        if depth > 6:
            return
        params = {"contentTypes": "1,2,3,4,5,6,7,8,9,10"}
        if folder_id:
            params["folderId"] = folder_id
        async with s.get(
            f"{self.api}/v2/course/preview/content/{course_id}",
            headers=self._h(token, extra),
            params=params,
        ) as r:
            if r.status == 401:
                raise ExtractError("Token expired — log in again with /token")
            d = await r.json(content_type=None)

        nodes = (d.get("data") or {}).get("contentList") or []
        org = extra.get("orgId", "")
        for n in nodes:
            det = n.get("contentDetails") or {}
            ctype = n.get("contentType")
            title = (n.get("title") or det.get("name") or "untitled").strip()

            if ctype == 1:
                await self._walk(s, token, extra, course_id,
                                 n.get("id") or det.get("id"), out, seen, depth + 1)
                continue

            hash_id = det.get("contentHashId") or det.get("hashId") or ""
            vid = det.get("videoUrl") or (det.get("videoDetails") or {}).get("videoUrl")
            pdf = (det.get("pdfUrl") or det.get("attachmentUrl")
                   or det.get("fileUrl") or "")

            if ctype == 2 or vid or hash_id:
                if not vid and hash_id and org:
                    vid = f"https://media-cdn.classplusapp.com/drm/{org}/{hash_id}/playlist.m3u8"
                if vid and vid not in seen:
                    seen.add(vid)
                    out.append(MediaItem(
                        "video", title, vid,
                        headers={"User-Agent": UA, "x-access-token": token,
                                 "Referer": self.web + "/"},
                        referer=self.web + "/"))

            if pdf or (ctype == 3 and hash_id):
                if not pdf and hash_id and org:
                    fn = det.get("fileName") or f"{hash_id}.pdf"
                    pdf = f"https://media-cdn.classplusapp.com/tenants/{org}/{hash_id}/{fn}"
                if pdf and pdf not in seen:
                    seen.add(pdf)
                    out.append(MediaItem(
                        "pdf", title, pdf,
                        headers={"User-Agent": UA, "x-access-token": token,
                                 "Referer": self.web + "/"},
                        referer=self.web + "/"))

    async def list_batches(self, token):
        try:
            extra = await self.check_token(token)
        except Exception:
            extra = {}
        async with aiohttp.ClientSession() as s:
            async with s.get(f"{self.api}/v2/courses", headers=self._h(token, extra),
                             params={"page": 1, "limit": 50}) as r:
                d = await r.json(content_type=None)
        rows = (d.get("data") or {}).get("courses") or []
        return [(str(c.get("id")), c.get("name", "?")) for c in rows]
