"""Chat with the assistant."""
from fastapi import APIRouter
from pydantic import Field

from .. import agent
from ..models import Strict
from ..web import User

router = APIRouter()


class Message(Strict):
    text: str = Field(min_length=1, max_length=8000)


@router.get("/api/chat")
async def chat(user: User):
    return agent.transcript(user["id"])


@router.post("/api/chat")
async def send_chat(data: Message, user: User):
    agent.send(user["id"], data.text)
    return agent.transcript(user["id"])


@router.delete("/api/chat")
async def clear_chat(user: User):
    await agent.forget(user["id"])
    return {}
