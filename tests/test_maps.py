import asyncio
import io
import json
import zipfile
from types import SimpleNamespace

import httpx
import openpyxl
import pytest

from app import ai, config, db, maps, trips
from app.models import TripIn
from app.routes.account import account
from helpers import day

KYOTO = {"lat": 35.0116, "lon": 135.7681}
PLACES = {"fushimi inari": (34.9671, 135.7727), "kinkaku-ji": (35.0394, 135.7292), "nishiki market": (35.0050, 135.7649),
          "central": (22.2819, 114.1580), "springfield": (39.78, -89.65), "鹿苑寺": (35.0394, 135.7292)}


@pytest.fixture
def osm(web, monkeypatch):
    """Stands in for OpenStreetMap's search."""
    asked, state, real = [], SimpleNamespace(status=200), httpx.AsyncClient

    def answer(request):
        q = request.url.params["q"]
        asked.append((q, request.headers["user-agent"]))
        if state.status != 200:
            return httpx.Response(state.status)
        at = PLACES.get(q.lower().removesuffix(", kyoto"))
        return httpx.Response(200, json=[{"lat": str(at[0]), "lon": str(at[1]), "name": q, "display_name": f"{q}, somewhere"}] if at else [])
    monkeypatch.setattr(maps.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    monkeypatch.setattr(maps, "PAUSE", 0)
    monkeypatch.setattr(maps, "_claude_off", 0.0)
    db.run("UPDATE users SET find_places=1")
    return SimpleNamespace(asked=asked, state=state)


def trip(web, *items, **kw):
    t = web.post("/api/trips", json={"title": "Autumn", "destination": "Kyoto", "start_date": day(30), "end_date": day(33)} | kw).json()["id"]
    return t, [web.post(f"/api/trips/{t}/items", json={"title": "x", "kind": "activity", "day": day(30)} | i).json()["id"] for i in items]


def find_all(web, t):
    for _ in range(40):
        m = web.post(f"/api/trips/{t}/map/find").json()
        if not m["pending"]:
            return m
    raise AssertionError("never finished")


def test_places_are_found_once_and_the_plan_stays_private(web, osm):
    t, (inari, nowhere, packing) = trip(web, {"title": "Thousand gates", "location": "Fushimi Inari", "details": "secret"},
                                        {"location": "Qqqq"}, {"title": "Pack", "kind": "other"})
    first = web.get(f"/api/trips/{t}/map").json()
    assert first["pending"] == 2 and first["pins"] == [] and first["missing"] == [packing]
    m = find_all(web, t)
    assert [(p["item_id"], p["lat"]) for p in m["pins"]] == [(inari, 34.9671)] and sorted(m["missing"]) == [nowhere, packing]
    n = len(osm.asked)
    find_all(web, t)
    assert len(osm.asked) == n  # remembered, found or not
    assert not any("secret" in q or "gates" in q or "@" in q or "@" in who for q, who in osm.asked)
    db.run("UPDATE geocodes SET looked_at='2020-01-01T00:00:00+00:00'")
    assert web.get(f"/api/trips/{t}/map").json()["pending"] == 1  # only what wasn't there is asked again


def test_nothing_is_searched_until_someone_turns_it_on(web, osm):
    t, (i,) = trip(web, {"location": "Fushimi Inari"})
    web.put("/api/places/search", json={"on": False})
    m = web.get(f"/api/trips/{t}/map").json()
    assert (m["searching"], m["pending"], m["missing"]) == (False, 0, [i]) and web.get("/api/me").json()["find_places"] is False
    for r in (web.post(f"/api/trips/{t}/map/find"), web.post("/api/places/search", json={"trip_id": t, "text": "Central"})):
        assert r.status_code == 502 and "Turn on" in r.json()["detail"]
    assert osm.asked == []
    web.put("/api/places/search", json={"on": True})
    assert len(find_all(web, t)["pins"]) == 1


def test_a_new_person_starts_with_place_search_off(user):
    assert db.one("SELECT find_places FROM users WHERE id=?", user)["find_places"] == 0


def test_the_match_near_the_trip_wins_and_far_ones_are_refused(web, osm):
    t, (far, home, titled) = trip(web, {"location": "Springfield"}, {"location": "Central"}, {"title": "Kinkaku-ji"})
    m = find_all(web, t)
    at = {p["item_id"]: p["lat"] for p in m["pins"]}
    assert far in m["missing"] and round(at[home], 1) == 22.3  # Central, Hong Kong: near the home airport
    assert at[titled] == 35.0394  # no place given, but the title is one


@pytest.mark.parametrize("text, codes", [("CX500 HKG to KIX", ["HKG", "KIX"]), ("香港去大阪", ["HKG", "KIX"]), ("JAL 515 HND-CTS", ["HND", "CTS"]),
                                         ("Hong Kong to Tokyo", ["HKG", "NRT"]), ("ANA NH860", []), ("Fly home", [])])
def test_airports_come_from_the_flights_own_words(text, codes):
    assert maps._flight_ends(text) == codes


def test_flights_and_coordinates_need_no_search(web, osm):
    t, (fly, typed, link) = trip(web, {"title": "HKG to KIX", "kind": "flight"}, {"location": "35.0116, 135.7681"},
                                 {"location": "https://www.google.com/maps/@34.9671,135.7727,17z"})
    m = web.get(f"/api/trips/{t}/map").json()
    assert m["pending"] == 0 and osm.asked == [] and [p["code"] for p in m["pins"] if p["item_id"] == fly] == ["HKG", "KIX"]
    assert [leg["item_id"] for leg in m["legs"]] == [fly] and {p["item_id"] for p in m["pins"]} == {fly, typed, link}


def test_a_moved_pin_stays_until_the_place_changes(web, osm):
    t, (i,) = trip(web, {"title": "Gates", "location": "Fushimi Inari"})
    find_all(web, t)
    assert web.put(f"/api/items/{i}/pin", json={"lat": 34.9, "lon": 135.7}).status_code == 200
    body = {"title": "Gates at dawn", "kind": "activity", "day": day(30), "location": "Fushimi Inari"}
    web.put(f"/api/items/{i}", json=body)
    assert web.get(f"/api/trips/{t}/map").json()["pins"][0]["lat"] == 34.9
    web.put(f"/api/items/{i}", json=body | {"location": "Nishiki Market"})
    assert web.get(f"/api/trips/{t}/map").json()["pending"] == 1 and find_all(web, t)["pins"][0]["lat"] == 35.005
    assert web.put(f"/api/items/{i}/pin", json={"lat": 91, "lon": 0}).status_code == 422
    web.delete(f"/api/items/{i}")
    assert db.rows("SELECT * FROM pins") == []


def test_maps_are_private(web, osm):
    other = account("other@example.com", "Other")
    t = trips.create_trip(other, TripIn(title="Theirs"))
    i = db.insert("items", trip_id=t, kind="other", title="x")
    assert [web.get(f"/api/trips/{t}/map").status_code, web.post(f"/api/trips/{t}/map/find").status_code, web.get(f"/api/trips/{t}/trip.kml").status_code,
            web.put(f"/api/items/{i}/pin", json=KYOTO).status_code, web.post("/api/places/search", json={"trip_id": t, "text": "Central"}).status_code] == [404] * 5
    assert osm.asked == []


def test_a_busy_map_service_is_said_and_tried_again(web, osm):
    t, _ = trip(web, {"location": "Fushimi Inari"})
    osm.state.status = 429
    r = web.post(f"/api/trips/{t}/map/find")
    assert r.status_code == 502 and "busy" in r.json()["detail"] and db.rows("SELECT * FROM geocodes") == []
    osm.state.status = 200
    assert len(find_all(web, t)["pins"]) == 1


def test_searches_are_spaced_out(osm, monkeypatch):
    import time
    monkeypatch.setattr(maps, "PAUSE", 0.15)

    async def both():
        await asyncio.gather(maps._lookup("Central"), maps._lookup("Springfield"), maps._lookup("central"))
    start = time.monotonic()
    asyncio.run(both())
    assert time.monotonic() - start >= 0.15 and len(osm.asked) == 2


def test_search_puts_places_near_the_trip_first(web, osm):
    t, _ = trip(web)
    ask = lambda text: web.post("/api/places/search", json={"trip_id": t, "text": text}).json()
    assert ask("Kinkaku-ji")[0]["lat"] == 35.0394 and ask("35.0116, 135.7681")[0]["lon"] == 135.7681 and ask("Qqqq") == []


def test_claude_gives_names_but_never_coordinates(web, osm, monkeypatch):
    t, (gold, lunch) = trip(web, {"title": "Golden pavilion", "location": "金閣寺"}, {"title": "Free time"})
    calls = []

    async def ask(system, content, shape, **kw):
        calls.append(content)
        return ai.PlaceNames(items=[{"id": gold, "searches": ["鹿苑寺"]}, {"id": lunch, "searches": []}, {"id": 999, "searches": ["Central"]}]), set()
    monkeypatch.setattr(ai, "ask", ask)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "k")
    m = find_all(web, t)
    assert [p["item_id"] for p in m["pins"]] == [gold] and m["missing"] == [lunch] and len(calls) == 1
    find_all(web, t)
    assert len(calls) == 1 and "Golden pavilion" not in json.dumps(db.rows("SELECT * FROM geocodes"), ensure_ascii=False)


def test_the_map_works_when_claude_does_not(web, osm, monkeypatch):
    t, (i, _) = trip(web, {"title": "Golden pavilion", "location": "金閣寺"}, {"location": "Fushimi Inari"})

    async def ask(*a, **kw):
        raise ai.AIError("no")
    monkeypatch.setattr(ai, "ask", ask)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "k")
    m = find_all(web, t)
    assert m["missing"] == [i] and len(m["pins"]) == 1


# What My Maps exports: styles by icon number, and either named fields or a description made of them.
MY_MAP = """<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>京都之旅</name>
<Folder><name>行程</name>
<Placemark><name>關西機場</name><styleUrl>#icon-1504-000000</styleUrl><ExtendedData><Data name="日期"><value>2027/04/05</value></Data>
<Data name="時間"><value>下午 2:30</value></Data><Data name="類別"><value>交通</value></Data><Data name="圖示建議"><value>飛機</value></Data>
<Data name="詳細描述"><value>取 JR 周遊券</value></Data></ExtendedData><Point><coordinates>
 135.2440,34.4273,0 </coordinates></Point></Placemark>
<Placemark><name>伏見稻荷大社</name><description><![CDATA[日期: 2027/04/06<br>時間: 09:00 - 11:30<br>類別: 景點/活動<br>詳細描述: 千本鳥居]]></description>
<styleUrl>#icon-1535-673AB7-nodesc</styleUrl><Point><coordinates>135.7727,34.9671,0</coordinates></Point></Placemark>
<Placemark><name>旅館</name><description>Quiet room</description><styleUrl>#icon-1602-097138</styleUrl><Point><coordinates>135.76,35.0,0</coordinates></Point></Placemark>
<Placemark><name>Walk</name><LineString><coordinates>135,35,0 136,35,0</coordinates></LineString></Placemark>
<Placemark><name>Broken</name><Point><coordinates>999,999,0</coordinates></Point></Placemark>
</Folder></Document></kml>"""


def test_reads_a_my_maps_file(user):
    draft, notes = maps.read_kml("map.kml", MY_MAP.encode())
    air, inari, inn = draft.items
    assert (air.kind, air.day, air.start_time, air.details, air.lat) == ("flight", "2027-04-05", "14:30", "取 JR 周遊券", 34.4273)
    assert (inari.kind, inari.day, inari.start_time, inari.end_time, inari.details) == ("activity", "2027-04-06", "09:00", "11:30", "千本鳥居")
    assert (inn.kind, inn.day, inn.details) == ("hotel", None, "Quiet room")
    assert (draft.trip.title, draft.trip.start_date, draft.trip.end_date, draft.trip.timezone) == ("京都之旅", "2027-04-05", "2027-04-06", "Asia/Tokyo")
    assert len(notes) == 1  # the broken one is mentioned
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("doc.kml", MY_MAP)
    assert maps.read_kml("map.kmz", packed.getvalue())[0] == draft
    assert maps.read_kml("plan.pdf", b"%PDF-1.7") is None


def test_my_maps_file_is_imported_with_its_pins_and_without_claude(web, osm):
    draft = web.post("/api/import/file", files={"file": ("map.kml", MY_MAP.encode())}).json()["draft"]
    saved = web.post("/api/import/save", json={"draft": draft}).json()
    m = web.get(f"/api/trips/{saved['trip_id']}/map").json()
    assert saved["added"] == 3 and len(m["pins"]) == 3 and m["pending"] == 0 and osm.asked == []


def test_bad_map_files_are_refused(user):
    bomb = '<?xml version="1.0"{}?><!DOCTYPE k [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;">]><kml><Placemark><name>&b;</name></Placemark></kml>'
    big = io.BytesIO()
    with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("doc.kml", b"<kml>" + b" " * 30_000_000 + b"</kml>")
    other = io.BytesIO()
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("photo.jpg", b"x")
    for data in (bomb.format("").encode(), bomb.format(' encoding="UTF-16"').encode("utf-16"), b"<kml><oops", b"PK\x03\x04nonsense", b"", big.getvalue(), other.getvalue()):
        with pytest.raises(ValueError, match="can't be read"):
            maps.read_kml("map.kml", data)
    with pytest.raises(ValueError, match="only links"):
        maps.read_kml("map.kml", b"<kml><NetworkLink><Link><href>https://example.com</href></Link></NetworkLink></kml>")
    with pytest.raises(ValueError, match="no pins"):
        maps.read_kml("map.kml", b"<kml><Document><name>x</name></Document></kml>")


def test_a_map_survives_the_trip_to_my_maps_and_back(web, osm):
    t, _ = trip(web, {"title": "HKG to KIX", "kind": "flight", "start_time": "09:00", "end_time": "14:00"},
                {"title": "Inn <A&B>", "kind": "hotel", "end_day": day(32), "location": "Kinkaku-ji"},
                {"title": "Gates", "location": "Fushimi Inari", "details": "Go early\nBring water", "start_time": "08:00"}, title="秋天 京都")
    find_all(web, t)
    for lang in ("en", "yue"):
        web.put("/api/language", json={"lang": lang})
        r = web.get(f"/api/trips/{t}/trip.kml")
        assert "%E7%A7%8B" in r.headers["content-disposition"] and r.headers["content-type"].startswith("application/vnd.google-earth.kml+xml")
        draft, notes = maps.read_kml("trip.kml", r.content)
        assert notes == [] and draft.trip.title == "秋天 京都"
        assert sorted((i.kind, i.title, i.day, i.end_day, i.start_time, i.end_time, i.details) for i in draft.items) == sorted([
            ("activity", "Gates", day(30), None, "08:00", None, "Go early\nBring water"), ("hotel", "Inn <A&B>", day(30), day(32), None, None, None),
            ("flight", "HKG to KIX (HKG)", day(30), None, "09:00", "14:00", None), ("flight", "HKG to KIX (KIX)", day(30), None, "09:00", "14:00", None)])


MID = "1AbC-d_EfGhIjKlMnOpQrStUvWxYz012"


@pytest.mark.parametrize("link", [
    f"https://www.google.com/maps/d/viewer?mid={MID}&usp=sharing", f"https://www.google.com/maps/d/u/0/edit?hl=zh-HK&mid={MID}&ll=35,135&z=12",
    f"https://google.com.hk/maps/d/viewer?mid={MID}", f'<iframe src="https://www.google.com/maps/d/u/0/embed?mid={MID}&ehbc=2E312F" width="640"></iframe>',
    f'<iframe src="https://www.google.com/maps/d/embed?hl=en&amp;mid={MID}"></iframe>'])
def test_your_own_google_map_can_be_shown(web, link):
    t, _ = trip(web)
    assert web.put(f"/api/trips/{t}/my-map", json={"link": link}).json() == {"my_map": MID}
    assert web.get(f"/api/trips/{t}").json()["my_map"] == MID and web.get(f"/api/trips/{t}/map").json()["trip"]["my_map"] == MID
    web.put(f"/api/trips/{t}/my-map", json={"link": ""})
    assert web.get(f"/api/trips/{t}").json()["my_map"] is None


def test_only_google_my_maps_can_be_shown(web):
    t, _ = trip(web)
    for link in ("https://evil.example/maps/d/viewer?mid=" + MID, "https://google.com.evil.example/maps/d/viewer?mid=" + MID, "https://www.google.com/maps/@35,135,12z",
                 "https://www.google.com/maps/d/viewer?mid=short", "javascript:alert(1)//google.com/maps", "https://maps.app.goo.gl/abc"):
        r = web.put(f"/api/trips/{t}/my-map", json={"link": link})
        assert r.status_code == 400 and "My Maps" in r.json()["detail"], link
    policy = web.get("/").headers["content-security-policy"]
    assert "frame-src https://www.google.com/maps/d/;" in policy and "script-src" not in policy
    other = trips.create_trip(account("other@example.com", "Other"), TripIn(title="Theirs"))
    assert web.put(f"/api/trips/{other}/my-map", json={"link": ""}).status_code == 404


def test_pins_are_in_the_spreadsheet(web, osm):
    t, _ = trip(web, {"title": "Gates", "location": "Fushimi Inari"})
    find_all(web, t)
    sheet = openpyxl.load_workbook(io.BytesIO(web.get(f"/api/trips/{t}/trip.xlsx").content))["Plan"]
    head, row = [[c.value for c in r] for r in sheet.iter_rows(min_row=1, max_row=2)]
    assert row[head.index("Latitude")] == 34.9671 and row[head.index("Longitude")] == 135.7727
