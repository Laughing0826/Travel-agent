"""The trip map: pins, finding places and the file for Google My Maps."""
from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import Field

from .. import db, maps, trips
from ..models import Strict
from ..web import User, download

router = APIRouter()


@router.get("/api/trips/{trip_id}/map")
async def trip_map(trip_id: int, user: User):
    return maps.of_trip(user["id"], trip_id)


@router.post("/api/trips/{trip_id}/map/find")
async def find_place(trip_id: int, user: User):
    return await maps.find_next(user["id"], trip_id)


@router.get("/api/trips/{trip_id}/trip.kml")
async def kml(trip_id: int, user: User):
    return Response(maps.build_kml(user["id"], trip_id), media_type="application/vnd.google-earth.kml+xml",
                    headers=download(trips.owned_trip(user["id"], trip_id), "kml"))


class Spot(Strict):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


@router.put("/api/items/{item_id}/pin")
async def move_pin(item_id: int, data: Spot, user: User):
    maps.set_pin(user["id"], item_id, data.lat, data.lon)
    return {}


class MyMap(Strict):
    link: str = Field(max_length=2000)


@router.put("/api/trips/{trip_id}/my-map")
async def show_my_map(trip_id: int, data: MyMap, user: User):
    return {"my_map": maps.set_my_map(user["id"], trip_id, data.link)}


class FindPlaces(Strict):
    on: bool


@router.put("/api/places/search")
async def allow_search(data: FindPlaces, user: User):
    db.update("users", user["id"], find_places=int(data.on))
    return {}


class PlaceSearch(Strict):
    trip_id: int
    text: str = Field(min_length=2, max_length=200)


@router.post("/api/places/search")
async def search_places(data: PlaceSearch, user: User):
    return await maps.search(user["id"], data.trip_id, data.text)
