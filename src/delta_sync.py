"""Stateless delta detection using SHA-256 content hashes."""

from __future__ import annotations

import hashlib
import re

from src.models import DeltaPlan, ProcessedArticle, RemoteDocument

DISPLAY_NAME_PATTERN = re.compile(r"^(?P<article_id>\d+)__(?P<content_hash>[a-f0-9]{12})__.+\.md$")


def compute_content_hash(content: str) -> str:
    """Compute a deterministic 12-char SHA-256 hex digest for article content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]


def build_remote_display_name(article_id: int, content_hash: str, slug: str) -> str:
    """Encode article ID and content hash into the remote vector-store display name."""
    safe_slug = slug[:80]
    return f"{article_id}__{content_hash}__{safe_slug}.md"


def parse_remote_display_name(display_name: str) -> tuple[int, str] | None:
    """Extract `(article_id, content_hash)` from a remote display name, or None if unmatched."""
    match = DISPLAY_NAME_PATTERN.match(display_name.strip())
    if not match:
        return None
    return int(match.group("article_id")), match.group("content_hash")


def compute_delta(
    articles: list[ProcessedArticle],
    remote_documents: list[RemoteDocument],
) -> DeltaPlan:
    """Compare freshly scraped articles against remote documents to classify add/update/skip."""
    remote_by_id: dict[int, RemoteDocument] = {
        doc.article_id: doc for doc in remote_documents
    }

    to_add: list[ProcessedArticle] = []
    to_update: list[tuple[ProcessedArticle, RemoteDocument]] = []
    skipped: list[ProcessedArticle] = []

    for article in articles:
        existing = remote_by_id.get(article.article_id)
        if existing is None:
            to_add.append(article)
        elif existing.content_hash != article.content_hash:
            to_update.append((article, existing))
        else:
            skipped.append(article)

    return DeltaPlan(to_add=to_add, to_update=to_update, skipped=skipped)
