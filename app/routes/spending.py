"""What the trip cost: people, expenses and receipt photos."""
from fastapi import APIRouter, File, UploadFile
from fastapi.responses import Response

from .. import spending
from ..models import ExpenseIn, PersonIn
from ..web import User

router = APIRouter()


@router.get("/api/trips/{trip_id}/spending")
async def trip_spending(trip_id: int, user: User):
    return spending.summary(user["id"], trip_id)


@router.post("/api/trips/{trip_id}/people")
async def new_person(trip_id: int, data: PersonIn, user: User):
    return {"id": spending.add_person(user["id"], trip_id, data)}


@router.put("/api/people/{person_id}")
async def rename_person(person_id: int, data: PersonIn, user: User):
    spending.rename_person(user["id"], person_id, data)
    return {}


@router.delete("/api/people/{person_id}")
async def remove_person(person_id: int, user: User):
    spending.remove_person(user["id"], person_id)
    return {}


@router.post("/api/trips/{trip_id}/expenses")
async def new_expense(trip_id: int, data: ExpenseIn, user: User):
    return {"id": spending.add_expense(user["id"], trip_id, data)}


@router.put("/api/expenses/{expense_id}")
async def edit_expense(expense_id: int, data: ExpenseIn, user: User):
    spending.change_expense(user["id"], expense_id, data)
    return {}


@router.delete("/api/expenses/{expense_id}")
async def delete_expense(expense_id: int, user: User):
    spending.remove_expense(user["id"], expense_id)
    return {}


@router.post("/api/trips/{trip_id}/receipts")
async def new_receipt(trip_id: int, user: User, file: UploadFile = File()):
    return {"id": spending.add_receipt(user["id"], trip_id, await file.read(spending.MAX_PHOTO + 1))}


@router.post("/api/receipts/{receipt_id}/read")
async def read_receipt(receipt_id: int, user: User):
    return await spending.read_receipt(user["id"], receipt_id)


@router.get("/api/receipts/{receipt_id}")
async def show_receipt(receipt_id: int, user: User):
    r = spending.owned_receipt(user["id"], receipt_id)
    return Response(r["data"], media_type=r["media"], headers={"Content-Disposition": "inline"})


@router.delete("/api/receipts/{receipt_id}")
async def drop_receipt(receipt_id: int, user: User):
    spending.drop_unsaved_receipt(user["id"], receipt_id)
    return {}
