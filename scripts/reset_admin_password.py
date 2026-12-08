"""Set the admin account's password to ADMIN_PASSWORD from .env and lift any login lockout.

    python scripts/reset_admin_password.py

Why: ADMIN_PASSWORD in .env is only used when the admin account is first created. If the account
already exists, changing .env does nothing and the old password stays. Run from the repository folder.
"""
import asyncio
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.chdir(root)
sys.path.insert(0, str(root / "backend"))

from sqlalchemy import select  # noqa: E402
from config import settings  # noqa: E402
from db.session import AsyncSessionLocal  # noqa: E402
from db.models.user import User  # noqa: E402
from auth.password_handler import hash_password  # noqa: E402


async def main() -> int:
    if len(settings.admin_password) < 12:
        print("ADMIN_PASSWORD in .env is missing or shorter than 12 characters. Set it, then run this again.")
        return 1
    async with AsyncSessionLocal() as db:
        user = await db.scalar(select(User).where(User.email == settings.admin_email))
        if not user:
            print(f"No account with {settings.admin_email}. Start Lectio once (scripts/run_local.py); it creates the admin from .env.")
            return 1
        user.hashed_password = hash_password(settings.admin_password)
        user.failed_login_attempts = 0
        user.locked_until = None
        user.is_active = True
        await db.commit()
    print(f"Done. Log in as {settings.admin_email} with the ADMIN_PASSWORD from .env.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
