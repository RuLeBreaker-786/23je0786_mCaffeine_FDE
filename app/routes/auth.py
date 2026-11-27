import logging

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.models import User
from app.schemas import LoginIn, user_out
from app.security import COOKIE_NAME, current_user, issue_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])
log = logging.getLogger("app.auth")


@router.post("/login")
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.execute(select(User).where(User.username == body.username.strip().lower())).scalar_one_or_none()
    if not verify_password(body.password, user.password_hash if user else None) or not user.is_active:
        log.info("login failed username=%s", body.username[:64])
        # Same message for unknown user and wrong password.
        raise ApiError(401, "bad_credentials", "Username or password is incorrect.")
    token = issue_token(user)
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,  # JavaScript cannot read it (limits XSS damage)
        secure=settings.cookie_secure,
        samesite="lax",  # not sent on cross-site POSTs (CSRF protection)
        max_age=settings.session_hours * 3600,
        path="/",
    )
    log.info("login ok username=%s", user.username)
    return {"user": user_out(user), "token": token}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"user": user_out(user)}
