"""Domain models for articles, chunks, remote documents, and sync statistics."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class RawArticle:
    """Raw article record fetched from the Zendesk Help Center API."""

    article_id: int
    title: str
    html_url: str
    updated_at: str
    body_html: str


@dataclass(frozen=True)
class DocumentChunk:
    """A single context-enriched Markdown chunk ready for embedding."""

    index: int
    section: str
    content: str
    token_count: int


@dataclass(frozen=True)
class ProcessedArticle:
    """Cleaned Markdown article with deterministic hash and chunk metadata."""

    article_id: int
    title: str
    slug: str
    html_url: str
    updated_at: str
    markdown_content: str
    content_hash: str
    chunk_count: int
    file_path: Path | None = None


@dataclass(frozen=True)
class RemoteDocument:
    """Existing document record stored in the remote vector store."""

    document_name: str
    display_name: str
    article_id: int
    content_hash: str


@dataclass(frozen=True)
class DeltaPlan:
    """Classified delta between freshly scraped articles and remote documents."""

    to_add: list[ProcessedArticle] = field(default_factory=list)
    to_update: list[tuple[ProcessedArticle, RemoteDocument]] = field(default_factory=list)
    skipped: list[ProcessedArticle] = field(default_factory=list)


@dataclass
class SyncStats:
    """Execution summary metrics logged at the end of each sync run."""

    added: int = 0
    updated: int = 0
    skipped: int = 0
    files_embedded: int = 0
    chunks_embedded: int = 0
