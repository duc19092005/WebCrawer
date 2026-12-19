"""End-to-end unit tests for the sync pipeline orchestration."""

from __future__ import annotations

from pathlib import Path

from main import run_sync
from src.config import Settings
from src.delta_sync import parse_remote_display_name
from src.models import RawArticle, RemoteDocument


class FakeScraper:
    """In-memory scraper returning configurable articles."""

    def __init__(self, articles: list[RawArticle]) -> None:
        self.articles = articles

    def fetch_articles(self, limit: int = 40, ensure_youtube: bool = True) -> list[RawArticle]:
        return self.articles[:limit]


class FakeVectorStore:
    """In-memory mock mimicking GeminiFileSearchClient behavior."""

    def __init__(self) -> None:
        self.documents: dict[str, RemoteDocument] = {}
        self.deleted_names: list[str] = []
        self.uploaded_names: list[str] = []
        self._counter = 0

    def get_or_create_store(self, display_name: str) -> str:
        return f"fileSearchStores/{display_name}"

    def list_documents(self, store_name: str) -> list[RemoteDocument]:
        return list(self.documents.values())

    def delete_document(self, document_name: str) -> None:
        self.deleted_names.append(document_name)
        self.documents.pop(document_name, None)

    def upload_file(
        self,
        store_name: str,
        file_path: Path,
        display_name: str,
        max_tokens_per_chunk: int = 500,
        overlap_tokens: int = 100,
    ) -> None:
        assert file_path.exists()
        parsed = parse_remote_display_name(display_name)
        assert parsed is not None
        article_id, content_hash = parsed
        self._counter += 1
        doc_name = f"{store_name}/documents/doc-{self._counter}"
        self.documents[doc_name] = RemoteDocument(
            document_name=doc_name,
            display_name=display_name,
            article_id=article_id,
            content_hash=content_hash,
        )
        self.uploaded_names.append(display_name)


def test_run_sync_handles_add_skip_and_update_lifecycle(tmp_path: Path) -> None:
    settings = Settings(gemini_api_key="test-key", output_dir=tmp_path / "articles")
    store = FakeVectorStore()

    initial_articles = [
        RawArticle(
            article_id=1,
            title="YouTube App",
            html_url="https://support.optisigns.com/hc/en-us/articles/1-youtube",
            updated_at="2026-12-01T00:00:00Z",
            body_html="<h2>Setup</h2><p>Step 1: Open Apps.</p>",
        ),
        RawArticle(
            article_id=2,
            title="Playlists",
            html_url="https://support.optisigns.com/hc/en-us/articles/2-playlists",
            updated_at="2026-12-01T00:00:00Z",
            body_html="<h2>Overview</h2><p>Create a playlist.</p>",
        ),
    ]

    # Cold run: both articles should be added.
    stats_first = run_sync(settings, scraper=FakeScraper(initial_articles), vector_store=store)
    assert stats_first.added == 2
    assert stats_first.updated == 0
    assert stats_first.skipped == 0
    assert stats_first.files_embedded == 2
    assert stats_first.chunks_embedded >= 2

    # Second run with identical content: both articles should be skipped.
    stats_second = run_sync(settings, scraper=FakeScraper(initial_articles), vector_store=store)
    assert stats_second.added == 0
    assert stats_second.updated == 0
    assert stats_second.skipped == 2
    assert stats_second.files_embedded == 0
    assert stats_second.chunks_embedded == 0

    # Third run with one modified article: old doc deleted, new version uploaded.
    modified_articles = [
        RawArticle(
            article_id=1,
            title="YouTube App",
            html_url="https://support.optisigns.com/hc/en-us/articles/1-youtube",
            updated_at="2026-12-02T00:00:00Z",
            body_html="<h2>Setup</h2><p>Step 1: Open Apps. Step 2: Paste URL.</p>",
        ),
        initial_articles[1],
    ]
    stats_third = run_sync(settings, scraper=FakeScraper(modified_articles), vector_store=store)
    assert stats_third.added == 0
    assert stats_third.updated == 1
    assert stats_third.skipped == 1
    assert stats_third.files_embedded == 1
    assert len(store.deleted_names) == 1
    assert len(store.documents) == 2
