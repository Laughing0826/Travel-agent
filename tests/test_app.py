import asyncio
import io
from datetime import timedelta
from types import SimpleNamespace as NS
from urllib.parse import parse_qs, urlparse

import pytest

from app import agent, ai, calendar_file, config, db, flights, google, main, monitor, trips
from app.models import ItemIn, TripIn, WatchIn


def day(n):
    return (trips.today() + timedelta(days=n)).isoformat()


def make_trip(uid, **kw):
    return trips.create_trip(uid, TripIn(**{"title": "Tokyo", "start_date": day(60), "end_date": day(63),
                                            "timezone": "Asia/Tokyo"} | kw))


def make_watch(uid, **kw):
    return monitor.create_watch(uid, WatchIn(**{"origin": "hkg", "destination": "NRT", "depart_date": day(60),
                                                "return_date": day(65)} | kw))


# ---------- plans ----------

def test_checks_find_clashes_missing_nights_and_overspend(user):
    t = make_trip(user, budget=1000)
    trips.add_item(user, t, ItemIn(kind="hotel", title="Inn", day=day(60), end_day=day(62), cost=1500))
    trips.add_item(user, t, ItemIn(title="Museum", day=day(61), start_time="10:00", end_time="12:00"))
    trips.add_item(user, t, ItemIn(title="Lunch", day=day(61), start_time="11:30", end_time="13:00"))
    trips.add_item(user, t, ItemIn(title="Tour", day=day(70), cost=50, currency="usd"))
    text = " ".join(c["text"] for c in trips.get_trip(user, t)["checks"])
    assert "“Lunch” starts before “Museum” ends" in text
    assert "No place to stay for the night of" in text
    assert "500 over budget" in text
    assert "outside the trip dates" in text
    assert "USD 50" in text


def test_times_across_zones_do_not_clash(user):
    t = make_trip(user)
    trips.add_item(user, t, ItemIn(kind="flight", title="Out", day=day(60), start_time="09:00", end_time="14:00",
                                   tz="Asia/Hong_Kong", end_tz="Asia/Tokyo"))
    trips.add_item(user, t, ItemIn(title="Train", day=day(60), start_time="14:30", end_time="15:30"))
    assert not any("starts before" in c["text"] for c in trips.get_trip(user, t)["checks"])


def test_import_drops_bad_fields_not_rows(user):
    row = dict(kind="activity", title="參觀凡爾賽宮", day="2027-02-30", start_time="9am", end_day=None, end_time=None,
               tz=None, end_tz=None, location=None, details=None, cost=None, currency=None, confirmation=None,
               booked=False)
    plan = ai.ReadPlan(title="巴黎", destination=None, start_date=None, end_date=None, timezone="Nowhere", currency=None,
                       budget=None, notes=None, items=[ai.ReadItem(**row)], watches=[], checklist=[], questions=["?"])
    draft, notes = ai.to_draft(plan)
    assert draft.items[0].title == "參觀凡爾賽宮" and draft.items[0].day is None and draft.trip.timezone is None
    assert len(notes) == 4


def test_reimport_skips_duplicates(web):
    draft = {"trip": {"title": "Rome"}, "items": [{"title": "Forum", "day": day(5)}]}
    first = web.post("/api/import/save", json={"draft": draft}).json()
    again = web.post("/api/import/save", json={"draft": draft, "trip_id": first["trip_id"]}).json()
    assert (first["added"], again["added"], again["skipped"]) == (1, 0, 1)


def test_reads_word_and_excel_files():
    from docx import Document
    from openpyxl import Workbook
    d, buf = Document(), io.BytesIO()
    d.add_paragraph("Day 1 第一天")
    d.add_table(1, 2).rows[0].cells[1].text = "Louvre"
    d.save(buf)
    text = ai.document("a.docx", buf.getvalue())["text"]
    assert "第一天" in text and "Louvre" in text
    w, buf = Workbook(), io.BytesIO()
    w.active.append(["Hotel", 22280])
    w.save(buf)
    assert "Hotel,22280" in ai.document("a.xlsx", buf.getvalue())["text"]
    assert ai.document("x.pdf", b"%PDF-1.7 ...")["type"] == "document"
    with pytest.raises(ai.AIError):
        ai.document("a.docx", b"not a zip")


def test_calendar_events(user):
    t = make_trip(user)
    trips.add_item(user, t, ItemIn(kind="hotel", title="Inn; east", day=day(60), end_day=day(62)))
    trips.add_item(user, t, ItemIn(title="Late show", day=day(61), start_time="23:30", end_time="01:00"))
    trip, items = trips.owned_trip(user, t), trips.trip_items(t)
    hotel, show = (google.event_body(i, trip) for i in items)
    assert hotel["end"]["date"] == day(62)
    assert show["end"]["dateTime"].startswith(day(62) + "T01:00")
    ics = calendar_file.build(trip, items, db.now())
    assert "SUMMARY:Inn\\; east" in ics and f"{day(61).replace('-', '')}T143000Z" in ics


# ---------- fares ----------

GOOGLE = {
    "best_flights": [{"price": 2400, "total_duration": 260, "flights": [
        {"airline": "Cathay Pacific", "departure_airport": {"id": "HKG", "time": "2027-03-01 09:00"}}]}],
    "other_flights": [{"price": 1980, "total_duration": 400, "flights": [
        {"airline": "HK Express", "departure_airport": {"time": "x"}}, {"airline": "HK Express"}]}, {"flights": []}],
    "price_insights": {"price_level": "low", "typical_price_range": [2100, 3300], "price_history": [[1790000000, 2500]]},
    "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights?x"}}


def test_google_fares_use_the_hong_kong_edition(user):
    p = flights.params_for(db.one("SELECT * FROM watches WHERE id=?", make_watch(user, max_stops=0)))
    assert (p["gl"], p["currency"], p["type"], p["stops"], p["departure_id"]) == ("hk", "HKD", 1, 1, "HKG")
    q = flights.parse_google(GOOGLE)
    assert (q.price, q.airline, q.stops, q.level, q.typical_low) == (1980, "HK Express", 1, "low", 2100)
    with pytest.raises(flights.NoFares):
        flights.parse_google({"error": "Google Flights hasn't returned any results for this query."})


def test_network_errors_never_show_the_key(user, monkeypatch):
    import httpx
    monkeypatch.setattr(config, "SERPAPI_KEY", "TOPSECRET")

    async def boom(self, url, **kw):
        raise httpx.ConnectError(f"failed {url}?{kw['params']}")
    monkeypatch.setattr(httpx.AsyncClient, "get", boom)
    w = make_watch(user)
    asyncio.run(monitor.check(w))
    saved = db.one("SELECT last_error FROM watches WHERE id=?", w)["last_error"]
    assert saved and "TOPSECRET" not in saved


def base(**kw):
    return {"currency": "HKD", "target_price": None, "paid_price": None, "last_alert_price": None} | kw


@pytest.mark.parametrize("watch,earlier,price,level,last,expected", [
    (base(target_price=2000), [], 1900, None, None, "target"),
    (base(target_price=2000), [2500], 1990, None, None, "target"),
    (base(target_price=2000, last_alert_price=1900), [1900], 1890, None, None, None),   # already told
    (base(target_price=2000, last_alert_price=1900), [2300], 1950, None, None, "target"),  # rose, then fell again
    (base(), [2500, 2400], 2000, None, None, None),                                      # too few checks
    (base(), [2500, 2400, 2450], 2300, None, None, "new_low"),
    (base(), [2500, 2400, 2450], 2390, None, None, None),                                # 0.4% isn't news
    (base(), [2500], 2450, "low", "typical", "good_price"),
    (base(), [2000], 2400, None, None, "rising"),
    (base(paid_price=3000), [3000], 2700, "low", "high", "below_paid"),
    (base(paid_price=3000), [2000], 2950, None, None, None),
])
def test_alert_rules(watch, earlier, price, level, last, expected):
    hit = monitor.decide(watch, earlier, flights.Quote(price=price, source="t", level=level), last)
    assert (hit[0] if hit else None) == expected


def test_check_logs_prices_and_alerts_once(user):
    w = make_watch(user, target_price=999999)
    asyncio.run(monitor.check(w))
    asyncio.run(monitor.check(w))
    alerts = db.rows("SELECT * FROM alerts")
    assert len(alerts) == 1 and alerts[0]["title"].startswith("[Simulated]")
    assert monitor.view(monitor.owned_watch(user, w))["stats"]["simulated"]


def test_monthly_limit_stops_lookups(user, monkeypatch):
    assert [flights.take_quota("fares", 2) for _ in range(3)] == [True, True, False]
    monkeypatch.setattr(config, "SERPAPI_KEY", "k")
    monkeypatch.setattr(config, "MONTHLY_SEARCH_LIMIT", 100)
    for _ in range(5):
        make_watch(user)
    assert monitor.check_interval() > timedelta(hours=40)


# ---------- Hong Kong site scan ----------

def deal(url, **kw):
    return ai.FoundDeal(**{"title": "Sale", "url": url, "price_per_adult": 1500, "currency": "HKD",
                           "trip_type": "return", "dates_match": "yes", "travel_period": None, "book_by": None} | kw)


def test_scan_keeps_only_real_results_from_hk_sites():
    good = "https://www.hkexpress.com/zh-hk/sale"
    scan = ai.Scan(note="", deals=[
        deal(good), deal("https://hk.trip.com/made-up"), deal("https://evil.com/hkexpress.com"),
        deal("https://nothkexpress.com/x"), deal(good, book_by="2020-01-01")])
    seen = {good, "https://evil.com/hkexpress.com", "https://nothkexpress.com/x"}
    assert [d["url"] for d in ai.grounded(scan, seen)] == [good]


def test_deal_alerts_once_and_only_when_it_beats_the_goal(user, monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "k")
    found = ai.grounded(ai.Scan(note="ok", deals=[deal("https://hk.trip.com/a")]), {"https://hk.trip.com/a"})

    async def fake(_):
        return found, "One offer."
    monkeypatch.setattr(ai, "scan_sites", fake)
    w = make_watch(user, target_price=3000, adults=2)
    asyncio.run(monitor.scan(w))
    asyncio.run(monitor.scan(w))
    assert [a["kind"] for a in db.rows("SELECT kind FROM alerts")] == ["hk_deal"]
    watch = monitor.owned_watch(user, w)
    assert not monitor.deal_beats(watch | {"target_price": 2900}, found[0], None)      # 2 x 1500 is over
    assert not monitor.deal_beats(watch, found[0] | {"trip_type": "one_way"}, None)
    assert not monitor.deal_beats(watch, found[0] | {"dates_match": "no"}, None)
    assert not monitor.deal_beats(watch, found[0] | {"currency": "TWD"}, None)


def test_links_open_hong_kong_sites(user):
    for link in flights.site_links(monitor.owned_watch(user, make_watch(user)))[1:]:
        assert ai.on_hk_site(link["url"])


# ---------- access ----------

def test_api_needs_sign_in_and_header(web):
    from fastapi.testclient import TestClient
    assert TestClient(main.app).get("/api/trips").status_code == 401
    assert web.post("/api/trips", json={"title": "x"}, headers={"x-travel-agent": ""}).status_code == 403


def test_users_cannot_reach_each_others_data(web, user):
    other = main.account("other@example.com", "Other")
    t, w = make_trip(other), make_watch(other)
    i = trips.add_item(other, t, ItemIn(title="Private"))
    c = db.one("SELECT id FROM checklist WHERE trip_id=?", t)["id"]
    calls = [("get", f"/api/trips/{t}", None), ("put", f"/api/trips/{t}", {"title": "x"}),
             ("delete", f"/api/trips/{t}", None), ("post", f"/api/trips/{t}/items", {"title": "x"}),
             ("put", f"/api/items/{i}", {"title": "x"}), ("delete", f"/api/items/{i}", None),
             ("put", f"/api/checklist/{c}", {"done": True}), ("delete", f"/api/checklist/{c}", None),
             ("get", f"/api/trips/{t}/trip.ics", None), ("patch", f"/api/watches/{w}", {"active": False}),
             ("delete", f"/api/watches/{w}", None), ("post", f"/api/watches/{w}/check", None),
             ("post", f"/api/watches/{w}/scan", None), ("post", f"/api/watches/{w}/advice", None),
             ("post", "/api/watches", {"origin": "HKG", "destination": "NRT", "depart_date": day(9), "trip_id": t}),
             ("post", "/api/import/save", {"draft": {"trip": {"title": "x"}}, "trip_id": t})]
    for method, url, body in calls:
        r = web.request(method, url, json=body)
        assert r.status_code == 404, (method, url, r.status_code)
    mine = make_watch(user)
    assert web.patch(f"/api/watches/{mine}", json={"trip_id": t}).status_code == 404


@pytest.fixture
def real(user, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(config, "DEMO_MODE", False)
    return TestClient(main.app, headers={"x-travel-agent": "1"}, follow_redirects=False)


def sign_in(client, monkeypatch, email, *, path="/auth/login", verified=True, tokens=None):
    async def exchange(code, verifier):
        return tokens or {"access_token": "a"}, {"email": email, "email_verified": verified, "name": "N"}
    monkeypatch.setattr(google, "exchange", exchange)
    ask = parse_qs(urlparse(client.get(path).headers["location"]).query)
    return ask, client.get(f"/auth/callback?code=c&state={ask['state'][0]}").headers["location"]


def test_only_listed_google_accounts_get_in(real, monkeypatch):
    ask, _ = sign_in(real, monkeypatch, "stranger@example.com")
    assert ask["scope"] == ["openid email profile"] and ask["code_challenge_method"] == ["S256"]
    assert real.get("/api/me").status_code == 401
    sign_in(real, monkeypatch, "me@example.com", verified=False)
    assert real.get("/api/me").status_code == 401
    sign_in(real, monkeypatch, "Me@Example.com")
    assert real.get("/api/me").json()["email"] == "me@example.com"
    monkeypatch.setattr(config, "ALLOWED_EMAILS", {"someone@example.com"})
    assert real.get("/api/me").status_code == 401


def test_forged_callback_is_refused(real):
    real.get("/auth/login")
    assert real.get("/auth/callback?code=c&state=wrong").headers["location"] == "/?notice=expired"


def test_google_token_is_encrypted_and_other_accounts_cannot_connect(real, monkeypatch):
    sign_in(real, monkeypatch, "me@example.com")
    grant = {"access_token": "a", "refresh_token": "REFRESH", "scope": google.FEATURES["calendar"]}
    monkeypatch.setattr(config, "ALLOWED_EMAILS", {"me@example.com", "you@example.com"})
    _, where = sign_in(real, monkeypatch, "you@example.com", path="/auth/connect/calendar", tokens=grant)
    assert where == "/?notice=other_account"
    sign_in(real, monkeypatch, "me@example.com", path="/auth/connect/calendar", tokens=grant)
    assert real.get("/api/me").json()["features"] == {
        "calendar": True, "email_alerts": False, "drive_save": False, "drive": False, "gmail": False}
    assert "REFRESH" not in db.one("SELECT refresh_token FROM users WHERE email='me@example.com'")["refresh_token"]


def test_unsafe_settings_stop_the_app(monkeypatch):
    monkeypatch.setattr(config, "BASE_URL", "https://trips.example.com")
    assert config.problems()
    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "ALLOWED_EMAILS", set())
    assert any("ALLOWED_EMAILS" in p for p in config.problems())


# ---------- assistant ----------

class FakeClaude:
    """Just enough of the Managed Agents API to run one turn, with a dropped stream in the middle."""

    def __init__(self):
        self.log, self.made, self.streams = [], [], 0
        self.beta = NS(environments=NS(create=self._make("env")), agents=NS(create=self._make("agent"), update=None),
                       sessions=NS(create=self._make("session"), events=self))

    def _make(self, kind):
        async def create(**kw):
            self.made.append((kind, kw))
            return NS(id=f"{kind}_1")
        return create

    def with_options(self, **_):
        return self

    def _add(self, type_, **kw):
        self.log.append(NS(id=f"e{len(self.log)}", type=type_, processed_at=1, **kw))

    async def send(self, session, events):
        for e in events:
            if e["type"] == "user.message":
                self._add("user.message")
                self._add("agent.custom_tool_use", name="create_trip", input={"title": "Osaka"},
                          evaluated_permission="allow")
                self._add("agent.custom_tool_use", name="get_trip", input={"trip_id": 999},
                          evaluated_permission="allow")
                self._add("session.status_idle", stop_reason=NS(type="requires_action"))
            else:
                self._add("user.custom_tool_result", custom_tool_use_id=e["custom_tool_use_id"],
                          is_error=e["is_error"], content=e["content"])
                if sum(x.type == "user.custom_tool_result" for x in self.log) == 2:
                    self._add("agent.message", content=[NS(type="text", text="Added Osaka.")])
                    self._add("session.status_idle", stop_reason=NS(type="end_turn"))

    async def _iter(self, items):
        for i in items:
            yield i

    def list(self, session):
        return self._iter(list(self.log))

    async def stream(self, session):
        self.streams += 1
        outer = self

        class S:
            async def __aenter__(self):
                return outer._iter([])  # ends at once, like a dropped connection

            async def __aexit__(self, *a):
                return False
        return S()


def test_assistant_runs_tools_once_and_survives_a_dropped_stream(user, monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(ai, "client", lambda: fake)

    async def go():
        agent.send(user, "Add an Osaka trip")
        with pytest.raises(ValueError):
            agent.send(user, "again")
        await agent._busy[user]
    asyncio.run(go())
    assert [t["title"] for t in trips.list_trips(user)] == ["Osaka"]
    assert [m["text"] for m in agent.transcript(user)["messages"]] == ["Add an Osaka trip", "Added Osaka."]
    assert sorted(e.is_error for e in fake.log if e.type == "user.custom_tool_result") == [False, True]
    assert fake.streams == 2
    session = dict(fake.made)["session"]
    assert session["async_tools"] == {"type": "enabled"} and session["budget"]["type"] == "limit"


def test_agent_tools_cannot_delete_send_or_book():
    names = {t["name"] for t in agent.definition()["tools"]}
    assert not any(w in n for n in names for w in ("delete", "remove", "email", "book", "pay"))
    assert all(t["input_schema"]["type"] == "object" for t in agent.definition()["tools"])


def test_reminders_are_sent_once_per_stage(user):
    make_trip(user, start_date=day(2), end_date=day(4))
    asyncio.run(monitor.remind())
    asyncio.run(monitor.remind())
    alerts = db.rows("SELECT * FROM alerts")
    assert len(alerts) == 1 and "in 2 days" in alerts[0]["title"] and "Passport" in alerts[0]["body"]


def test_mail_only_goes_to_the_user_and_html_is_stripped():
    assert google.strip_html("<style>x</style><p>CX&nbsp;520</p><script>bad()</script>") == "CX 520"


# ---------- languages ----------

def _keys_in(path, call):
    import ast
    return {n.args[0].value for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.Call)
            and getattr(n.func, "id", "") == call and n.args and isinstance(n.args[0], ast.Constant)}


def test_every_server_sentence_has_cantonese():
    import re
    from pathlib import Path
    from app.i18n import YUE
    used = set().union(*(_keys_in(p, "tr") for p in Path("app").glob("*.py")))
    used |= set(trips.STARTER_CHECKLIST) | set(agent.STOPPED.values())
    missing = used - YUE.keys()
    assert not missing, missing
    holes = lambda s: set(re.findall(r"{(\w+)}", s))
    assert not [k for k, v in YUE.items() if holes(k) != holes(v)]


def test_cantonese_reaches_checks_errors_and_alerts(web, user):
    assert web.put("/api/language", json={"lang": "yue"}).status_code == 200
    assert web.get("/api/me").json()["lang"] == "yue"
    t = web.post("/api/trips", json={"title": "東京", "start_date": day(2), "end_date": day(4)}).json()["id"]
    web.post(f"/api/trips/{t}/items", json={"title": "行山", "day": day(2)})
    trip = web.get(f"/api/trips/{t}").json()
    assert "未有地方住" in trip["checks"][0]["text"] and trip["checklist"][2]["text"] == "旅遊保險"
    assert web.get("/api/trips/999").json()["detail"] == "搵唔到呢個旅程。"
    bad = web.post("/api/watches", json={"origin": "HK", "destination": "NRT", "depart_date": day(9)}).json()
    assert "機場代碼" in bad["detail"][0]["msg"]

    async def from_the_background():
        from app import i18n
        i18n.use("en")  # the monitor loop starts with no user
        await monitor.remind()
    asyncio.run(from_the_background())
    alert = db.one("SELECT * FROM alerts")
    assert alert["title"] == "東京 仲有 2 日出發" and "要處理" in alert["body"]
    web.put("/api/language", json={"lang": "en"})
    assert web.get("/api/trips/999").json()["detail"] == "That trip doesn't exist."
    assert web.put("/api/language", json={"lang": "xx"}).status_code == 422


def test_every_screen_text_has_cantonese():
    import re
    from pathlib import Path
    yue = dict(re.findall(r'"((?:[^"\\]|\\.)*)":\s*"((?:[^"\\]|\\.)*)"', Path("app/static/yue.js").read_text()))
    code, page = Path("app/static/app.js").read_text(), Path("app/static/index.html").read_text()
    used = set(re.findall(r'\bT\((?:[^"()]*\? )?"((?:[^"\\]|\\.)*)"', code)) | set(re.findall(r'data-t="([^"]*)"', page))
    used |= set(re.findall(r'\["\w+", "([A-Z][^"]+)"', code[code.index("const F = {"):code.index("function form(")]))
    missing = used - yue.keys()
    assert len(used) > 150 and not missing, missing
    holes = lambda s: set(re.findall(r"{(\w+)}", s))
    assert not [k for k, v in yue.items() if holes(k) != holes(v)]


# ---------- spending ----------

def _group(web, **trip):
    t = web.post("/api/trips", json={"title": "北海道", "currency": "JPY"} | trip).json()["id"]
    alex = web.post(f"/api/trips/{t}/people", json={"name": "Alex"}).json()["id"]
    me = next(p["id"] for p in web.get(f"/api/trips/{t}/spending").json()["people"] if p["is_me"])

    def add(**e):
        body = {"title": "x", "day": "2026-08-04", "payer_id": me, "shares": {me: 1, alex: 1}} | e
        return web.post(f"/api/trips/{t}/expenses", json=body)
    return t, me, alex, add, lambda: web.get(f"/api/trips/{t}/spending").json()


def test_split_always_adds_up():
    from app.spending import split
    assert split(100, [1, 1, 1]) == [34, 33, 33] and split(100, [1, 1, 1], turn=1) == [33, 33, 34]
    assert split(1001, [2, 1]) == [667, 334] and split(5, [1, 0]) == [5, 0]
    for total in range(1, 400, 7):
        for w in ([1, 1, 1], [0.5, 1.5, 3], [1, 2, 3, 4, 5, 6, 7], [33.33, 66.67]):
            parts = split(total, w, total)
            assert sum(parts) == total and all(abs(p - total * x / sum(w)) < 1 for p, x in zip(parts, w))


def test_settling_clears_every_balance():
    from app.spending import settle
    for b in ({1: 500, 2: -200, 3: -300}, {1: -7, 2: -3, 3: 4, 4: 6}, {1: 0, 2: 0}, {}):
        left = dict(b)
        for a, c, v in settle(b):
            assert v > 0
            left[a] += v
            left[c] -= v
        assert not any(left.values()) and len(settle(b)) <= max(len(b) - 1, 0)


def test_spending_totals_refunds_and_transfers(web):
    t, me, alex, add, now = _group(web)
    assert add(amount=3001, category="food").status_code == 200
    add(amount=1000, payer_id=alex, category="food", shares={me: 1})             # Alex paid for me alone
    add(amount=600, kind="income", category="shopping", day="2026-08-05")        # tax refund, shared
    add(amount=900, split="shares", shares={me: 2, alex: 1}, category="transport")
    add(amount=1000, split="amounts", shares={me: 300, alex: 700}, category="hotel")
    s = now()
    assert s["total"] == 3001 + 1000 - 600 + 900 + 1000
    assert s["mine"] in (1500 + 1000 - 300 + 600 + 300, 1501 + 1000 - 300 + 600 + 300)
    assert sum(p["share"] for p in s["people"]) == s["total"] == sum(p["paid"] for p in s["people"])
    assert sum(p["balance"] for p in s["people"]) == 0
    assert sum(c["total"] for c in s["categories"]) == s["total"] == sum(d["total"] for d in s["days"])
    assert sum(c["mine"] for c in s["categories"]) == s["mine"]
    debt = s["settle"][0]
    assert (debt["from_id"], debt["to_id"]) == (alex, me)
    add(kind="transfer", amount=debt["amount"], payer_id=alex, to_id=me, shares={})
    after = now()
    assert after["settle"] == [] and after["total"] == s["total"] and after["mine"] == s["mine"]


def test_other_currencies_use_the_given_rate(web):
    t, me, alex, add, now = _group(web, currency="HKD")
    assert "JPY" in add(amount=1000, currency="JPY").json()["detail"]
    assert add(amount=1000, currency="JPY", rate=0.0512).status_code == 200
    s = now()
    assert s["total"] == 51.2 and s["mine"] == 25.6 and s["rates"] == {"JPY": 0.0512}
    trip = {"title": "a", "currency": "USD"}
    assert web.put(f"/api/trips/{t}", json=trip).status_code == 400
    assert web.put(f"/api/trips/{t}", json=trip | {"currency": "HKD"}).status_code == 200
    assert web.get(f"/api/trips/{t}").json()["spent"] == 51.2


def test_expenses_are_checked_and_can_change(web):
    t, me, alex, add, now = _group(web)
    assert add(amount=100, split="amounts", shares={me: 10, alex: 20}).status_code == 422
    assert add(amount=100, shares={}).status_code == 422 and add(amount=0).status_code == 422
    assert add(amount=100, kind="transfer", to_id=me).status_code == 422
    assert add(amount=100, payer_id=9999).status_code == 404
    e = add(amount=100, payer_id=alex).json()["id"]
    assert "Alex" in web.delete(f"/api/people/{alex}").json()["detail"]
    body = {"title": "y", "day": "2026-08-04", "amount": 250, "payer_id": me, "shares": {me: 1}}
    assert web.put(f"/api/expenses/{e}", json=body).status_code == 200
    s = now()
    assert (s["total"], s["mine"], s["settle"], len(s["expenses"])) == (250, 250, [], 1)
    assert web.delete(f"/api/people/{alex}").status_code == 200 and web.delete(f"/api/people/{me}").status_code == 400
    assert web.delete(f"/api/expenses/{e}").status_code == 200 and now()["total"] == 0


def test_booked_plan_items_can_be_recorded_once(web):
    t, me, alex, add, now = _group(web)
    i = web.post(f"/api/trips/{t}/items", json={"title": "Inn", "kind": "hotel", "cost": 9000, "booked": True}).json()["id"]
    assert [u["id"] for u in now()["unrecorded"]] == [i]
    add(amount=9000, item_id=i)
    assert now()["unrecorded"] == []


def test_spending_is_private(web, user):
    t, me, alex, add, now = _group(web)
    e = add(amount=100).json()["id"]
    other = main.account("other@example.com", "Other")
    theirs = make_trip(other)
    with pytest.raises(trips.NotFound):
        from app import spending
        spending.summary(other, t)
    for call in (lambda: spending.remove_expense(other, e), lambda: spending.remove_person(other, alex)):
        with pytest.raises(trips.NotFound):
            call()
    assert web.get(f"/api/trips/{theirs}/spending").status_code == 404
    assert web.post(f"/api/trips/{theirs}/expenses", json={"title": "x", "day": "2026-08-04", "amount": 1,
                                                           "payer_id": me, "shares": {me: 1}}).status_code == 404


def test_assistant_records_an_expense(user):
    t = make_trip(user, currency="JPY")
    run = lambda tool, **a: asyncio.run(agent.call_tool(user, tool, a))
    run("add_traveller", trip_id=t, name="Alex")
    run("add_expense", trip_id=t, title="Lunch", amount=3000, day=day(60), category="food", paid_by="alex")
    import json
    s = json.loads(run("get_trip_spending", trip_id=t))
    assert s["total"] == 3000 and s["mine"] == 1500 and s["settle"][0]["amount"] == 1500
    with pytest.raises(ValueError, match="Travellers"):
        run("add_expense", trip_id=t, title="Tea", amount=1, day=day(60), paid_by="Nobody")


# ---------- receipt photos ----------

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200


def _receipt(**kw):
    return ai.ReadReceipt(**{"is_receipt": True, "title": "セイコーマート", "total": 1234, "currency": "jpy",
                             "day": trips.today().isoformat(), "category": "food", "unsure": None} | kw)


def test_receipt_stays_with_its_expense(web):
    t, me, alex, add, now = _group(web)
    send = lambda data=JPEG: web.post(f"/api/trips/{t}/receipts", files={"file": ("r.jpg", data, "image/jpeg")})
    r = send().json()["id"]
    e = add(amount=100, receipt_id=r).json()["id"]
    assert now()["expenses"][0]["receipt_id"] == r
    shown = web.get(f"/api/receipts/{r}")
    assert shown.content == JPEG and shown.headers["content-type"] == "image/jpeg"
    assert shown.headers["x-content-type-options"] == "nosniff"
    assert add(amount=5, receipt_id=r).status_code == 404  # already belongs to another expense
    web.delete(f"/api/receipts/{r}")
    assert web.get(f"/api/receipts/{r}").status_code == 200  # only unsaved photos can be dropped this way
    r2, body = send().json()["id"], {"title": "y", "day": "2026-08-04", "amount": 1, "payer_id": me, "shares": {me: 1}}
    assert web.put(f"/api/expenses/{e}", json=body | {"receipt_id": r2}).status_code == 200
    assert web.get(f"/api/receipts/{r}").status_code == 404
    web.delete(f"/api/expenses/{e}")
    assert not db.rows("SELECT id FROM receipts")


def test_receipt_uploads_are_checked_and_private(web, user, monkeypatch):
    t, *_ = _group(web)
    send = lambda data: web.post(f"/api/trips/{t}/receipts", files={"file": ("r.jpg", data, "image/jpeg")})
    from app import spending
    for bad in (b"<svg onload=alert(1)>", b"", JPEG + b"0" * spending.MAX_PHOTO):
        assert send(bad).status_code == 400
    r = send(JPEG).json()["id"]
    assert web.post(f"/api/receipts/{r}/read").status_code == 502  # no Claude key: the photo is still kept
    other = main.account("other@example.com", "Other")
    with pytest.raises(trips.NotFound):
        spending.owned_receipt(other, r)
    db.run("UPDATE receipts SET created_at='2020-01-01T00:00:00+00:00'")
    r2 = send(JPEG).json()["id"]
    assert [x["id"] for x in db.rows("SELECT id FROM receipts")] == [r2]


def test_receipt_values_are_sanity_checked(user, monkeypatch):
    trip = trips.owned_trip(user, make_trip(user, currency="JPY"))

    def read(**kw):
        async def fake(system, content, shape):
            assert content[0]["source"]["media_type"] == "image/jpeg" and "JPY" in content[1]["text"]
            return _receipt(**kw), set()
        monkeypatch.setattr(ai, "ask", fake)
        return asyncio.run(ai.read_receipt("image/jpeg", JPEG, trip))
    good = read()
    assert (good["amount"], good["currency"], good["notes"]) == (1234, "JPY", [])
    odd = read(total=-5, currency="yen!", day="0008-08-04", unsure="Faded.")
    assert odd["amount"] is odd["currency"] is odd["day"] is None and len(odd["notes"]) == 3
    with pytest.raises(ai.AIError):
        read(is_receipt=False)


def test_receipt_request_through_the_real_sdk(user, monkeypatch):
    """The SDK builds the request and parses the stream; only the network is faked."""
    import json
    import anthropic
    import httpx2
    sent = {}

    def answer(request):
        sent.update(json.loads(request.content))
        msg = {"id": "m", "type": "message", "role": "assistant", "model": config.MODEL, "content": [],
               "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
        events = [
            {"type": "message_start", "message": msg},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "text_delta", "text": _receipt().model_dump_json()}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
             "usage": {"output_tokens": 9}},
            {"type": "message_stop"}]
        return httpx2.Response(200, headers={"content-type": "text/event-stream"},
                              text="".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events))
    fake = anthropic.AsyncAnthropic(api_key="k", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)))
    monkeypatch.setattr(ai, "client", lambda: fake)
    got = asyncio.run(ai.read_receipt("image/jpeg", JPEG, trips.owned_trip(user, make_trip(user))))
    assert got["title"] == "セイコーマート" and got["amount"] == 1234
    assert sent["messages"][0]["content"][0]["type"] == "image" and sent["output_config"]["format"]["type"] == "json_schema"


@pytest.mark.parametrize("env, expected", [
    ({"RENDER_EXTERNAL_URL": "https://x.onrender.com"}, "https://x.onrender.com"),
    ({"RENDER_EXTERNAL_URL": "https://x.onrender.com", "BASE_URL": "https://trips.example/"}, "https://trips.example"),
    ({"BASE_URL": ""}, "http://localhost:8000")])
def test_address_comes_from_the_host(env, expected):
    import os
    import subprocess
    import sys
    clean = {k: v for k, v in os.environ.items() if k not in ("BASE_URL", "RENDER_EXTERNAL_URL")}
    out = subprocess.run([sys.executable, "-c", "from app import config; print(config.BASE_URL)"],
                         env=clean | {"BASE_URL": ""} | env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == expected


# ---------- places ----------

@pytest.mark.parametrize("text, zone", [
    ("Tokyo", "Asia/Tokyo"), ("asia/tokyo", "Asia/Tokyo"), ("Osaka and Kyoto, Japan", "Asia/Tokyo"), ("Japan", "Asia/Tokyo"),
    ("大阪、京都", "Asia/Tokyo"), ("New York", "America/New_York"), ("Tokyo and Seoul", None), ("female", None), ("", None)])
def test_time_zone_from_a_place(text, zone):
    from app import places
    assert places.zone(text) == zone


def test_trip_takes_its_time_zone_from_the_destination(web, user):
    make = lambda **kw: web.post("/api/trips", json={"title": "T"} | kw).json()["id"]
    tz = lambda t: web.get(f"/api/trips/{t}").json()["timezone"]
    t = make(destination="Osaka")
    assert tz(t) == "Asia/Tokyo" and web.get(f"/api/trips/{t}").json()["airports"] == "KIX"
    web.put(f"/api/trips/{t}", json={"title": "T", "destination": "London", "timezone": "Asia/Tokyo"})
    assert tz(t) == "Europe/London"  # it was only ever a guess, so it follows the destination
    web.put(f"/api/trips/{t}", json={"title": "T", "destination": "London", "timezone": "Paris"})
    assert tz(t) == "Europe/Paris"  # chosen by hand, so it stays
    web.put(f"/api/trips/{t}", json={"title": "T", "destination": "Leeds", "timezone": "Europe/Paris"})
    assert tz(t) == "Europe/Paris"
    t = make(destination="Atlantis")
    web.post(f"/api/trips/{t}/items", json={"title": "x", "day": "2026-08-01", "start_time": "09:00"})
    assert any("no time zone" in c["text"] for c in web.get(f"/api/trips/{t}").json()["checks"])
    assert web.post("/api/trips", json={"title": "T", "timezone": "nowhere"}).status_code == 422


def test_fare_watch_accepts_city_names():
    w = lambda d: WatchIn(origin="香港", destination=d, depart_date="2027-01-01")
    assert (w("Osaka").origin, w("Osaka").destination, w("東京、kix").destination) == ("HKG", "KIX", "NRT,HND,KIX")
    with pytest.raises(ValueError):
        w("Atlantis")


# ---------- the spreadsheet and its copy in Drive ----------

def _book(data):
    import io
    from openpyxl import load_workbook
    return load_workbook(io.BytesIO(data))


def test_trip_downloads_as_excel(web):
    t, me, alex, add, now = _group(web, title="日本 / 行")
    web.post(f"/api/trips/{t}/items", json={"title": '=HYPERLINK("http://x","y")', "day": "2026-08-04", "cost": 5, "details": "a\x0bb"})
    add(amount=101, title="Ramen")
    r = web.get(f"/api/trips/{t}/trip.xlsx")
    assert "filename*=UTF-8''%E6%97%A5%E6%9C%AC%20%2F%20" in r.headers["content-disposition"]
    book = _book(r.content)
    assert book.sheetnames == ["Trip", "Plan", "Spending", "Who owes whom", "Checklist"]
    plan = book["Plan"]
    assert plan["F2"].data_type == "s" and plan["F2"].value.startswith("=HYPERLINK")  # words, not a formula
    assert plan["A2"].value.date().isoformat() == "2026-08-04" and plan["L2"].value == "ab"
    row = [c.value for c in book["Spending"][2]]
    assert row[2] == "Ramen" and row[4] == 101 and sum(row[-2:]) == row[7]


class FakeDrive:
    """Google's side of the Drive calls, strict about their format."""

    def __init__(self, monkeypatch):
        import httpx
        self.files, self.calls, self.down = {}, [], None
        real = httpx.AsyncClient
        monkeypatch.setattr(google.httpx, "AsyncClient",
                            lambda **kw: real(transport=httpx.MockTransport(self.answer), **kw))

    def binned(self, f):
        return f["trashed"] or any(self.binned(self.files[p]) for p in f["parents"])

    def answer(self, request):
        import email
        import json
        import httpx
        assert request.headers["authorization"] == "Bearer tok"
        path, up = request.url.path, "/upload" in request.url.path
        self.calls.append((request.method, path))
        if self.down:
            return httpx.Response(self.down, json={"error": {"message": "nope"}})
        fid = path.split("/files/")[1] if "/files/" in path else None
        meta, data = {}, None
        if up:
            assert request.url.params["uploadType"] == "multipart"
            raw = b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n" + request.content
            first, second = email.message_from_bytes(raw).get_payload()
            meta, data = json.loads(first.get_payload(decode=True)), second.get_payload(decode=True)
        elif request.content:
            meta = json.loads(request.content)
        if fid and fid not in self.files:
            return httpx.Response(404, json={"error": {"message": "File not found"}})
        if not fid:
            fid = f"id{len(self.files)}"
            self.files[fid] = {"parents": [], "trashed": False}
        else:
            assert "parents" not in meta  # Drive refuses this on an update
        self.files[fid] |= meta | ({"data": data} if up else {})
        return httpx.Response(200, json={"id": fid, "trashed": self.binned(self.files[fid])})

    def shown(self):
        return {f["name"]: f for f in self.files.values() if not self.binned(f)}


@pytest.fixture
def drive(user, monkeypatch):
    db.update("users", user, refresh_token="x", scopes=google.FEATURES["drive_save"])
    monkeypatch.setitem(google._access, user, ("tok", float("inf")))
    from app import drive_copy
    drive_copy._retry.clear()
    return FakeDrive(monkeypatch)


def test_everything_entered_is_copied_to_drive(web, user, drive):
    from app import drive_copy
    save = lambda: asyncio.run(drive_copy.tick())
    t, me, alex, add, now = _group(web, title="Osaka")
    photo = web.post(f"/api/trips/{t}/receipts", files={"file": ("r.jpg", JPEG, "image/jpeg")}).json()["id"]
    e = add(amount=900, title="Ramen", receipt_id=photo).json()["id"]
    save()
    top, sheet, pic = drive.shown()["Travel agent"], None, drive.shown()["2026-08-04 Ramen.jpg"]
    sheet = next(f for f in drive.files.values() if f.get("mimeType") == drive_copy.SHEET)
    assert _book(sheet["data"])["Spending"]["C2"].value == "Ramen" and pic["data"] == JPEG
    folder = drive.files[sheet["parents"][0]]
    assert folder["name"] == "Osaka" and pic["parents"] == sheet["parents"] and drive.files[folder["parents"][0]] is top
    assert web.get("/api/me").json()["drive"]["saved"] and "docs.google.com" in web.get(f"/api/trips/{t}").json()["drive_url"]

    n = len(drive.calls)
    save()
    assert len(drive.calls) == n  # nothing changed, so Google isn't called
    made = len(drive.files)
    web.put(f"/api/expenses/{e}", json={"title": "Udon", "day": "2026-08-04", "amount": 800, "payer_id": me,
                                        "shares": {me: 1}, "receipt_id": photo})
    save()
    assert len(drive.files) == made and "2026-08-04 Udon.jpg" in drive.shown()  # updated in place
    assert _book(sheet["data"])["Spending"]["C2"].value == "Udon"
    web.delete(f"/api/expenses/{e}")
    save()
    assert pic["trashed"] and not db.rows("SELECT * FROM drive_files WHERE kind='photo'")


def test_drive_copy_survives_deletions_on_either_side(web, user, drive):
    from app import drive_copy
    save = lambda: asyncio.run(drive_copy.tick())
    t = web.post("/api/trips", json={"title": "One"}).json()["id"]
    save()
    next(f for f in drive.files.values() if f["name"] == "Travel agent")["trashed"] = True  # deleted in Drive
    web.post(f"/api/trips/{t}/checklist", json={"text": "Socks"})
    save()
    assert sorted(f["name"] for f in drive.files.values() if not drive.binned(f)) == ["One", "One", "Travel agent"]
    web.delete(f"/api/trips/{t}")  # deleted in the app: the copy stays, and a new trip never overwrites it
    kept = [f for f in drive.files.values() if not drive.binned(f)]
    assert web.post("/api/trips", json={"title": "Two"}).json()["id"] == t
    save()
    assert [f["name"] for f in kept] == ["Travel agent", "One", "One"] and "Two" in drive.shown()


def test_drive_problems_are_shown_and_retried(web, user, drive, monkeypatch):
    from app import drive_copy
    save = lambda: asyncio.run(drive_copy.tick())
    web.post("/api/trips", json={"title": "One"})
    drive.down = 500
    save()
    n = len(drive.calls)
    save()
    assert len(drive.calls) == n and "nope" in web.get("/api/me").json()["drive"]["error"]  # waits before trying again
    drive.down = None
    assert web.post("/api/drive/save").json()["error"] is None and "One" in drive.shown()


def test_losing_the_google_connection_is_said_once_in_the_app(web, user, monkeypatch):
    from app import drive_copy
    import httpx
    db.update("users", user, refresh_token=google._box().encrypt(b"r").decode(),
              scopes=" ".join(google.FEATURES[f] for f in ("email_alerts", "drive_save")))
    google._access.pop(user, None)
    drive_copy._retry.clear()
    real = httpx.AsyncClient
    answer = {"r": httpx.ConnectError("offline")}

    def post(request):
        if isinstance(answer["r"], Exception):
            raise answer["r"]
        return answer["r"]
    monkeypatch.setattr(google.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(post), **kw))
    web.post("/api/trips", json={"title": "One"})
    asyncio.run(monitor.raise_alert(user, "target", "T", "b"))  # a lost network must not lose the reminder
    assert [a["emailed"] for a in web.get("/api/alerts").json()] == [-1]
    answer["r"] = httpx.Response(400, json={"error": "invalid_grant"})
    asyncio.run(drive_copy.tick())
    asyncio.run(drive_copy.tick())
    lost = web.get("/api/alerts").json()[0]
    assert lost["kind"] == "google" and "Gmail reminders, saving to Google Drive." in lost["body"]
    assert len(web.get("/api/alerts").json()) == 2 and web.post("/api/drive/save").status_code == 502


def test_switching_drive_off_on_purpose_raises_no_alert(web, user, drive, monkeypatch):
    from app import drive_copy
    asyncio.run(drive_copy.tick())
    db.update("users", user, refresh_token="unreadable")
    web.delete("/api/google")
    asyncio.run(drive_copy.tick())
    assert web.get("/api/alerts").json() == []


def test_big_agency_pdf_is_read_as_text(monkeypatch):
    from pypdf import PdfWriter
    import io
    monkeypatch.setattr(ai, "DIRECT", 100)
    out = io.BytesIO()
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.write(out)
    with pytest.raises(ai.AIError, match="pictures"):
        ai.document("a.pdf", out.getvalue())
    with pytest.raises(ai.AIError, match="damaged"):
        ai.document("a.pdf", b"%PDF-1.7 junk" * 20)
    with pytest.raises(ai.AIError, match="20 MB"):
        ai.document("a.png", b"\x89PNG" + b"0" * 200)


def test_one_persons_drive_problem_does_not_stop_the_others(web, user, drive, monkeypatch):
    from app import drive_copy
    first = db.insert("users", email="o@example.com", name="O", refresh_token="x", scopes=google.FEATURES["drive_save"])
    seen = []

    async def save_all(uid, **kw):
        seen.append(uid)
        raise RuntimeError("odd")
    monkeypatch.setattr(drive_copy, "save_all", save_all)
    asyncio.run(drive_copy.tick())
    assert sorted(seen) == sorted([user, first])


# ---------- reminders in the app and by Gmail ----------

@pytest.fixture
def gmail(user, monkeypatch):
    """Gmail reminders switched on, with a stand-in for sending. Set box.down to make it fail."""
    class Box(list):
        down = False
    box = Box()

    async def send(uid, subject, body):
        if box.down:
            raise google.GoogleError("busy")
        box.append((subject, body))
    db.update("users", user, refresh_token="x", scopes=google.FEATURES["email_alerts"])
    monkeypatch.setattr(google, "send_to_self", send)
    monitor._mail_wait.clear()
    return box


def test_each_watch_chooses_app_or_gmail(web, user, gmail):
    new = lambda **kw: web.post("/api/watches", json={"origin": "HKG", "destination": "Osaka", "depart_date": day(60),
                                                      "return_date": day(65), "adults": 2, "target_price": 999999} | kw).json()["id"]
    both = new()
    alert = web.get("/api/alerts").json()[0]
    assert alert["watch_id"] == both and alert["emailed"] == 1 and len(gmail) == 1
    subject, body = gmail[0]
    assert "HKG to KIX" in subject and "reached your target" in body and "total for 2 adults" in body
    assert f"back {day(65)}" in body and body.endswith("http://localhost:8000/#/fares")
    app_only = new(by_email=False)
    assert web.get("/api/alerts").json()[0]["emailed"] == 0 and len(gmail) == 1
    assert monitor.reminders(user, app_only) == "in the app only" and "Gmail" in monitor.reminders(user, both)
    web.patch(f"/api/watches/{app_only}", json={"by_email": True, "target_price": 999998})
    web.post(f"/api/watches/{app_only}/check")
    assert len(gmail) == 2
    web.patch(f"/api/watches/{app_only}", json={"by_email": None})
    assert monitor.owned_watch(user, app_only)["by_email"] == 1


def test_failed_reminder_email_is_sent_later_and_only_once(web, user, gmail, monkeypatch):
    gmail.down = True
    asyncio.run(monitor.raise_alert(user, "target", "Cheap", "b"))
    assert web.get("/api/alerts").json()[0]["emailed"] == -1  # already in the app
    gmail.down = False
    asyncio.run(monitor.retry_emails())
    assert not gmail  # waits before trying again
    monitor._mail_wait.clear()
    asyncio.run(monitor.retry_emails())
    asyncio.run(monitor.retry_emails())
    assert [m[0] for m in gmail] == ["Cheap"] and web.get("/api/alerts").json()[0]["emailed"] == 1
    db.insert("alerts", user_id=user, kind="target", title="Old", body="b", emailed=-1, created_at=day(-3))
    asyncio.run(monitor.retry_emails())
    assert len(gmail) == 1  # a fare from days ago isn't worth an email


def test_open_page_hears_about_new_alerts(web, user, gmail):
    assert web.get("/api/alerts/news").json() == {"unread": 0, "newest": None}
    asyncio.run(monitor.raise_alert(user, "target", "Cheap", "b"))
    assert web.get("/api/alerts/news").json()["newest"]["title"] == "Cheap" and web.get("/api/me").json()["unread"] == 1
    assert web.post("/api/alerts/test").status_code == 200 and "Test" in gmail[-1][0]


def test_older_database_gains_the_reminder_choice(user):
    w = make_watch(user)
    db.run("ALTER TABLE watches DROP COLUMN by_email")
    db.init()
    db.init()
    assert monitor.owned_watch(user, w)["by_email"] == 1
