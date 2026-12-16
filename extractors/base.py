from dataclasses import dataclass, field


class ExtractError(Exception):
    pass


@dataclass
class MediaItem:
    kind: str                    # "video" | "pdf"
    title: str
    url: str
    headers: dict = field(default_factory=dict)
    referer: str = ""


class Extractor:
    name = "base"
    needs_auth = True

    def matches(self, url: str) -> bool:
        return False

    # auth
    async def send_otp(self, phone: str) -> dict:
        raise ExtractError("OTP login not supported here")

    async def verify_otp(self, phone: str, otp: str, ticket: dict) -> dict:
        raise ExtractError("OTP login not supported here")

    async def check_token(self, token: str) -> dict:
        raise ExtractError("Token login not supported here")

    # content
    async def extract(self, url: str, token: str = "", extra: dict = None):
        raise ExtractError("Not implemented")

    async def list_batches(self, token: str):
        return []
