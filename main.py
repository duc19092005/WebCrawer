"""Entrypoint for the daily support-docs scrape and delta vector-store sync job."""

from __future__ import annotations

import logging
import os
import sys
import time
from typing import Any

from src.config import Settings
from src.delta_sync import build_remote_display_name, compute_content_hash, compute_delta
from src.markdown_cleaner import (
    build_slug,
    enrich_markdown_with_section_context,
    format_article_markdown,
    write_article_file,
)
from src.models import ProcessedArticle, RawArticle, SyncStats
from src.scraper import ZendeskScraper
from src.vector_store import GeminiFileSearchClient

logger = logging.getLogger(__name__)


def _estimate_chunks(text: str, max_tokens: int, overlap_tokens: int) -> int:
    # shortcut: word-based estimate for logging only; Gemini File Search chunks server-side
    step_words = max(1, ((max_tokens - overlap_tokens) * 3) // 4)
    return max(1, (len(text.split()) + step_words - 1) // step_words)


def process_articles(raw_articles: list[RawArticle], settings: Settings) -> list[ProcessedArticle]:
    """Convert raw articles into context-enriched Markdown files and compute hashes."""
    processed: list[ProcessedArticle] = []
    total = len(raw_articles)
    total_chunks = 0

    for index, raw in enumerate(raw_articles, start=1):
        slug = build_slug(title=raw.title, html_url=raw.html_url)
        enriched = enrich_markdown_with_section_context(
            format_article_markdown(raw), raw.title, raw.html_url
        )
        chunk_count = _estimate_chunks(
            enriched, settings.max_tokens_per_chunk, settings.overlap_tokens
        )
        content_hash = compute_content_hash(enriched)
        file_path = settings.output_dir / f"{slug}.md"
        article = ProcessedArticle(
            article_id=raw.article_id,
            title=raw.title,
            slug=slug,
            html_url=raw.html_url,
            updated_at=raw.updated_at,
            markdown_content=enriched,
            content_hash=content_hash,
            chunk_count=chunk_count,
            file_path=file_path,
        )
        write_article_file(article, settings.output_dir)
        total_chunks += chunk_count
        logger.info(
            "  [%d/%d] Saved %s (chunks=%d, hash=%s)",
            index,
            total,
            file_path.name,
            chunk_count,
            content_hash,
        )
        processed.append(article)

    logger.info(
        "Prepared %d local Markdown files (%d estimated chunks) in %s.",
        len(processed),
        total_chunks,
        settings.output_dir,
    )
    return processed


def run_sync(
    settings: Settings,
    scraper: Any = None,
    vector_store: Any = None,
) -> SyncStats:
    """Execute one full scrape -> clean -> delta sync pass and return `SyncStats`."""
    started_at = time.perf_counter()
    active_scraper = scraper or ZendeskScraper()
    active_store = vector_store or GeminiFileSearchClient(api_key=settings.gemini_api_key)

    logger.info(
        "[Step 1/4] Fetching articles from Zendesk API (limit=%d)...", settings.article_limit
    )
    raw_articles = active_scraper.fetch_articles(limit=settings.article_limit, ensure_youtube=True)

    logger.info("[Step 2/4] Converting HTML to clean Markdown & computing hashes...")
    processed_articles = process_articles(raw_articles, settings)

    logger.info("[Step 3/4] Loading remote documents & computing delta...")
    store_name = active_store.get_or_create_store(settings.vector_store_name)
    delta = compute_delta(processed_articles, active_store.list_documents(store_name))
    logger.info(
        "Delta plan: added=%d, updated=%d, skipped=%d",
        len(delta.to_add),
        len(delta.to_update),
        len(delta.skipped),
    )

    stats = SyncStats(skipped=len(delta.skipped))
    work_items = [(article, None) for article in delta.to_add] + list(delta.to_update)
    total_uploads = len(work_items)

    logger.info("[Step 4/4] Uploading delta to Gemini File Search Store...")
    if total_uploads == 0:
        logger.info("No changes detected; skipping upload.")

    for idx, (article, old_doc) in enumerate(work_items, start=1):
        if article.file_path is None:
            raise ValueError(f"Processed article {article.article_id} is missing file_path.")
        action = "UPDATE" if old_doc else "ADD"
        display_name = build_remote_display_name(
            article.article_id, article.content_hash, article.slug
        )
        file_started = time.perf_counter()
        logger.info(
            "  [%d/%d] %s %s (chunks=%d)...",
            idx,
            total_uploads,
            action,
            display_name,
            article.chunk_count,
        )
        if old_doc:
            active_store.delete_document(old_doc.document_name)
        active_store.upload_file(
            store_name=store_name,
            file_path=article.file_path,
            display_name=display_name,
            max_tokens_per_chunk=settings.max_tokens_per_chunk,
            overlap_tokens=settings.overlap_tokens,
        )
        logger.info(
            "  [%d/%d] %s done in %.2fs: %s",
            idx,
            total_uploads,
            action,
            time.perf_counter() - file_started,
            display_name,
        )
        if old_doc:
            stats.updated += 1
        else:
            stats.added += 1
        stats.files_embedded += 1
        stats.chunks_embedded += article.chunk_count

    logger.info(
        "Sync complete | added=%d updated=%d skipped=%d | "
        "files_embedded=%d chunks_embedded=%d | elapsed=%.2fs",
        stats.added,
        stats.updated,
        stats.skipped,
        stats.files_embedded,
        stats.chunks_embedded,
        time.perf_counter() - started_at,
    )
    return stats


def configure_logging() -> None:
    """Configure structured stdout logging (supports `LOG_LEVEL` env var)."""
    level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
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
