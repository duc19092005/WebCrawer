"""Unit tests for HTML-to-Markdown normalization."""

from pathlib import Path

from src.markdown_cleaner import (
    build_slug,
    clean_html_to_markdown,
    enrich_markdown_with_section_context,
    format_article_markdown,
    write_article_file,
)
from src.models import ProcessedArticle, RawArticle


def test_build_slug_prefers_url_segment() -> None:
    slug = build_slug(
        title="How to Add a YouTube Video!",
        html_url="https://support.optisigns.com/hc/en-us/articles/123456-How-to-Add-YouTube",
    )
    assert slug == "123456-how-to-add-youtube"


def test_build_slug_falls_back_to_sanitized_title() -> None:
    slug = build_slug(title="Setup Guide: Screens & Playlists!!")
    assert slug == "setup-guide-screens-playlists"


def test_clean_html_strips_noise_and_preserves_structure() -> None:
    html = """
    <nav><a href="/home">Top Nav</a></nav>
    <script>alert('bad')</script>
    <style>.ad { display: none; }</style>
    <aside>Promo banner</aside>
    <p><a name="TopAnchor"></a></p>
    <h2><span>Steps to Setup</span></h2>
    <p>Visit <a href="/hc/en-us/articles/99">Related Guide</a> for details.</p>
    <pre><code>curl https://api.example.com/status</code></pre>
    <footer>Copyright 2026</footer>
    """
    markdown = clean_html_to_markdown(html)

    assert "Top Nav" not in markdown
    assert "alert('bad')" not in markdown
    assert ".ad" not in markdown
    assert "Promo banner" not in markdown
    assert "Copyright 2026" not in markdown
    assert "## Steps to Setup" in markdown
    assert "[Related Guide](/hc/en-us/articles/99)" in markdown
    assert "curl https://api.example.com/status" in markdown
    assert "```" in markdown


def test_format_article_markdown_embeds_canonical_url() -> None:
    raw = RawArticle(
        article_id=101,
        title="How to Add a YouTube Video",
        html_url="https://support.optisigns.com/hc/en-us/articles/101-youtube",
        updated_at="2026-12-01T00:00:00Z",
        body_html="<h2>Overview</h2><p>Paste your video link and click Save.</p>",
    )
    markdown = format_article_markdown(raw)

    assert markdown.startswith("# How to Add a YouTube Video\n")
    assert "Article URL: https://support.optisigns.com/hc/en-us/articles/101-youtube" in markdown
    assert "Updated At: 2026-12-01T00:00:00Z" in markdown
    assert "## Overview" in markdown


def test_write_article_file_creates_slug_markdown(tmp_path: Path) -> None:
    article = ProcessedArticle(
        article_id=101,
        title="YouTube Setup",
        slug="101-youtube-setup",
        html_url="https://support.optisigns.com/hc/en-us/articles/101",
        updated_at="2026-12-01T00:00:00Z",
        markdown_content="# YouTube Setup\n",
        content_hash="abc123def456",
        chunk_count=1,
    )
    saved_path = write_article_file(article, tmp_path)

    assert saved_path == tmp_path / "101-youtube-setup.md"
    assert saved_path.read_text(encoding="utf-8") == "# YouTube Setup\n"


def test_enrich_markdown_injects_context_only_outside_code_blocks() -> None:
    markdown = (
        "# Title\n\n"
        "## Real Heading\n"
        "Body text.\n\n"
        "```markdown\n"
        "## Heading Inside Code\n"
        "```\n"
    )
    enriched = enrich_markdown_with_section_context(
        markdown, title="YouTube Guide", article_url="https://example.com/yt"
    )

    assert enriched.count("> Context: YouTube Guide | Article URL: https://example.com/yt") == 1
    assert "## Heading Inside Code\n```" in enriched
