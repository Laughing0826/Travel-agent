"""Puts a trip on a map: finds each place once, and reads and writes Google My Maps files.

Places are looked up with OpenStreetMap's free search, one a second at most as its rules ask, and every answer is
kept, so a place is only ever asked about once.
"""
import asyncio
import hashlib
import html
import io
import json
import re
import time
import zipfile
import zlib
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from math import asin, cos, radians, sin, sqrt
from xml.etree import ElementTree as ET

import airportsdata
import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
from pydantic import ValidationError

from . import ai, config, db, i18n, places, trips
from .i18n import tr
from .models import KIND_NAMES, Draft, PlacedItem, TripIn

AGENT = "PersonalTravelAgent/1.0 (self-hosted trip planner)"
NEAR, FAR, HOME = 300, 1500, 100  # km: at the destination, possible on the way, and around the home airport
KEPT = "(found!='[]' OR looked_at>?)"  # ask again after a month about places that weren't there
ASK_CLAUDE = "\0claude"
PAUSE = 1.1  # seconds between searches; OpenStreetMap allows one a second for the whole app
_turn = asyncio.Lock()
_last = 0.0
_claude_off = 0.0


class MapError(Exception):
    pass


# ---------- distances and airports ----------

def _km(a: dict, b: dict) -> float:
    la, lb = radians(a["lat"]), radians(b["lat"])
    h = sin((lb - la) / 2) ** 2 + cos(la) * cos(lb) * sin(radians(b["lon"] - a["lon"]) / 2) ** 2
    return 12742 * asin(min(1, sqrt(h)))


@lru_cache(1)
def _airports() -> dict[str, dict]:
    return {code: {"lat": a["lat"], "lon": a["lon"], "tz": a["tz"]} for code, a in airportsdata.load("IATA").items()}


def _cities(text: str) -> list[tuple[str, str]]:
    """Cities named in a text, in the order they appear, each with its main airport."""
    low = text.lower()
    found = sorted((low.find(name), name, codes.split(",")[0]) for name, _, codes in places.CITIES
                   if places._in(name, low))
    return [(name, code) for _, name, code in found]


def _flight_ends(text: str) -> list[str]:
    """Airports in a flight's own words: "CX500 HKG to KIX", "香港去大阪"."""
    known = {c for _, _, codes in places.CITIES for c in codes.split(",")}
    pair = re.findall(r"(?<![A-Za-z])([A-Z]{3})\s*(?:to|去|至|到|飛|→|➔|->|[-–—>/])\s*([A-Z]{3})(?![A-Za-z])", text)
    paired = {c for p in pair for c in p if c in _airports() and c != "JAL"}  # JAL is an airline here
    codes = [c for c in re.findall(r"(?<![A-Za-z])[A-Z]{3}(?![A-Za-z])", text) if c in known or c in paired]
    return list(dict.fromkeys(codes or [code for _, code in _cities(text)]))[:4]


# ---------- looking places up ----------

def _key(query: str) -> str:
    return " ".join(query.lower().split())[:300]


def _coordinates(text: str) -> dict | None:
    """Coordinates typed or pasted as a place, also inside a Google Maps link."""
    m = re.search(r"(-?\d{1,2}\.\d{3,})\s*[,，]\s*(-?\d{1,3}\.\d{3,})", text)
    if m and abs(float(m[1])) <= 85 and abs(float(m[2])) <= 180:
        return {"lat": float(m[1]), "lon": float(m[2])}


def _month_ago() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")


async def _lookup(query: str) -> list[dict]:
    """Up to five places by that name, best known first."""
    global _last
    async with _turn:
        if row := db.one(f"SELECT found FROM geocodes WHERE query=? AND {KEPT}", _key(query), _month_ago()):
            return json.loads(row["found"])
        await asyncio.sleep(max(0, _last + PAUSE - time.monotonic()))
        try:
            async with httpx.AsyncClient(timeout=20) as http:
                r = await http.get(config.GEOCODE_URL, params={"q": query, "format": "jsonv2", "limit": 5}, headers={
                    "User-Agent": AGENT, "Accept-Language": "zh-HK,zh,en" if i18n.current() == "yue" else "en"})
            if r.status_code != 200:
                raise MapError(tr("OpenStreetMap is busy. Try again in a few minutes."))
            found = [{"lat": round(float(p["lat"]), 6), "lon": round(float(p["lon"]), 6),
                      "name": p.get("name") or p["display_name"].split(",")[0], "label": p["display_name"]}
                     for p in r.json()]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise MapError(tr("Couldn't reach OpenStreetMap. Try again.")) from None
        finally:
            _last = time.monotonic()
        db.run("INSERT OR REPLACE INTO geocodes VALUES(?,?,?)", _key(query), json.dumps(found, ensure_ascii=False), db.now())
        return found


def _is_on(user_id: int) -> bool:
    return bool(db.one("SELECT find_places FROM users WHERE id=?", user_id)["find_places"])


def _must_be_on(user_id: int) -> None:
    if not _is_on(user_id):
        raise MapError(tr("Turn on place search first."))


async def search(user_id: int, trip_id: int, query: str) -> list[dict]:
    trip = trips.owned_trip(user_id, trip_id)
    _must_be_on(user_id)
    if at := _coordinates(query):
        return [at | {"name": "", "label": ""}]
    finder, found = _Finder(trip), await _lookup(query)
    if finder.cities and not any(finder.off_by(p) <= NEAR for p in found):
        found = await _lookup(f"{query}, {finder.cities[0][0]}") + found
    return sorted(found, key=lambda p: finder.off_by(p) > NEAR)[:6]


def _claude_ready() -> bool:
    return ai.enabled() and _claude_off <= time.monotonic()


class _Finder:
    """Works out where a trip's items are from what's already known, and what to look up next."""

    def __init__(self, trip: dict):
        self.trip = trip
        self.known = {r["query"]: r["found"] for r in db.rows(f"SELECT query, found FROM geocodes WHERE {KEPT}", _month_ago())}
        self.by_hand = {r["item_id"]: r for r in db.rows(
            "SELECT p.* FROM pins p JOIN items i ON i.id=p.item_id WHERE i.trip_id=?", trip["id"])}
        self.goal = (trip["destination"] or "").strip()
        self.cities = _cities(self.goal or trip["title"])
        self.centres = [_airports()[code] for _, code in self.cities if code in _airports()]
        if not self.centres and self.goal:
            self.centres = json.loads(self.known.get(_key(self.goal), "[]"))[:1]

    def claude_key(self, item: dict) -> str:
        text = f"{item['title']}|{item['location'] or ''}|{self.goal}"
        return f"{ASK_CLAUDE}{hashlib.sha256(text.encode()).hexdigest()}"  # so the plan's words aren't kept here

    def off_by(self, p: dict) -> float:
        return min((_km(p, c) for c in self.centres), default=0)

    def possible(self, p: dict) -> bool:
        home = _airports().get(config.HOME_AIRPORT)
        return self.off_by(p) <= FAR or bool(home and _km(p, home) <= HOME)

    def place(self, item: dict) -> tuple[list[dict], str | None]:
        """Where the item is (both ends, for a flight), or else the next search to make for it."""
        spot, where = self.by_hand.get(item["id"]), (item["location"] or "").strip()
        if spot and spot["place"] in ("", where):
            return [{"lat": spot["lat"], "lon": spot["lon"]}], None
        if at := _coordinates(where):
            return [at], None
        if item["kind"] == "flight" and (ends := _flight_ends(f"{item['title']} {where}")):
            return [{"lat": _airports()[c]["lat"], "lon": _airports()[c]["lon"], "code": c} for c in ends
                    if c in _airports()], None
        if where and self.goal and not self.cities and _key(self.goal) not in self.known:
            return [], self.goal
        first = re.split(r"[,，(（\n]", where)[0].strip()
        towns = [name for name, _ in self.cities[:2]]
        searches = [where, *(f"{where}, {t}" for t in towns), *(f"{first}, {t}" for t in towns)] if where else []
        asked = self.known.get(self.claude_key(item))
        by_name = not where and item["kind"] in ("hotel", "activity")  # its title may well be a place's name
        if by_name and self.centres and not _claude_ready():
            searches = [*(f"{item['title']}, {t}" for t in towns), item["title"]]
        others = []
        for q in list(dict.fromkeys(searches)) + (json.loads(asked) if asked else []):
            if _key(q) not in self.known:
                return [], q
            found = json.loads(self.known[_key(q)])
            if good := next((p for p in found if self.off_by(p) <= NEAR), None):
                return [good], None
            others += [p for p in found if where and self.possible(p)]
        if asked is None and _claude_ready():
            return [], ASK_CLAUDE
        return sorted(others, key=self.off_by)[:1], None


def of_trip(user_id: int, trip_id: int) -> dict:
    trip = trips.owned_trip(user_id, trip_id)
    items, finder, on = trips.trip_items(trip_id), _Finder(trip), _is_on(user_id)
    pins, legs, missing, pending = [], [], [], 0
    for item in items:
        spots, todo = finder.place(item)
        pins += [{"item_id": item["id"], "lat": p["lat"], "lon": p["lon"], "code": p.get("code")} for p in spots]
        legs += [{"item_id": item["id"], "points": [[a["lat"], a["lon"]], [b["lat"], b["lon"]]]}
                 for a, b in zip(spots, spots[1:])]
        if todo and on:
            pending += 1
        elif not spots:
            missing.append(item["id"])
    return {"trip": trip, "items": items, "pins": pins, "legs": legs, "missing": missing, "pending": pending, "searching": on,
            "centre": [finder.centres[0]["lat"], finder.centres[0]["lon"]] if finder.centres else None,
            "tiles": config.TILE_URL}


async def find_next(user_id: int, trip_id: int) -> dict:
    """Do one lookup, so an open map can show pins as they're found."""
    global _claude_off
    trip = trips.owned_trip(user_id, trip_id)
    _must_be_on(user_id)
    finder = _Finder(trip)
    todo = [(item, finder.place(item)[1]) for item in trips.trip_items(trip_id)]
    query = next((q for _, q in todo if q and q != ASK_CLAUDE), None)
    if query:
        await _lookup(query)
    elif unsure := [item for item, q in todo if q == ASK_CLAUDE]:
        try:
            names = await ai.place_names(trip, unsure)
            for item in unsure:
                db.run("INSERT OR REPLACE INTO geocodes VALUES(?,?,?)", finder.claude_key(item),
                       json.dumps(names.get(item["id"], []), ensure_ascii=False), db.now())
        except ai.AIError:
            _claude_off = time.monotonic() + 600  # carry on without it; those items can be placed by hand
    return of_trip(user_id, trip_id)


def set_my_map(user_id: int, trip_id: int, link: str) -> str | None:
    """Show someone's own Google My Maps map with the trip, from its link or the code Google gives to embed it."""
    trips.owned_trip(user_id, trip_id)
    found = re.search(r"//(?:www\.)?google\.[a-z.]{2,6}/maps/d/[^\s\"'<>]*?[?&](?:amp;)?mid=([\w.-]{10,100})", link)
    if link.strip() and not found:
        raise ValueError(tr("That isn't a Google My Maps link. It should contain google.com/maps/d/ and mid=."))
    db.update("trips", trip_id, my_map=found[1] if found else None)
    return found[1] if found else None


def set_pin(user_id: int, item_id: int, lat: float, lon: float) -> None:
    item = trips.owned_item(user_id, item_id)
    db.run("INSERT OR REPLACE INTO pins VALUES(?,?,?,?)", item_id, lat, lon, (item["location"] or "").strip())


# ---------- Google My Maps files ----------

# My Maps' own numbers and colours for its icons.
ICONS = {"flight": ("1504", "000000", "503-wht-blank_maps"), "hotel": ("1602", "097138", "503-wht-blank_maps"),
         "transport": ("1716", "01579B", "503-wht-blank_maps"), "food": ("1577", "C2185B", "503-wht-blank_maps"),
         "activity": ("1535", "673AB7", "503-wht-blank_maps"), "meeting": ("1899", "795548", "503-wht-blank_maps"),
         "other": ("1899", "0288D1", "503-wht-blank_maps")}
KIND_OF_ICON = {"1504": "flight", "1602": "hotel", "1716": "transport", "1532": "transport", "1577": "food", "1535": "activity"}
KIND_WORDS = [("flight", "航班|機票|飛機|機場|flight|airport"), ("hotel", "住宿|酒店|旅館|民宿|hotel|lodging|stay"),
              ("transport", "交通|火車|巴士|鐵路|transport|train|bus|ferry"), ("food", "餐|食|food|restaurant|cafe"),
              ("activity", "景點|活動|觀光|sight|activit|attraction|museum"), ("meeting", "會議|meeting")]
FIELDS = {"until": "結束日期|ends on|until", "day": "日期|date", "time": "時間|time", "kind": "類別|類型|category|type",
          "details": "描述|詳情|備註|description|details|notes", "location": "地點|地址|place|address|location"}


def _clean(text) -> str:
    return re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", str(text))


def build_kml(user_id: int, trip_id: int) -> bytes:
    m = of_trip(user_id, trip_id)
    items = {i["id"]: i for i in m["items"]}
    root = ET.Element("kml", xmlns="http://www.opengis.net/kml/2.2")
    doc = ET.SubElement(root, "Document")

    def add(parent, tag, text=None, **attrs):
        el = ET.SubElement(parent, tag, attrs)
        el.text = None if text is None else _clean(text)
        return el
    add(doc, "name", m["trip"]["title"])
    style = lambda kind: "icon-{0}-{1}".format(*ICONS[kind])
    for kind in sorted({items[p["item_id"]]["kind"] for p in m["pins"]}):
        _, colour, picture = ICONS[kind]
        icon = add(add(doc, "Style", id=style(kind)), "IconStyle")
        add(icon, "color", "ff" + "".join(re.findall("..", colour)[::-1]).lower())
        add(icon, "scale", "1")
        add(add(icon, "Icon"), "href", f"https://www.gstatic.com/mapspro/images/stock/{picture}.png")
    for p in m["pins"]:
        i = items[p["item_id"]]
        mark = add(doc, "Placemark")
        add(mark, "name", f"{i['title']} ({p['code']})" if p["code"] else i["title"])
        add(mark, "styleUrl", "#" + style(i["kind"]))
        clock = tr("{a} to {b}", a=i["start_time"], b=i["end_time"]) if i["start_time"] and i["end_time"] else i["start_time"]
        data = add(mark, "ExtendedData")
        for name, value in ((tr("Date"), i["day"]), (tr("Time"), clock), (tr("Ends on"), i["end_day"]),
                            (tr("Type"), tr(KIND_NAMES[i["kind"]])), (tr("Place"), i["location"]),
                            (tr("Details"), i["details"])):
            if value:
                add(add(data, "Data", name=name), "value", value)
        add(add(mark, "Point"), "coordinates", f"{p['lon']},{p['lat']},0")
    for leg in m["legs"]:
        mark = add(doc, "Placemark")
        add(mark, "name", items[leg["item_id"]]["title"])
        add(add(mark, "LineString"), "coordinates", " ".join(f"{lon},{lat},0" for lat, lon in leg["points"]))
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _day(text: str) -> str | None:
    m = re.search(r"(\d{4})\D{1,2}(\d{1,2})\D{1,2}(\d{1,2})", text or "")
    try:
        return date(*map(int, m.groups())).isoformat() if m else None
    except ValueError:
        return None


def _clocks(text: str) -> list[str]:
    out = []
    for before, h, m, after in re.findall(r"(上午|下午|晚上)?\s*(\d{1,2})[:：](\d{2})\s*([ap]\.?m)?", text or "", re.I):
        late = before in ("下午", "晚上") or after.lower().startswith("p")
        hour = int(h) + 12 if late and int(h) < 12 else 0 if int(h) == 12 and (before == "上午" or after.lower().startswith("a")) else int(h)
        if hour < 24 and int(m) < 60:
            out.append(f"{hour:02}:{m}")
    return out


def _field(name: str) -> str | None:
    return next((k for k, words in FIELDS.items() if re.search(words, name, re.I)), None)


def read_kml(name: str, data: bytes) -> tuple[Draft, list[str]] | None:
    """A plan from a map made in Google My Maps, pins included. None when the file isn't a map."""
    low = name.lower()
    if not (low.endswith((".kml", ".kmz")) or b"<kml" in data[:1000]):
        return None
    unreadable = ValueError(tr("That map file can't be read. Export it again from My Maps as KML or KMZ."))
    try:
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                inner = next(f for f in z.infolist() if f.filename.lower().endswith(".kml"))
                with z.open(inner) as f:
                    data = f.read(20_000_001)
        if len(data) > 20_000_000:
            raise unreadable
        root = fromstring(data, forbid_dtd=True)
    except (zipfile.BadZipFile, StopIteration, ET.ParseError, DefusedXmlException, NotImplementedError, RuntimeError,
            zlib.error):
        raise unreadable from None
    tag = lambda el: el.tag.rsplit("}", 1)[-1]
    child = lambda el, want: next((e for e in el.iter() if tag(e) == want), None)
    text = lambda el, want: ((e.text or "").strip() if (e := child(el, want)) is not None else "")

    items, unread = [], 0
    marks = [e for e in root.iter() if tag(e) == "Placemark"]
    for mark in marks:
        point = child(mark, "Point")
        if point is None:
            continue  # lines and shapes
        got: dict[str, str] = {}
        for e in mark.iter():
            if tag(e) in ("Data", "SimpleData") and (k := _field(e.get("name", ""))):
                got.setdefault(k, (e.text or "").strip() if tag(e) == "SimpleData" else text(e, "value"))
        about = html.unescape(re.sub("<[^>]+>", "", re.sub(r"<br\s*/?>|</p>|</div>", "\n", text(mark, "description")))).strip()
        if not got:
            for line in about.splitlines():
                k, _, v = re.sub("：", ":", line, count=1).partition(":")
                if v.strip() and len(k) < 40 and (f := _field(k)):
                    got.setdefault(f, v.strip())
            got.setdefault("details", "" if set(got) - {"details"} else about)
        icon = re.search(r"icon-(\d+)", text(mark, "styleUrl"))
        kind = next((k for k, words in KIND_WORDS if re.search(words, got.get("kind", ""), re.I)), None) \
            or "other"
        if kind in ("other", "transport"):  # an airport is often filed under transport, with an aeroplane pin
            kind = KIND_OF_ICON.get(icon[1] if icon else "", kind)
        clock, day, until = _clocks(got.get("time", "")), _day(got.get("day", "")), _day(got.get("until", ""))
        try:
            lon, lat = map(float, text(point, "coordinates").split(",")[:2])
            items.append(PlacedItem(
                kind=kind, title=(text(mark, "name") or tr("Pin"))[:300], day=day, lat=lat, lon=lon,
                end_day=until if day and until and until >= day else None, start_time=clock[0] if clock else None,
                end_time=clock[1] if len(clock) > 1 else None, location=got.get("location", "")[:300] or None,
                details=got.get("details", "")[:5000] or None))
        except (ValueError, ValidationError):
            unread += 1
    if not items:
        if child(root, "NetworkLink") is not None:
            raise ValueError(tr("That file only links to the map. Export it from My Maps again with “Keep data up to date” switched off."))
        raise ValueError(tr("There are no pins in that map."))
    items = sorted(items, key=lambda i: (i.day is None, i.day or "", i.start_time or ""))
    notes = [tr("{n} rows couldn't be read", n=unread + len(items) - 400 if len(items) > 400 else unread)] \
        if unread or len(items) > 400 else []
    items = items[:400]
    title = next((text(e, "name") for e in root.iter() if tag(e) == "Document"), "") or tr("Imported trip")
    days = [d for i in items for d in (i.day, i.end_day) if d]
    abroad = [_zone_at(i.lat, i.lon) for i in items if i.kind != "flight"] or [_zone_at(items[-1].lat, items[-1].lon)]
    trip = TripIn(title=title[:200], start_date=min(days, default=None), end_date=max(days, default=None),
                  timezone=Counter(abroad).most_common(1)[0][0])
    return Draft(trip=trip, items=items), notes


def _zone_at(lat: float, lon: float) -> str:
    """The time zone of the nearest airport, which is the zone there in all but a few border towns."""
    here = {"lat": lat, "lon": lon}
    close = [a for a in _airports().values() if abs(a["lat"] - lat) < 8] or list(_airports().values())
    return min(close, key=lambda a: _km(here, a))["tz"]
