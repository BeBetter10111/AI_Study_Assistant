"""Operator commands for the Study-owned document index outbox."""

import argparse
import asyncio
import uuid

from asa_common.index_contracts import Command, LibraryMetadata
from sqlalchemy import func, select

from app.core.database import async_session
from app.document_index.catalog import outbox_row, utcnow
from app.models import Document, DocumentIndexOutbox


async def execute(action: str, identity: uuid.UUID | None) -> None:
    async with async_session() as db:
        if action == "report":
            counts = (await db.execute(
                select(DocumentIndexOutbox.state, func.count()).group_by(DocumentIndexOutbox.state)
            )).all()
            legacy = (await db.execute(
                select(Document.status, func.count()).where(Document.index_revision == 0).group_by(Document.status)
            )).all()
            print("Outbox by state:", dict(counts))
            print("Legacy documents by status:", dict(legacy))
            return

        if action == "ids":      # for scripts/prune_orphan_vectors.py of the document index
            for document_id in await db.scalars(select(Document.id)):
                print(document_id)
            return

        if action == "replay":
            row = await db.get(DocumentIndexOutbox, identity, with_for_update=True)
            if row is None or (row.state not in ("ready", "reconcile") and not row.remove_original):
                raise SystemExit("No pending dispatch or cleanup for this job. Rebuild a failed index revision.")
            row.due_at = utcnow()
            await db.commit()
            print(row.job_id)
            return

        document = await db.get(Document, identity, with_for_update=True)
        if document is None or not (document.owner_id and document.storage_path and document.mime_type):
            raise SystemExit("The document has no indexable original in the catalog.")
        if document.status in ("pending", "chunking"):
            raise SystemExit("Wait for the active revision to finish before rebuilding.")
        metadata = None
        if document.is_library:
            if not document.grade_level:
                raise SystemExit("The textbook has no grade in the catalog.")
            metadata = LibraryMetadata(
                grade=document.grade_level, subject=document.subject or "khac", series=document.textbook_series,
            )
        document.index_revision += 1
        document.status = "pending"
        document.error_message = None
        command = Command(
            job_id=uuid.uuid4(), document_id=document.id, revision=document.index_revision, kind="index",
            object_key=document.storage_path, media_type=document.mime_type, owner_id=document.owner_id, library=metadata,
        )
        db.add(outbox_row(command, "ready"))
        await db.commit()
        print(command.job_id)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("report")
    sub.add_parser("ids")
    for action in ("replay", "rebuild"):
        sub.add_parser(action).add_argument("identity", type=uuid.UUID)
    args = cli.parse_args()
    asyncio.run(execute(args.action, getattr(args, "identity", None)))


if __name__ == "__main__":
    main()
