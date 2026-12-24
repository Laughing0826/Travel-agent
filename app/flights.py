"""Where fares come from: Google Flights' Hong Kong edition through SerpApi, or simulated fares in demo mode."""
import hashlib
import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

import httpx

from . import config, db
from .i18n import tr

# httpx logs full URLs at INFO, and SerpApi's key travels in the URL.
logging.getLogger("httpx").setLevel(logging.WARNING)

CABIN = {"economy": 1, "premium_economy": 2, "business": 3, "first": 4}


class FareError(Exception):
    pass


class NoFares(FareError):
    pass


@dataclass
class Quote:
    price: float
    source: str
    airline: str | None = None
    stops: int | None = None
    duration_min: int | None = None
    departs: str | None = None
    level: str | None = None          # low / typical / high, as Google rates it
    typical_low: float | None = None
    typical_high: float | None = None
    url: str | None = None
    history: list[tuple[str, float]] = field(default_factory=list)


def source() -> str | None:
    if config.SERPAPI_KEY:
        return "google_flights"
    return "simulated" if config.DEMO_MODE else None


def take_quota(name: str, limit: int) -> bool:
    """Count one paid lookup against this month's limit. False when it's used up."""
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    with db.connect() as c:
        c.execute("INSERT OR IGNORE INTO quota VALUES(?,?,0)", (name, month))
        return c.execute("UPDATE quota SET used=used+1 WHERE name=? AND month=? AND used<?",
                         (name, month, limit)).rowcount == 1


def used_quota(name: str) -> int:
    r = db.one("SELECT used FROM quota WHERE name=? AND month=?",
               name, datetime.now(timezone.utc).strftime("%Y-%m"))
    return r["used"] if r else 0


async def fetch(watch: dict, checks_so_far: int = 0) -> Quote:
    kind = source()
    if kind == "simulated":
        return _simulated(watch, checks_so_far)
    if kind is None:
        raise FareError(tr("No fare source is set up. Add SERPAPI_KEY to the app's settings (Environment on Render)."))
    if not take_quota("fares", config.MONTHLY_SEARCH_LIMIT):
        raise FareError(tr("This month's limit of {n} fare lookups is used up.", n=config.MONTHLY_SEARCH_LIMIT))
    return await _google(watch)


def params_for(watch: dict) -> dict:
    p = {
        "engine": "google_flights", "departure_id": watch["origin"], "arrival_id": watch["destination"],
        "outbound_date": watch["depart_date"], "type": 1 if watch["return_date"] else 2,
        "adults": watch["adults"], "travel_class": CABIN[watch["cabin"]],
        "currency": watch["currency"], "gl": config.COUNTRY, "hl": config.FARE_LANGUAGE,
    }
    if watch["return_date"]:
        p["return_date"] = watch["return_date"]
    if watch["max_stops"] is not None:
        p["stops"] = watch["max_stops"] + 1  # SerpApi: 1 = direct, 2 = up to one stop, 3 = up to two
    return p


async def _google(watch: dict) -> Quote:
    try:
        async with httpx.AsyncClient(timeout=90) as http:
            r = await http.get("https://serpapi.com/search.json",
                               params=params_for(watch) | {"api_key": config.SERPAPI_KEY})
    except httpx.HTTPError:
        raise FareError(tr("Couldn't reach the fare service.")) from None  # the original names the key
    if r.status_code == 401:
        raise FareError(tr("SerpApi didn't accept SERPAPI_KEY."))
    if r.status_code == 429:
        raise FareError(tr("SerpApi's own search limit is used up."))
    try:
        body = r.json()
    except ValueError:
        raise FareError(tr("The fare service answered with status {status}.", status=r.status_code)) from None
    return parse_google(body)


def parse_google(body: dict) -> Quote:
    options = [o for o in body.get("best_flights", []) + body.get("other_flights", [])
               if isinstance(o.get("price"), (int, float))]
    if not options:
        message = str(body.get("error", ""))
        if message and "returned any results" not in message:
            raise FareError(tr("The fare service said: {message}", message=message[:200]))
        raise NoFares(tr("No fares were found for these dates. Airlines often open sales about 11 months ahead."))
    best = min(options, key=lambda o: o["price"])
    legs = best.get("flights") or []
    airlines = list(dict.fromkeys(leg["airline"] for leg in legs if leg.get("airline")))
    insights = body.get("price_insights") or {}
    typical = insights.get("typical_price_range") or []
    history = [(datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds"), float(p))
               for ts, p in insights.get("price_history") or []]
    return Quote(
        price=float(best["price"]), source="google_flights", airline=", ".join(airlines) or None,
        stops=max(len(legs) - 1, 0) if legs else None, duration_min=best.get("total_duration"),
        departs=legs[0].get("departure_airport", {}).get("time") if legs else None,
        level=insights.get("price_level"),
        typical_low=float(typical[0]) if len(typical) == 2 else None,
        typical_high=float(typical[1]) if len(typical) == 2 else None,
        url=(body.get("search_metadata") or {}).get("google_flights_url"), history=history)


def _simulated(watch: dict, n: int) -> Quote:
    seed = int(hashlib.sha256(f"{watch['origin']}{watch['destination']}".encode()).hexdigest(), 16)
    base = (1800 + seed % 5200) * watch["adults"] * (1 if watch["return_date"] else 0.6)
    wave = lambda k: round(base * (1 + 0.14 * math.sin(k / 6 + seed % 7) + 0.03 * math.sin(k * 2.3)))
    start = datetime.now(timezone.utc) - timedelta(days=45)
    history = [((start + timedelta(days=d)).isoformat(timespec="seconds"), float(wave(d))) for d in range(45)]
    price = wave(45 + n)
    low, high = round(base * 0.93), round(base * 1.08)
    return Quote(price=price, source="simulated", airline="Example Air",
                 stops=min(seed % 2, 2 if watch["max_stops"] is None else watch["max_stops"]),
                 duration_min=240 + seed % 500, departs=f"{watch['depart_date']} 09:15",
                 level="low" if price < low else "high" if price > high else "typical",
                 typical_low=low, typical_high=high, history=history)


def site_links(watch: dict) -> list[dict]:
    """The same search, opened on Hong Kong sites."""
    o, d = watch["origin"].split(",")[0], watch["destination"].split(",")[0]
    out, back, n = watch["depart_date"], watch["return_date"], watch["adults"]
    short = lambda day: date.fromisoformat(day).strftime("%y%m%d")
    text = f"Flights from {o} to {d} on {out}" + (f" through {back}" if back else " one way")
    trip = (f"https://hk.trip.com/flights/showfarefirst?dcity={o.lower()}&acity={d.lower()}&ddate={out}"
            + (f"&rdate={back}&triptype=rt" if back else "&triptype=ow")
            + f"&class=y&quantity={n}&locale=zh-HK&curr={watch['currency']}")
    return [
        {"name": "Google Flights HK",
         "url": f"https://www.google.com/travel/flights?q={quote(text)}&gl=HK&curr={watch['currency']}"},
        {"name": "Trip.com HK", "url": trip},
        {"name": "Skyscanner HK",
         "url": f"https://www.skyscanner.com.hk/transport/flights/{o.lower()}/{d.lower()}/{short(out)}/"
                + (f"{short(back)}/" if back else "") + f"?adultsv2={n}"},
        {"name": "KAYAK HK",
         "url": f"https://www.kayak.com.hk/flights/{o}-{d}/{out}" + (f"/{back}" if back else "")
                + (f"/{n}adults" if n > 1 else "")},
    ]
