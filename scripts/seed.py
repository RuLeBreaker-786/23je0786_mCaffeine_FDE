"""Create (or reset) the four test users.

Passwords are never in the code: they come from the DEMO_PASSWORD env var.

    DEMO_PASSWORD=... python -m scripts.seed            # create missing users
    DEMO_PASSWORD=... python -m scripts.seed --reset    # also reset passwords

The app also calls `seed_users_from_env()` on startup, so on a fresh hosted
database the users appear on first boot (Render's free tier has no shell).
"""
import logging
import os
import sys

from sqlalchemy import select

TEST_USERS = [
    # username,  display name,          creator, approver
    ("creator1", "Creator One (Ops)", True, False),
    ("creator2", "Creator Two (Ops)", True, False),
    ("approver1", "Approver One (Finance)", False, True),
    ("lead1", "Lead One (Ops + Finance)", True, True),
]

log = logging.getLogger("app.seed")


def seed_users(password: str, reset: bool = False) -> int:
    from app.db import SessionLocal
    from app.models import User
    from app.security import hash_password

    created = 0
    with SessionLocal() as db:
        for username, name, is_creator, is_approver in TEST_USERS:
            user = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
            if user is None:
                db.add(User(username=username, display_name=name, password_hash=hash_password(password),
                            is_creator=is_creator, is_approver=is_approver))
                created += 1
            elif reset:
                user.password_hash = hash_password(password)
                user.is_creator, user.is_approver, user.display_name = is_creator, is_approver, name
        db.commit()
    return created


def seed_users_from_env() -> None:
    password = os.getenv("DEMO_PASSWORD")
    if not password:
        log.info("seed: DEMO_PASSWORD not set, skipping test users")
        return
    n = seed_users(password)
    if n:
        log.info("seed: created %d test users", n)


if __name__ == "__main__":
    from app.db import init_db

    pw = os.getenv("DEMO_PASSWORD")
    if not pw:
        sys.exit("Set DEMO_PASSWORD first.")
    init_db()
    print(f"created {seed_users(pw, reset='--reset' in sys.argv)} users")
