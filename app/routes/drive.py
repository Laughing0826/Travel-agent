"""The trip as a spreadsheet, for download and in Google Drive."""
import asyncio

from fastapi import APIRouter
from fastapi.responses import Response

from .. import drive_copy, trips, workbook
from ..web import User, download

router = APIRouter()


@router.get("/api/trips/{trip_id}/trip.xlsx")
async def xlsx(trip_id: int, user: User):
    trip = trips.owned_trip(user["id"], trip_id)
    data = await asyncio.to_thread(workbook.build, workbook.tabs(user["id"], trip_id))
    return Response(data, media_type=drive_copy.XLSX, headers=download(trip, "xlsx"))


@router.post("/api/drive/save")
async def save_to_drive(user: User):
    await drive_copy.save_all(user["id"], force=True)
    return drive_copy.status(user["id"])
