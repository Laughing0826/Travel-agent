"""Settings, read once from the environment (or a .env file)."""
import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _secret(name: str) -> str:
    """A key, or nothing. "later" also means nothing, for hosts whose set-up form won't take an empty box."""
    value = os.getenv(name, "").strip()
    return "" if value.lower() in {"later", "none"} else value


# Render sets RENDER_EXTERNAL_URL to the address it gives the app.
BASE_URL = (os.getenv("BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "http://localhost:8000").rstrip("/")
DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
SECRET_KEY = os.getenv("SECRET_KEY", "")
ALLOWED_EMAILS = {e.strip().lower() for e in os.getenv("ALLOWED_EMAILS", "").split(",") if e.strip()}

GOOGLE_CLIENT_ID = _secret("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = _secret("GOOGLE_CLIENT_SECRET")
SERPAPI_KEY = _secret("SERPAPI_KEY")
ANTHROPIC_API_KEY = _secret("ANTHROPIC_API_KEY")

MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-6")
CHAT_BUDGET_USD = os.getenv("CHAT_BUDGET_USD", "2.00")

HOME_AIRPORT = os.getenv("HOME_AIRPORT", "HKG").upper()
CURRENCY = os.getenv("CURRENCY", "HKD").upper()
TIMEZONE = os.getenv("TIMEZONE", "Asia/Hong_Kong")

CHECK_HOURS = float(os.getenv("CHECK_HOURS", "12"))
MONTHLY_SEARCH_LIMIT = int(os.getenv("MONTHLY_SEARCH_LIMIT", "250"))

# Fares are looked up as a shopper in this country would see them.
COUNTRY = os.getenv("COUNTRY", "hk").lower()
FARE_LANGUAGE = os.getenv("FARE_LANGUAGE", "en")

# The AI scan only searches, and only links to, these Hong Kong sites.
HK_SITES = [s.strip().lower() for s in os.getenv("HK_SITES", (
    "hk.trip.com,cathaypacific.com,hkexpress.com,hongkongairlines.com,greaterbay-airlines.com,"
    "wingontravel.com,hutchgo.com,egltours.com,expedia.com.hk,skyscanner.com.hk,kayak.com.hk,"
    "flyagain.la,holidaysmart.io")).split(",") if s.strip()]
SCAN_HOURS = float(os.getenv("SCAN_HOURS", "48"))
MONTHLY_SCAN_LIMIT = int(os.getenv("MONTHLY_SCAN_LIMIT", "40"))

# The map. OpenStreetMap's own servers are free for light personal use; change these to use another provider.
TILE_URL = os.getenv("TILE_URL") or "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
GEOCODE_URL = os.getenv("GEOCODE_URL") or "https://nominatim.openstreetmap.org/search"

DEMO_MODE = _flag("DEMO_MODE")


def problems() -> list[str]:
    """Reasons the app must not start. Each one would leave it open or broken."""
    out = []
    if DEMO_MODE:
        if urlparse(BASE_URL).hostname not in {"localhost", "127.0.0.1"}:
            out.append("DEMO_MODE has no sign-in, so it only runs with a localhost BASE_URL.")
        return out
    if len(SECRET_KEY) < 32:
        out.append("SECRET_KEY must be at least 32 characters. Generate one with: "
                   "python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET):
        out.append("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are needed for Google sign-in.")
    if not ALLOWED_EMAILS:
        out.append("ALLOWED_EMAILS must list the Google accounts that may sign in.")
    return out
