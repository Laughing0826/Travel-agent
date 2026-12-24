import asyncio
import json

import pytest

from app import ai, config, db, spending, trips
from app.routes.account import account
from helpers import JPEG, _group, make_trip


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
    other = account("other@example.com", "Other")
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
    for bad in (b"<svg onload=alert(1)>", b"", JPEG + b"0" * spending.MAX_PHOTO):
        assert send(bad).status_code == 400
    r = send(JPEG).json()["id"]
    assert web.post(f"/api/receipts/{r}/read").status_code == 502  # no Claude key: the photo is still kept
    other = account("other@example.com", "Other")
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
