import os
from dotenv import load_dotenv

load_dotenv()

def _ids(s):
    return [int(x) for x in s.replace(" ", "").split(",") if x.strip()]

BOT_TOKEN   = os.getenv("BOT_TOKEN", "")
API_ID      = int(os.getenv("API_ID", "0") or 0)
API_HASH    = os.getenv("API_HASH", "")
SESSION     = os.getenv("SESSION_STRING", "")   # optional: user session if present
MONGO_URI   = os.getenv("MONGO_URI", "")
DB_NAME     = os.getenv("DB_NAME", "coach2tg")

ADMINS      = _ids(os.getenv("ADMINS", ""))
LOG_CHANNEL = int(os.getenv("LOG_CHANNEL", "0") or 0)

DEFAULT_QUALITY   = os.getenv("DEFAULT_QUALITY", "720")
FREE_DAILY_LIMIT  = int(os.getenv("FREE_DAILY_LIMIT", "15"))
MAX_CONCURRENT    = int(os.getenv("MAX_CONCURRENT", "1"))
AUTO_APPROVE      = os.getenv("AUTO_APPROVE", "false").lower() == "true"
PORT              = int(os.getenv("PORT", "8080"))

WORKDIR = "/tmp/coach2tg"
os.makedirs(WORKDIR, exist_ok=True)

TG_LIMIT = 2 * 1024 * 1024 * 1024 - 50_000_000   # 2 GB safety margin

NO_ACCESS = (
    "You don't have access yet.\n"
    "Send your Telegram ID to the admin and ask for approval.\n"
    "Get it with /id"
)
