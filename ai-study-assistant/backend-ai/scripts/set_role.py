"""Change an account's role (e.g. grant club-committee permissions). No public endpoint does this.

    docker compose exec backend-ai python -m scripts.set_role ban.ky.thuat@example.com Admin
    docker compose exec backend-ai python -m scripts.set_role ban.ky.thuat@example.com Student
"""
import argparse
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.models import User
from app.worker.tasks import _get_sync_engine

ROLES = ("Admin", "Teacher", "Student")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("identifier", help="email or username")
    parser.add_argument("role", choices=ROLES)
    args = parser.parse_args(argv)

    with Session(_get_sync_engine()) as session:
        ident = args.identifier.strip().lower()
        user = session.execute(
            select(User).where((func.lower(User.email) == ident) | (func.lower(User.username) == ident))
        ).scalar_one_or_none()
        if user is None:
            print(f"No user '{args.identifier}'", file=sys.stderr)
            return 1
        user.role = args.role
        session.commit()
        print(f"{user.username} <{user.email}> is now {args.role}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
