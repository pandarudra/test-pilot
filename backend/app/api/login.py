"""Sign in to the site under test through a TestPilot browser, and keep that login for exploration and runs."""

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app import login_session
from app.api.deps import DB, User, owned_project
from app.auth import current_user
from app.browser.base import BrowserError
from app.schemas import LoginInput, LoginStart, LoginStatus
from app.security.url_guard import UnsafeURLError

router = APIRouter(prefix="/api/projects/{project_id}/login", tags=["Login"], dependencies=[Depends(current_user)])


def _status(uid: str) -> LoginStatus:
    try:
        saved, problem = login_session.load(uid), None
    except login_session.LoginError as exc:
        saved, problem = None, str(exc)
    return LoginStatus(
        saved=saved is not None, saved_at=saved and saved.saved_at, saved_url=saved and saved.url,
        open=login_session.is_open(uid), problem=problem,
    )


async def _try(work):
    """Browser and login problems are the user's to read, not a 500."""
    try:
        return await work
    except login_session.LoginError as exc:
        raise HTTPException(409, str(exc)) from exc
    except UnsafeURLError as exc:
        raise HTTPException(422, str(exc)) from exc
    except BrowserError as exc:
        raise HTTPException(502, f"The login browser failed: {exc}") from exc


@router.get("", response_model=LoginStatus)
async def login_status(project_id: str, db: DB, user: User):
    return _status((await owned_project(db, project_id, user)).public_id)


@router.post("/browser", response_model=LoginStatus, status_code=201)
async def open_login_browser(project_id: str, body: LoginStart, db: DB, user: User):
    project = await owned_project(db, project_id, user)
    uid, base_url = project.public_id, project.base_url
    await _try(login_session.start(uid, base_url, body.url or None))
    return _status(uid)


@router.get("/browser/screen")
async def login_screen(project_id: str, db: DB, user: User):
    uid = (await owned_project(db, project_id, user)).public_id
    png, url = await _try(login_session.screen(uid))
    # The address travels in a header, which must be ASCII.
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store", "X-Page-Url": quote(url, safe=":/?=&#%")[:2000]})


@router.post("/browser/input", status_code=204)
async def login_input(project_id: str, body: LoginInput, db: DB, user: User):
    uid = (await owned_project(db, project_id, user)).public_id
    await _try(login_session.act(uid, body.type, x=body.x, y=body.y, text=body.text, key=body.key, dy=body.dy))


@router.delete("/browser", response_model=LoginStatus)
async def cancel_login(project_id: str, db: DB, user: User):
    uid = (await owned_project(db, project_id, user)).public_id
    await login_session.close(uid)
    return _status(uid)


@router.post("/save", response_model=LoginStatus)
async def save_login(project_id: str, db: DB, user: User):
    uid = (await owned_project(db, project_id, user)).public_id
    await _try(login_session.finish(uid))
    return _status(uid)


@router.delete("", response_model=LoginStatus)
async def forget_login(project_id: str, db: DB, user: User):
    uid = (await owned_project(db, project_id, user)).public_id
    await login_session.close(uid)
    login_session.forget(uid)
    return _status(uid)
