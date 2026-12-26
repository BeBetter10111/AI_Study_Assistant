"""Tables of the document index: jobs, and the knowledge graph built from the documents.

Owners and documents are plain ids: they belong to other services.
"""
import uuid

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Job(Base):
    __tablename__ = "index_jobs"
    __table_args__ = (UniqueConstraint("document_id", "revision", name="uq_index_document_revision"),)

    id = Column(Uuid, primary_key=True)
    document_id = Column(Uuid, nullable=False)
    revision = Column(Integer, nullable=False)
    command = Column(JSON, nullable=False)
    event = Column(JSON, nullable=True)
    status = Column(String(16), nullable=False)
    attempts = Column(Integer, nullable=False)
    retry_at = Column(DateTime(timezone=True))


class KGNode(Base):
    __tablename__ = "kg_nodes"
    __table_args__ = (Index("idx_kg_nodes_document", "document_id", "index_revision"),)

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id = Column(Uuid, nullable=False)
    document_id = Column(Uuid, nullable=False)
    index_revision = Column(Integer, nullable=False, default=0, server_default="0")
    name = Column(String(255), nullable=False)
    norm_name = Column(String(255), nullable=False)
    type = Column(String(64))
    chunk_indices = Column(Text, nullable=False, default="[]")


class KGEdge(Base):
    __tablename__ = "kg_edges"
    __table_args__ = (
        Index("idx_kg_edges_document", "document_id", "index_revision"),
        Index("idx_kg_edges_source", "source_id"),
        Index("idx_kg_edges_target", "target_id"),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id = Column(Uuid, nullable=False)
    document_id = Column(Uuid, nullable=False)
    index_revision = Column(Integer, nullable=False, default=0, server_default="0")
    source_id = Column(Uuid, ForeignKey("kg_nodes.id", ondelete="CASCADE"), nullable=False)
    target_id = Column(Uuid, ForeignKey("kg_nodes.id", ondelete="CASCADE"), nullable=False)
    relation = Column(String(128), nullable=False, default="related_to")
    weight = Column(Float, nullable=False, default=1.0)
    chunk_index = Column(Integer)
