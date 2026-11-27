"""Authentication: password hashing and session tokens.

* Passwords are hashed with bcrypt (salted, slow on purpose).
* After login the server issues a signed, time-limited token
  (itsdangerous, HMAC-SHA1 with SECRET_KEY). The browser gets it as an
  HttpOnly cookie; API tools such as curl/Postman may send it as
  `Authorization: Bearer <token>` instead.
* Every protected route depends on `current_user`, which answers 401 when
  the token is missing, forged, expired or belongs to a disabled user.
"""
from typing import Optional

import bcrypt
from fastapi import Depends, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.models import User

COOKIE_NAME = "po_session"
_serializer = URLSafeTimedSerializer(settings.secret_key, salt="po-session-v1")

# A fixed hash used when the username does not exist, so a wrong username and a
# wrong password take the same time (no user enumeration via timing).
_DUMMY_HASH = bcrypt.hashpw(b"not-a-real-password", bcrypt.gensalt(rounds=12))


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, password_hash: Optional[str]) -> bool:
    target = password_hash.encode("ascii") if password_hash else _DUMMY_HASH
    ok = bcrypt.checkpw(password.encode("utf-8"), target)
    return ok and password_hash is not None


def issue_token(user: User) -> str:
    return _serializer.dumps({"uid": user.id})


def _token_from_request(request: Request) -> Optional[str]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(COOKIE_NAME)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = _token_from_request(request)
    if not token:
        raise ApiError(401, "not_authenticated", "Please log in.")
    try:
        data = _serializer.loads(token, max_age=settings.session_hours * 3600)
    except SignatureExpired:
        raise ApiError(401, "session_expired", "Your session has expired. Please log in again.")
    except BadSignature:
        raise ApiError(401, "not_authenticated", "Please log in.")
    user = db.get(User, data.get("uid"))
    if user is None or not user.is_active:
        raise ApiError(401, "not_authenticated", "Please log in.")
    request.state.user = user.username  # for request logs
    return user
