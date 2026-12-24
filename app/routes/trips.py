"""Trips, their plans and checklists, and the calendar."""
from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import Field

from .. import calendar_file, db, drive_copy, google, spending, trips
from ..i18n import tr
from ..models import ItemIn, PlacedItem, Strict, TripIn
from ..web import User

router = APIRouter()


@router.get("/api/trips")
async def list_trips(user: User):
    return trips.list_trips(user["id"])


@router.post("/api/trips")
async def new_trip(data: TripIn, user: User):
    return {"id": trips.create_trip(user["id"], data)}


@router.get("/api/trips/{trip_id}")
async def one_trip(trip_id: int, user: User):
    s = spending.summary(user["id"], trip_id)
    return trips.get_trip(user["id"], trip_id) | {
        "spent": s["total"], "my_spent": s["mine"],
        "drive_url": drive_copy.trip_url(user["id"], trip_id) if google.features(user)["drive_save"] else None}


@router.put("/api/trips/{trip_id}")
async def edit_trip(trip_id: int, data: TripIn, user: User):
    trips.update_trip(user["id"], trip_id, data)
    return {}


async def _drop_events(user: dict, items: list[dict]) -> None:
    if google.features(user)["calendar"]:
        for i in items:
            if i["calendar_event_id"]:
                await google.remove_event(user["id"], i["calendar_event_id"])


@router.delete("/api/trips/{trip_id}")
async def delete_trip(trip_id: int, user: User):
    trips.owned_trip(user["id"], trip_id)
    await _drop_events(user, trips.trip_items(trip_id))
    db.run("DELETE FROM trips WHERE id=?", trip_id)
    return {}


@router.post("/api/trips/{trip_id}/items")
async def new_item(trip_id: int, data: PlacedItem, user: User):
    return {"id": trips.add_item(user["id"], trip_id, data)}


@router.put("/api/items/{item_id}")
async def edit_item(item_id: int, data: ItemIn, user: User):
    trips.update_item(user["id"], item_id, data)
    return {}


@router.delete("/api/items/{item_id}")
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


@router.post("/api/trips/{trip_id}/checklist")
async def new_todo(trip_id: int, data: Todo, user: User):
    trips.owned_trip(user["id"], trip_id)
    return {"id": db.insert("checklist", trip_id=trip_id, text=data.text)}


@router.put("/api/checklist/{todo_id}")
async def tick_todo(todo_id: int, data: Tick, user: User):
    _own_todo(user["id"], todo_id)
    db.update("checklist", todo_id, done=int(data.done))
    return {}


@router.delete("/api/checklist/{todo_id}")
async def delete_todo(todo_id: int, user: User):
    _own_todo(user["id"], todo_id)
    db.run("DELETE FROM checklist WHERE id=?", todo_id)
    return {}


@router.post("/api/trips/{trip_id}/calendar")
async def sync_calendar(trip_id: int, user: User):
    return await google.sync_trip(user["id"], trip_id)


@router.get("/api/trips/{trip_id}/trip.ics")
async def ics(trip_id: int, user: User):
    trip = trips.owned_trip(user["id"], trip_id)
    return Response(calendar_file.build(trip, trips.trip_items(trip_id), db.now()), media_type="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="trip-{trip_id}.ics"'})
