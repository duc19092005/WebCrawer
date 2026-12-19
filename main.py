"""Entrypoint for the daily support-docs scrape and delta vector-store sync job."""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path
from typing import Protocol

from src.chunker import chunk_markdown, enrich_markdown_with_section_context
from src.config import Settings
from src.delta_sync import build_remote_display_name, compute_content_hash, compute_delta
from src.markdown_cleaner import build_slug, format_article_markdown, write_article_file
from src.models import ProcessedArticle, RawArticle, RemoteDocument, SyncStats
from src.scraper import ZendeskScraper
from src.vector_store import GeminiFileSearchClient

logger = logging.getLogger(__name__)


class ScraperProtocol(Protocol):
    """Protocol for article scrapers to enable clean dependency injection in tests."""

    def fetch_articles(self, limit: int = 40, ensure_youtube: bool = True) -> list[RawArticle]:
        ...


class VectorStoreProtocol(Protocol):
    """Protocol for vector-store clients to enable clean dependency injection in tests."""

    def get_or_create_store(self, display_name: str) -> str:
        ...

    def list_documents(self, store_name: str) -> list[RemoteDocument]:
        ...

    def delete_document(self, document_name: str) -> None:
        ...

    def upload_file(
        self,
        store_name: str,
        file_path: Path,
        display_name: str,
        max_tokens_per_chunk: int = 500,
        overlap_tokens: int = 100,
    ) -> None:
        ...


def process_articles(raw_articles: list[RawArticle], settings: Settings) -> list[ProcessedArticle]:
    """Convert raw articles into context-enriched Markdown files and compute hashes/chunks."""
    processed: list[ProcessedArticle] = []
    total = len(raw_articles)
    total_chunks = 0

    for index, raw in enumerate(raw_articles, start=1):
        slug = build_slug(title=raw.title, html_url=raw.html_url)
        base_markdown = format_article_markdown(raw)
        enriched_markdown = enrich_markdown_with_section_context(
            markdown_text=base_markdown,
            title=raw.title,
            article_url=raw.html_url,
        )
        chunks = chunk_markdown(
            markdown_text=base_markdown,
            title=raw.title,
            article_url=raw.html_url,
            max_tokens=settings.max_tokens_per_chunk,
            overlap_tokens=settings.overlap_tokens,
        )
        content_hash = compute_content_hash(enriched_markdown)
        article = ProcessedArticle(
            article_id=raw.article_id,
            title=raw.title,
            slug=slug,
            html_url=raw.html_url,
            updated_at=raw.updated_at,
            markdown_content=enriched_markdown,
            content_hash=content_hash,
            chunk_count=len(chunks),
        )
        saved_path = write_article_file(article, settings.output_dir)
        total_chunks += len(chunks)
        logger.info(
            "  [%d/%d] Saved %s (chunks=%d, hash=%s)",
            index,
            total,
            saved_path.name,
            len(chunks),
            content_hash,
        )
        processed.append(
            ProcessedArticle(
                article_id=article.article_id,
                title=article.title,
                slug=article.slug,
                html_url=article.html_url,
                updated_at=article.updated_at,
                markdown_content=article.markdown_content,
                content_hash=article.content_hash,
                chunk_count=article.chunk_count,
                file_path=saved_path,
            )
        )

    logger.info(
        "Prepared %d local Markdown files (%d estimated chunks) in %s.",
        len(processed),
        total_chunks,
        settings.output_dir,
    )
    return processed


def run_sync(
    settings: Settings,
    scraper: ScraperProtocol | None = None,
    vector_store: VectorStoreProtocol | None = None,
) -> SyncStats:
    """Execute one full scrape -> clean -> delta sync pass and return `SyncStats`."""
    started_at = time.perf_counter()
    active_scraper = scraper or ZendeskScraper()
    active_store = vector_store or GeminiFileSearchClient(api_key=settings.gemini_api_key)

    logger.info(
        "[Step 1/4] Fetching articles from Zendesk API (limit=%d)...",
        settings.article_limit,
    )
    raw_articles = active_scraper.fetch_articles(limit=settings.article_limit, ensure_youtube=True)

    logger.info("[Step 2/4] Converting HTML to clean Markdown & computing chunks/hashes...")
    processed_articles = process_articles(raw_articles, settings)

    logger.info("[Step 3/4] Loading remote documents & computing delta...")
    store_name = active_store.get_or_create_store(settings.vector_store_name)
    remote_docs = active_store.list_documents(store_name)
    delta = compute_delta(processed_articles, remote_docs)
    logger.info(
        "Delta plan: added=%d, updated=%d, skipped=%d",
        len(delta.to_add),
        len(delta.to_update),
        len(delta.skipped),
    )

    stats = SyncStats(skipped=len(delta.skipped))
    total_uploads = len(delta.to_add) + len(delta.to_update)
    upload_index = 0

    logger.info("[Step 4/4] Uploading delta to Gemini File Search Store...")
    if total_uploads == 0:
        logger.info("No changes detected; skipping upload.")

    for article in delta.to_add:
        if article.file_path is None:
            raise ValueError(f"Processed article {article.article_id} is missing file_path.")
        upload_index += 1
        display_name = build_remote_display_name(
            article.article_id, article.content_hash, article.slug
        )
        file_started_at = time.perf_counter()
        logger.info(
            "  [%d/%d] ADD %s (chunks=%d)...",
            upload_index,
            total_uploads,
            display_name,
            article.chunk_count,
        )
        active_store.upload_file(
            store_name=store_name,
            file_path=article.file_path,
            display_name=display_name,
            max_tokens_per_chunk=settings.max_tokens_per_chunk,
            overlap_tokens=settings.overlap_tokens,
        )
        logger.info(
            "  [%d/%d] ADD done in %.2fs: %s",
            upload_index,
            total_uploads,
            time.perf_counter() - file_started_at,
            display_name,
        )
        stats.added += 1
        stats.files_embedded += 1
        stats.chunks_embedded += article.chunk_count

    for article, old_doc in delta.to_update:
        if article.file_path is None:
            raise ValueError(f"Processed article {article.article_id} is missing file_path.")
        upload_index += 1
        display_name = build_remote_display_name(
            article.article_id, article.content_hash, article.slug
        )
        file_started_at = time.perf_counter()
        logger.info(
            "  [%d/%d] UPDATE %s (replacing %s, chunks=%d)...",
            upload_index,
            total_uploads,
            display_name,
            old_doc.display_name,
            article.chunk_count,
        )
        active_store.delete_document(old_doc.document_name)
        active_store.upload_file(
            store_name=store_name,
            file_path=article.file_path,
            display_name=display_name,
            max_tokens_per_chunk=settings.max_tokens_per_chunk,
            overlap_tokens=settings.overlap_tokens,
        )
        logger.info(
            "  [%d/%d] UPDATE done in %.2fs: %s",
            upload_index,
            total_uploads,
            time.perf_counter() - file_started_at,
            display_name,
        )
        stats.updated += 1
        stats.files_embedded += 1
        stats.chunks_embedded += article.chunk_count

    elapsed_seconds = time.perf_counter() - started_at
    logger.info(
        "Sync complete | added=%d updated=%d skipped=%d | "
        "files_embedded=%d chunks_embedded=%d | elapsed=%.2fs",
        stats.added,
        stats.updated,
        stats.skipped,
        stats.files_embedded,
        stats.chunks_embedded,
        elapsed_seconds,
    )
    return stats


def configure_logging() -> None:
    """Configure concise structured stdout logging (supports `LOG_LEVEL` env var)."""
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
        force=True,
    )


def main() -> int:
    """CLI entrypoint that runs once and exits 0 on success."""
    configure_logging()
    try:
        settings = Settings.from_env(require_api_key=True)
        logger.info(
            "Starting sync job | store=%s article_limit=%d chunk_tokens=%d "
            "overlap_tokens=%d output_dir=%s",
            settings.vector_store_name,
            settings.article_limit,
            settings.max_tokens_per_chunk,
            settings.overlap_tokens,
            settings.output_dir,
        )
        run_sync(settings)
        logger.info("Job finished successfully (exit 0).")
        return 0
    except Exception:
        logger.exception("Sync job failed (exit 1).")
        return 1


if __name__ == "__main__":
    sys.exit(main())
