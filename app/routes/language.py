"""Choosing English or Cantonese."""
from typing import Literal

from fastapi import APIRouter

from .. import db
from ..models import Strict
from ..web import User

router = APIRouter()


class Language(Strict):
    lang: Literal["en", "yue"]


@router.put("/api/language")
async def set_language(data: Language, user: User):
    db.update("users", user["id"], lang=data.lang)
    return {}
