"""Unit tests for stateless SHA-256 delta detection."""

from src.delta_sync import (
    build_remote_display_name,
    compute_content_hash,
    compute_delta,
    parse_remote_display_name,
)
from src.models import ProcessedArticle, RemoteDocument


def _make_article(article_id: int, content_hash: str, slug: str = "sample") -> ProcessedArticle:
    return ProcessedArticle(
        article_id=article_id,
        title=f"Article {article_id}",
        slug=slug,
        html_url=f"https://support.optisigns.com/hc/en-us/articles/{article_id}",
        updated_at="2026-12-01T00:00:00Z",
        markdown_content=f"# Article {article_id}\n",
        content_hash=content_hash,
        chunk_count=2,
    )


def test_display_name_round_trip() -> None:
    digest = compute_content_hash("hello world")
    assert len(digest) == 12

    display_name = build_remote_display_name(12345, digest, "my-guide")
    assert display_name == f"12345__{digest}__my-guide.md"
    assert parse_remote_display_name(display_name) == (12345, digest)


def test_parse_remote_display_name_rejects_untracked_names() -> None:
    assert parse_remote_display_name("random-file.md") is None
    assert parse_remote_display_name("abc__1234567890ab__slug.md") is None


def test_compute_delta_classifies_add_update_and_skip() -> None:
    articles = [
        _make_article(1, "aaaaaaaaaaaa", "new-article"),
        _make_article(2, "bbbbbbbbbbbb", "updated-article"),
        _make_article(3, "cccccccccccc", "unchanged-article"),
    ]
    remote_docs = [
        RemoteDocument(
            document_name="stores/s/documents/d2",
            display_name="2__000000000000__updated-article.md",
            article_id=2,
            content_hash="000000000000",
        ),
        RemoteDocument(
            document_name="stores/s/documents/d3",
            display_name="3__cccccccccccc__unchanged-article.md",
            article_id=3,
            content_hash="cccccccccccc",
        ),
    ]

    delta = compute_delta(articles, remote_docs)

    assert [a.article_id for a in delta.to_add] == [1]
    assert [(a.article_id, old.document_name) for a, old in delta.to_update] == [
        (2, "stores/s/documents/d2")
    ]
    assert [a.article_id for a in delta.skipped] == [3]
