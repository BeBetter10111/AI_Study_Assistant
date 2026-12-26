"""Change an account's role (e.g. grant club-committee permissions). No public endpoint does this.

    docker compose exec identity python -m scripts.set_role ban.ky.thuat@example.com Admin
    docker compose exec identity python -m scripts.set_role ban.ky.thuat@example.com Student
"""
import argparse
import asyncio
import sys

from sqlalchemy import func, select

from app.core import database as coredb
from app.models import User

ROLES = ("Admin", "Teacher", "Student")


async def set_role(identifier: str, role: str) -> int:
    ident = identifier.strip().lower()
    async with coredb.async_session() as session:
        user = (await session.execute(
            select(User).where((func.lower(User.email) == ident) | (func.lower(User.username) == ident))
        )).scalar_one_or_none()
        if user is None:
            print(f"No user '{identifier}'", file=sys.stderr)
            return 1
        user.role = role
        await session.commit()
        print(f"{user.username} <{user.email}> is now {role}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("identifier", help="email or username")
    parser.add_argument("role", choices=ROLES)
    args = parser.parse_args(argv)
    return asyncio.run(set_role(args.identifier, args.role))


if __name__ == "__main__":
    sys.exit(main())
