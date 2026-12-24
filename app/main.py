"""Web server: security headers, errors, the pages and the background monitor."""
import asyncio
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import ai, config, db, drive_copy, flights, google, maps, monitor, trips
from .routes import ROUTERS

STATIC = Path(__file__).parent / "static"
TILE_HOST = "/".join(config.TILE_URL.split("/")[:3]).replace("{s}", "*")  # map pictures
MY_MAPS = "https://www.google.com/maps/d/"  # a My Maps map someone chose to show; nothing else comes from elsewhere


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
        f"default-src 'self'; img-src 'self' data: {TILE_HOST}; frame-src {MY_MAPS}; object-src 'none'; base-uri 'none'; "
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
@app.exception_handler(maps.MapError)
async def _service(_, e):
    return JSONResponse({"detail": str(e)}, 502)


@app.get("/healthz")
async def healthz():
    return {"ok": bool(db.one("SELECT 1 AS up"))}  # fails, and so restarts the app, if the storage is gone


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


for router in ROUTERS:
    app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
