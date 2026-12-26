"""Messages between the study service and the document index: queue commands, status events and the read API."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

COMMAND_QUEUE = "document-index-v1"
STATUS_QUEUE = "document-status-v1"
COMMAND_TASK = "document_index.v1.command"
STATUS_TASK = "document_index.v1.status"
PROBE_TASK = "document_index.v1.probe"
RECONCILE_TASK = "document_index.v1.reconcile"

Status = Literal["chunking", "embedded", "failed", "deleted", "superseded"]
POSITION = {"chunking": 1, "embedded": 2, "failed": 2, "deleted": 2, "superseded": 2}


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal[1] = 1


class LibraryMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    grade: int = Field(ge=1, le=12)
    subject: str = Field(max_length=32)
    series: str | None = Field(default=None, max_length=32)


class Command(Contract):
    job_id: UUID
    document_id: UUID
    revision: int = Field(ge=1)
    kind: Literal["index", "delete"]
    owner_id: UUID | None = None
    object_key: str | None = Field(default=None, max_length=512)
    media_type: str | None = Field(default=None, max_length=128)
    library: LibraryMetadata | None = None

    @model_validator(mode="after")
    def check_original(self):
        if self.kind == "index" and not (self.object_key and self.media_type and self.owner_id):
            raise ValueError("Index commands require an owner, object key, and media type")
        return self


class Event(Contract):
    job_id: UUID
    document_id: UUID
    revision: int = Field(ge=1)
    status: Status
    position: Literal[1, 2]
    error: str | None = Field(default=None, max_length=500)
    reconciled: bool = False

    @model_validator(mode="after")
    def check_position(self):
        if self.position != POSITION[self.status] or (self.error and self.status != "failed"):
            raise ValueError("Invalid lifecycle event")
        if self.reconciled and self.status not in ("deleted", "failed", "superseded"):
            raise ValueError("Invalid reconciliation event")
        return self


class DocumentRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    document_id: UUID
    revision: int = Field(ge=0)


class Search(Contract):
    query: str = Field(min_length=1, max_length=32768)
    documents: list[DocumentRef] = Field(max_length=5000)
    limit: int = Field(ge=1, le=100)
    expansion_terms: list[Annotated[str, Field(max_length=256)]] = Field(default_factory=list, max_length=32)
    expand_articles: bool = False
    alpha: float | None = Field(default=None, ge=0, le=1)     # dense weight; None = the index's own setting


class GraphRead(Contract):
    document: DocumentRef
    owner_id: UUID


class FactsRead(Contract):
    query: str = Field(min_length=1, max_length=32768)
    documents: list[DocumentRef] = Field(max_length=5000)


class EmbeddingRead(Contract):
    query: str = Field(min_length=1, max_length=32768)


class Embedding(Contract):
    vector: list[float]
    fingerprint: str


class EmbeddingsRead(Contract):
    texts: list[Annotated[str, Field(max_length=8192)]] = Field(min_length=1, max_length=600)


class Embeddings(Contract):
    vectors: list[list[float]]
