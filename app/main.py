"""Web server: sign-in, JSON API and the background monitor."""
import asyncio
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.middleware.sessions import SessionMiddleware

from . import (agent, ai, calendar_file, config, db, drive_copy, flights, google, i18n, monitor, spending, trips,
               workbook)
from .i18n import tr
from .models import Draft, ExpenseIn, ItemIn, PersonIn, Strict, TripIn, WatchChange, WatchIn

STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    if config.problems():
        raise SystemExit("The app can't start:\n- " + "\n- ".join(config.problems()))
    db.init()
    tasks = [asyncio.create_task(monitor.run_forever()), asyncio.create_task(drive_copy.run_forever())]
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(title="Travel agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    # A browser won't let another site set this header, which stops forged requests.
    if request.method not in ("GET", "HEAD") and request.headers.get("x-travel-agent") != "1":
        return JSONResponse({"detail": "Reload the page and try again."}, 403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
        "frame-ancestors 'none'; form-action 'self'")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    return response


app.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY or secrets.token_urlsafe(48),
                   session_cookie="travel_agent", same_site="lax", max_age=30 * 86400,
                   https_only=config.BASE_URL.startswith("https://"))


@app.exception_handler(trips.NotFound)
async def _not_found(_, e):
    return JSONResponse({"detail": str(e)}, 404)


@app.exception_handler(ValueError)
async def _bad_value(_, e):
    return JSONResponse({"detail": str(e)}, 400)


@app.exception_handler(ai.AIError)
@app.exception_handler(google.GoogleError)
@app.exception_handler(flights.FareError)
async def _service(_, e):
    return JSONResponse({"detail": str(e)}, 502)


# ---------- sign-in ----------

def account(email: str, name: str | None) -> int:
    db.run("INSERT INTO users(email,name) VALUES(?,?) ON CONFLICT(email) DO UPDATE SET name=excluded.name",
           email, name)
    return db.one("SELECT id FROM users WHERE email=?", email)["id"]


async def signed_in(request: Request) -> dict:
    uid = request.session.get("uid")
    user = db.one("SELECT * FROM users WHERE id=?", uid) if uid else None
    # Checked on every request, so taking an address off the list ends its access.
    if not user or not (config.DEMO_MODE or user["email"] in config.ALLOWED_EMAILS):
        raise HTTPException(401, tr("Sign in first."))
    i18n.use(user["lang"])  # async, so this carries over to the endpoint
    return user


User = Annotated[dict, Depends(signed_in)]


@app.get("/auth/login")
async def login(request: Request):
    if config.DEMO_MODE:
        request.session["uid"] = account("demo@localhost", "Demo traveller")
        return RedirectResponse("/", 303)
    url, pending = google.auth_request(google.LOGIN_SCOPE, offline=False, email=None)
    request.session["oauth"] = pending
    return RedirectResponse(url, 303)


@app.get("/auth/connect/{feature}")
async def connect(feature: str, request: Request, user: User):
    if feature not in google.FEATURES or config.DEMO_MODE:
        raise HTTPException(404, tr("Google features need a real Google sign-in."))
    url, pending = google.auth_request(f"{google.LOGIN_SCOPE} {google.FEATURES[feature]}",
                                       offline=True, email=user["email"])
    request.session["oauth"] = pending | {"uid": user["id"]}
    return RedirectResponse(url, 303)


@app.get("/auth/callback")
async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    pending = request.session.pop("oauth", None)
    if error:
        return RedirectResponse("/?notice=cancelled", 303)
    if not pending or not code or not secrets.compare_digest(pending["state"], state):
        return RedirectResponse("/?notice=expired", 303)
    try:
        tokens, who = await google.exchange(code, pending["verifier"])
    except google.GoogleError:
        return RedirectResponse("/?notice=google", 303)
    email = str(who.get("email", "")).lower()
    if not who.get("email_verified") or email not in config.ALLOWED_EMAILS:
        request.session.clear()
        return RedirectResponse("/?notice=not_allowed", 303)
    uid = account(email, who.get("name"))
    if "uid" in pending:
        if pending["uid"] != uid:
            return RedirectResponse("/?notice=other_account", 303)
        google.store_grant(uid, tokens)
    request.session["uid"] = uid
    return RedirectResponse("/", 303)


@app.post("/auth/logout")
async def logout(request: Request):
    request.session.clear()
    return {}


# ---------- overview ----------

@app.get("/api/me")
async def me(user: User):
    return {
        "name": user["name"], "email": user["email"], "lang": user["lang"], "demo": config.DEMO_MODE, "ai": ai.enabled(),
        "fares": flights.source(), "features": google.features(user),
        "drive": drive_copy.status(user["id"]),
        "home": config.HOME_AIRPORT, "currency": config.CURRENCY, "sites": config.HK_SITES,
        "check_hours": round(monitor.check_interval().total_seconds() / 3600, 1), "scan_hours": config.SCAN_HOURS,
        "lookups": [flights.used_quota("fares"), config.MONTHLY_SEARCH_LIMIT],
        "scans": [flights.used_quota("scans"), config.MONTHLY_SCAN_LIMIT],
    } | news(user["id"])


def news(user_id: int) -> dict:
    return {"unread": db.one("SELECT COUNT(*) AS n FROM alerts WHERE user_id=? AND read=0", user_id)["n"],
            "newest": db.one("SELECT id, title FROM alerts WHERE user_id=? ORDER BY id DESC LIMIT 1", user_id)}


class Language(Strict):
    lang: Literal["en", "yue"]


@app.put("/api/language")
async def set_language(data: Language, user: User):
    db.update("users", user["id"], lang=data.lang)
    return {}


@app.get("/api/alerts")
async def alerts(user: User):
    return db.rows("SELECT * FROM alerts WHERE user_id=? ORDER BY id DESC LIMIT 100", user["id"])


@app.get("/api/alerts/news")
async def alert_news(user: User):
    """Asked every minute by an open page, so it stays small."""
    return news(user["id"])


@app.post("/api/alerts/test")
async def test_email(user: User):
    await google.send_to_self(user["id"], tr("Test from your travel app"), tr(
        "Gmail reminders are working. Did your phone show a notification for this email? If not, open the Gmail app's "
        "notification settings and choose all new mail.") + "\n\n" + tr("Open the app: {url}", url=config.BASE_URL))
    return {}


@app.post("/api/alerts/read")
async def read_alerts(user: User):
    db.run("UPDATE alerts SET read=1 WHERE user_id=?", user["id"])
    return {}


# ---------- trips ----------

@app.get("/api/trips")
async def list_trips(user: User):
    return trips.list_trips(user["id"])


@app.post("/api/trips")
async def new_trip(data: TripIn, user: User):
    return {"id": trips.create_trip(user["id"], data)}


@app.get("/api/trips/{trip_id}")
async def one_trip(trip_id: int, user: User):
    s = spending.summary(user["id"], trip_id)
    return trips.get_trip(user["id"], trip_id) | {
        "spent": s["total"], "my_spent": s["mine"],
        "drive_url": drive_copy.trip_url(user["id"], trip_id) if google.features(user)["drive_save"] else None}


@app.put("/api/trips/{trip_id}")
async def edit_trip(trip_id: int, data: TripIn, user: User):
    trips.update_trip(user["id"], trip_id, data)
    return {}


async def _drop_events(user: dict, items: list[dict]) -> None:
    if google.features(user)["calendar"]:
        for i in items:
            if i["calendar_event_id"]:
                await google.remove_event(user["id"], i["calendar_event_id"])


@app.delete("/api/trips/{trip_id}")
async def delete_trip(trip_id: int, user: User):
    trips.owned_trip(user["id"], trip_id)
    await _drop_events(user, trips.trip_items(trip_id))
    db.run("DELETE FROM trips WHERE id=?", trip_id)
    return {}


@app.post("/api/trips/{trip_id}/items")
async def new_item(trip_id: int, data: ItemIn, user: User):
    return {"id": trips.add_item(user["id"], trip_id, data)}


@app.put("/api/items/{item_id}")
async def edit_item(item_id: int, data: ItemIn, user: User):
    trips.update_item(user["id"], item_id, data)
    return {}


@app.delete("/api/items/{item_id}")
async def delete_item(item_id: int, user: User):
    await _drop_events(user, [trips.owned_item(user["id"], item_id)])
    db.run("DELETE FROM items WHERE id=?", item_id)
    return {}


class Todo(Strict):
    text: str = Field(min_length=1, max_length=300)


class Tick(Strict):
    done: bool


def _own_todo(user_id: int, todo_id: int) -> None:
    if not db.one("SELECT 1 AS x FROM checklist c JOIN trips t ON t.id=c.trip_id WHERE c.id=? AND t.user_id=?",
                  todo_id, user_id):
        raise trips.NotFound(tr("That checklist line doesn't exist."))


@app.post("/api/trips/{trip_id}/checklist")
async def new_todo(trip_id: int, data: Todo, user: User):
    trips.owned_trip(user["id"], trip_id)
    return {"id": db.insert("checklist", trip_id=trip_id, text=data.text)}


@app.put("/api/checklist/{todo_id}")
async def tick_todo(todo_id: int, data: Tick, user: User):
    _own_todo(user["id"], todo_id)
    db.update("checklist", todo_id, done=int(data.done))
    return {}


@app.delete("/api/checklist/{todo_id}")
async def delete_todo(todo_id: int, user: User):
    _own_todo(user["id"], todo_id)
    db.run("DELETE FROM checklist WHERE id=?", todo_id)
    return {}


# ---------- what the trip cost ----------

@app.get("/api/trips/{trip_id}/spending")
async def trip_spending(trip_id: int, user: User):
    return spending.summary(user["id"], trip_id)


@app.post("/api/trips/{trip_id}/people")
async def new_person(trip_id: int, data: PersonIn, user: User):
    return {"id": spending.add_person(user["id"], trip_id, data)}


@app.put("/api/people/{person_id}")
async def rename_person(person_id: int, data: PersonIn, user: User):
    spending.rename_person(user["id"], person_id, data)
    return {}


@app.delete("/api/people/{person_id}")
async def remove_person(person_id: int, user: User):
    spending.remove_person(user["id"], person_id)
    return {}


@app.post("/api/trips/{trip_id}/expenses")
async def new_expense(trip_id: int, data: ExpenseIn, user: User):
    return {"id": spending.add_expense(user["id"], trip_id, data)}


@app.put("/api/expenses/{expense_id}")
async def edit_expense(expense_id: int, data: ExpenseIn, user: User):
    spending.change_expense(user["id"], expense_id, data)
    return {}


@app.delete("/api/expenses/{expense_id}")
async def delete_expense(expense_id: int, user: User):
    spending.remove_expense(user["id"], expense_id)
    return {}


@app.post("/api/trips/{trip_id}/receipts")
async def new_receipt(trip_id: int, user: User, file: UploadFile = File()):
    return {"id": spending.add_receipt(user["id"], trip_id, await file.read(spending.MAX_PHOTO + 1))}


@app.post("/api/receipts/{receipt_id}/read")
async def read_receipt(receipt_id: int, user: User):
    return await spending.read_receipt(user["id"], receipt_id)


@app.get("/api/receipts/{receipt_id}")
async def show_receipt(receipt_id: int, user: User):
    r = spending.owned_receipt(user["id"], receipt_id)
    return Response(r["data"], media_type=r["media"], headers={"Content-Disposition": "inline"})


@app.delete("/api/receipts/{receipt_id}")
async def drop_receipt(receipt_id: int, user: User):
    spending.drop_unsaved_receipt(user["id"], receipt_id)
    return {}


@app.post("/api/trips/{trip_id}/calendar")
async def sync_calendar(trip_id: int, user: User):
    return await google.sync_trip(user["id"], trip_id)


@app.get("/api/trips/{trip_id}/trip.ics")
async def ics(trip_id: int, user: User):
    trip = trips.owned_trip(user["id"], trip_id)
    return Response(calendar_file.build(trip, trips.trip_items(trip_id), db.now()), media_type="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="trip-{trip_id}.ics"'})


@app.get("/api/trips/{trip_id}/trip.xlsx")
async def xlsx(trip_id: int, user: User):
    trip = trips.owned_trip(user["id"], trip_id)
    data = await asyncio.to_thread(workbook.build, workbook.tabs(user["id"], trip_id))
    return Response(data, media_type=drive_copy.XLSX, headers={
        "Content-Disposition": f"attachment; filename=\"trip-{trip_id}.xlsx\"; filename*=UTF-8''{quote(trip['title'], safe='')}.xlsx"})


@app.post("/api/drive/save")
async def save_to_drive(user: User):
    await drive_copy.save_all(user["id"], force=True)
    return drive_copy.status(user["id"])


# ---------- importing a plan: read, show, then save ----------

async def _read(name: str, data: bytes) -> dict:
    if len(data) > google.MAX_FILE:
        raise ValueError(tr("That file is over 80 MB. Compress it, or import only the itinerary pages."))
    draft, questions = await ai.read_plan(name, data)
    return {"draft": draft.model_dump(), "questions": questions}


class Pasted(Strict):
    text: str = Field(min_length=10, max_length=400_000)


class Picked(Strict):
    id: str = Field(max_length=200)


@app.post("/api/import/text")
async def import_text(data: Pasted, user: User):
    return await _read("pasted.txt", data.text.encode())


@app.post("/api/import/file")
async def import_file(user: User, file: UploadFile = File()):
    return await _read(file.filename or "file", await file.read(google.MAX_FILE + 1))


@app.get("/api/import/drive")
async def drive_list(user: User, q: str = ""):
    return await google.drive_files(user["id"], q[:100])


@app.post("/api/import/drive")
async def drive_import(data: Picked, user: User):
    return await _read(*await google.drive_download(user["id"], data.id))


@app.get("/api/import/gmail")
async def gmail_list(user: User):
    return await google.booking_emails(user["id"])


@app.post("/api/import/gmail")
async def gmail_import(data: Picked, user: User):
    return await _read(*await google.email_text(user["id"], data.id))


class SaveDraft(Strict):
    draft: Draft
    trip_id: int | None = None


@app.post("/api/import/save")
async def save_import(data: SaveDraft, user: User):
    trip_id, added, skipped = trips.save_draft(user["id"], data.draft, data.trip_id)
    for w in data.draft.watches:
        monitor.create_watch(user["id"], w.model_copy(update={"trip_id": trip_id}))
    return {"trip_id": trip_id, "added": added, "skipped": skipped, "watches": len(data.draft.watches)}


# ---------- fares ----------

@app.get("/api/watches")
async def list_watches(user: User):
    return monitor.list_watches(user["id"])


@app.post("/api/watches")
async def new_watch(data: WatchIn, user: User):
    watch_id = monitor.create_watch(user["id"], data)
    if flights.source():
        await monitor.check(watch_id)
    return {"id": watch_id}


@app.patch("/api/watches/{watch_id}")
async def edit_watch(watch_id: int, data: WatchChange, user: User):
    monitor.change_watch(user["id"], watch_id, data)
    return {}


@app.delete("/api/watches/{watch_id}")
async def delete_watch(watch_id: int, user: User):
    monitor.owned_watch(user["id"], watch_id)
    db.run("DELETE FROM watches WHERE id=?", watch_id)
    return {}


@app.post("/api/watches/{watch_id}/check")
async def check_watch(watch_id: int, user: User):
    monitor.owned_watch(user["id"], watch_id)
    await monitor.check(watch_id)
    return monitor.view(monitor.owned_watch(user["id"], watch_id), full=True)


@app.post("/api/watches/{watch_id}/scan")
async def scan_watch(watch_id: int, user: User):
    monitor.owned_watch(user["id"], watch_id)
    await monitor.scan(watch_id)
    return monitor.view(monitor.owned_watch(user["id"], watch_id), full=True)


@app.post("/api/watches/{watch_id}/advice")
async def advice(watch_id: int, user: User):
    watch = monitor.owned_watch(user["id"], watch_id)
    if not monitor.price_log(watch_id):
        raise ValueError(tr("Check the fare at least once first."))
    return (await ai.advise(monitor.facts(watch))).model_dump()


# ---------- assistant ----------

class Message(Strict):
    text: str = Field(min_length=1, max_length=8000)


@app.get("/api/chat")
async def chat(user: User):
    return agent.transcript(user["id"])


@app.post("/api/chat")
async def send_chat(data: Message, user: User):
    agent.send(user["id"], data.text)
    return agent.transcript(user["id"])


@app.delete("/api/chat")
async def clear_chat(user: User):
    await agent.forget(user["id"])
    return {}


@app.delete("/api/google")
async def disconnect_google(user: User):
    await google.disconnect(user["id"])
    return {}


# ---------- pages ----------

@app.get("/healthz")
async def healthz():
    return {"ok": True}


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")
