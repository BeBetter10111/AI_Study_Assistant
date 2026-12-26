"""Create (or promote) an administrator account. No public endpoint can do this.

Admins upload the shared textbook library that every learner can search, and can list and delete any user's
personal documents. The password is read from the prompt, or from ADMIN_PASSWORD (never from the command line).

    docker compose exec identity python -m scripts.create_admin admin admin@example.com
    ADMIN_PASSWORD='...' docker compose exec -e ADMIN_PASSWORD identity python -m scripts.create_admin admin admin@example.com

If the username or e-mail already exists, that account is promoted to Admin and its password is left unchanged.
"""
import argparse
import asyncio
import getpass
import os
import sys

from sqlalchemy import func, or_, select

from app.core import database as coredb
from app.core.passwords import MAX_PASSWORD_LENGTH, pwd_context
from app.models import User


async def save(args, username: str, email: str) -> int:
    async with coredb.async_session() as session:
        user = (await session.execute(
            select(User).where(or_(func.lower(User.username) == username.lower(), func.lower(User.email) == email))
        )).scalars().first()
        if user is not None:
            user.role = "Admin"
            await session.commit()
            print(f"{user.username} <{user.email}> already existed and is now Admin (password unchanged).")
            return 0

        password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Admin password: ")
        if not 8 <= len(password) <= MAX_PASSWORD_LENGTH:
            print(f"Password must be 8-{MAX_PASSWORD_LENGTH} characters.", file=sys.stderr)
            return 1
        session.add(User(username=username, full_name=args.full_name, email=email, role="Admin",
                         hashed_password=pwd_context.hash(password)))
        await session.commit()
        print(f"Admin '{username}' <{email}> created.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("username")
    parser.add_argument("email")
    parser.add_argument("--full-name", default="Administrator")
    args = parser.parse_args(argv)
    return asyncio.run(save(args, args.username.strip(), args.email.strip().lower()))


if __name__ == "__main__":
    sys.exit(main())
