"""Importing a plan: read, show, then save."""
import asyncio

from fastapi import APIRouter, File, UploadFile
from pydantic import Field

from .. import ai, google, maps, monitor, trips
from ..i18n import tr
from ..models import Draft, Strict
from ..web import User

router = APIRouter()


async def _read(name: str, data: bytes) -> dict:
    if len(data) > google.MAX_FILE:
        raise ValueError(tr("That file is over 80 MB. Compress it, or import only the itinerary pages."))
    draft, questions = await asyncio.to_thread(maps.read_kml, name, data) or await ai.read_plan(name, data)
    return {"draft": draft.model_dump(), "questions": questions}


class Pasted(Strict):
    text: str = Field(min_length=10, max_length=400_000)


class Picked(Strict):
    id: str = Field(max_length=200)


@router.post("/api/import/text")
async def import_text(data: Pasted, user: User):
    return await _read("pasted.txt", data.text.encode())


@router.post("/api/import/file")
async def import_file(user: User, file: UploadFile = File()):
    return await _read(file.filename or "file", await file.read(google.MAX_FILE + 1))


@router.get("/api/import/drive")
async def drive_list(user: User, q: str = ""):
    return await google.drive_files(user["id"], q[:100])


@router.post("/api/import/drive")
async def drive_import(data: Picked, user: User):
    return await _read(*await google.drive_download(user["id"], data.id))


@router.get("/api/import/gmail")
async def gmail_list(user: User):
    return await google.booking_emails(user["id"])


@router.post("/api/import/gmail")
async def gmail_import(data: Picked, user: User):
    return await _read(*await google.email_text(user["id"], data.id))


class SaveDraft(Strict):
    draft: Draft
    trip_id: int | None = None


@router.post("/api/import/save")
async def save_import(data: SaveDraft, user: User):
    trip_id, added, skipped = trips.save_draft(user["id"], data.draft, data.trip_id)
    for w in data.draft.watches:
        monitor.create_watch(user["id"], w.model_copy(update={"trip_id": trip_id}))
    return {"trip_id": trip_id, "added": added, "skipped": skipped, "watches": len(data.draft.watches)}
