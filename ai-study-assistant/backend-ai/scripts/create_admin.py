"""Create (or promote) an administrator account. No public endpoint can do this.

Admins upload the shared textbook library that every learner can search, and can list and delete any user's
personal documents. The password is read from the prompt, or from ADMIN_PASSWORD (never from the command line).

    docker compose exec backend-ai python -m scripts.create_admin admin admin@example.com
    ADMIN_PASSWORD='...' docker compose exec -e ADMIN_PASSWORD backend-ai python -m scripts.create_admin admin admin@example.com

If the username or e-mail already exists, that account is promoted to Admin and its password is left unchanged.
"""
import argparse
import getpass
import os
import sys

from passlib.context import CryptContext
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.models import User
from app.worker.tasks import _get_sync_engine

MAX_PASSWORD_LENGTH = 72  # bcrypt limit, same as the login form


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("username")
    parser.add_argument("email")
    parser.add_argument("--full-name", default="Administrator")
    args = parser.parse_args(argv)

    username, email = args.username.strip(), args.email.strip().lower()
    with Session(_get_sync_engine()) as session:
        user = session.execute(
            select(User).where(or_(func.lower(User.username) == username.lower(), func.lower(User.email) == email))
        ).scalars().first()
        if user is not None:
            user.role = "Admin"
            session.commit()
            print(f"{user.username} <{user.email}> already existed and is now Admin (password unchanged).")
            return 0

        password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Admin password: ")
        if not 8 <= len(password) <= MAX_PASSWORD_LENGTH:
            print(f"Password must be 8-{MAX_PASSWORD_LENGTH} characters.", file=sys.stderr)
            return 1
        session.add(User(
            username=username, full_name=args.full_name, email=email, role="Admin",
            hashed_password=CryptContext(schemes=["bcrypt"], deprecated="auto").hash(password),
        ))
        session.commit()
        print(f"Admin '{username}' <{email}> created.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
