import asyncio
import re
from pathlib import Path

from app import agent, db, i18n, monitor, trips
from helpers import day


def _keys_in(path, call):
    import ast
    return {n.args[0].value for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.Call)
            and getattr(n.func, "id", "") == call and n.args and isinstance(n.args[0], ast.Constant)}


def test_every_server_sentence_has_cantonese():
    from app.i18n import YUE
    used = set().union(*(_keys_in(p, "tr") for p in Path("app").rglob("*.py")))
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
        i18n.use("en")  # the monitor loop starts with no user
        await monitor.remind()
    asyncio.run(from_the_background())
    alert = db.one("SELECT * FROM alerts")
    assert alert["title"] == "東京 仲有 2 日出發" and "要處理" in alert["body"]
    web.put("/api/language", json={"lang": "en"})
    assert web.get("/api/trips/999").json()["detail"] == "That trip doesn't exist."
    assert web.put("/api/language", json={"lang": "xx"}).status_code == 422


def test_every_screen_text_has_cantonese():
    yue = dict(re.findall(r'"((?:[^"\\]|\\.)*)":\s*"((?:[^"\\]|\\.)*)"', Path("app/static/yue.js").read_text()))
    screens = [p for p in sorted(Path("app/static").glob("*.js")) if p.name != "yue.js"]
    code, page = "\n".join(p.read_text() for p in screens), Path("app/static/index.html").read_text()
    used = set(re.findall(r'\bT\((?:[^"()]*\? )?"((?:[^"\\]|\\.)*)"', code)) | set(re.findall(r'data-t="([^"]*)"', page))
    used |= set(re.findall(r'\["\w+", "([A-Z][^"]+)"', code[code.index("const F = {"):code.index("function form(")]))
    missing = used - yue.keys()
    assert len(used) > 150 and not missing, missing
    holes = lambda s: set(re.findall(r"{(\w+)}", s))
    assert not [k for k, v in yue.items() if holes(k) != holes(v)]
