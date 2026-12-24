"""What every group of routes uses: who is signed in, and how files are sent."""
from typing import Annotated
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request

from . import config, db, i18n
from .i18n import tr


async def signed_in(request: Request) -> dict:
    uid = request.session.get("uid")
    user = db.one("SELECT * FROM users WHERE id=?", uid) if uid else None
    # Checked on every request, so taking an address off the list ends its access.
    if not user or not (config.DEMO_MODE or user["email"] in config.ALLOWED_EMAILS):
        raise HTTPException(401, tr("Sign in first."))
    i18n.use(user["lang"])  # async, so this carries over to the endpoint
    return user


User = Annotated[dict, Depends(signed_in)]


def download(trip: dict, kind: str) -> dict:
    """Headers that save a file under the trip's own name."""
    return {"Content-Disposition": f"attachment; filename=\"trip-{trip['id']}.{kind}\"; "
                                   f"filename*=UTF-8''{quote(trip['title'], safe='')}.{kind}"}
