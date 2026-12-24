"""Watched fares."""
from fastapi import APIRouter

from .. import ai, db, flights, monitor
from ..i18n import tr
from ..models import WatchChange, WatchIn
from ..web import User

router = APIRouter()


@router.get("/api/watches")
async def list_watches(user: User):
    return monitor.list_watches(user["id"])


@router.post("/api/watches")
async def new_watch(data: WatchIn, user: User):
    watch_id = monitor.create_watch(user["id"], data)
    if flights.source():
        await monitor.check(watch_id)
    return {"id": watch_id}


@router.patch("/api/watches/{watch_id}")
async def edit_watch(watch_id: int, data: WatchChange, user: User):
    monitor.change_watch(user["id"], watch_id, data)
    return {}


@router.delete("/api/watches/{watch_id}")
async def delete_watch(watch_id: int, user: User):
    monitor.owned_watch(user["id"], watch_id)
    db.run("DELETE FROM watches WHERE id=?", watch_id)
    return {}


@router.post("/api/watches/{watch_id}/check")
async def check_watch(watch_id: int, user: User):
    monitor.owned_watch(user["id"], watch_id)
    await monitor.check(watch_id)
    return monitor.view(monitor.owned_watch(user["id"], watch_id), full=True)


@router.post("/api/watches/{watch_id}/scan")
async def scan_watch(watch_id: int, user: User):
    monitor.owned_watch(user["id"], watch_id)
    await monitor.scan(watch_id)
    return monitor.view(monitor.owned_watch(user["id"], watch_id), full=True)


@router.post("/api/watches/{watch_id}/advice")
async def advice(watch_id: int, user: User):
    watch = monitor.owned_watch(user["id"], watch_id)
    if not monitor.price_log(watch_id):
        raise ValueError(tr("Check the fare at least once first."))
    return (await ai.advise(monitor.facts(watch))).model_dump()
