"""HTML-to-Markdown normalization utilities for support articles."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from markdownify import markdownify

from src.models import ProcessedArticle, RawArticle

NOISE_TAGS = ("script", "style", "nav", "aside", "footer", "iframe", "noscript")


def build_slug(title: str, html_url: str = "") -> str:
    """Derive a clean, filesystem-safe slug from the article URL or title."""
    candidate = ""
    if html_url:
        path_segments = [seg for seg in urlparse(html_url).path.split("/") if seg]
        if path_segments:
            candidate = path_segments[-1]

    if not candidate:
        candidate = title

    normalized = candidate.lower().strip()
    normalized = re.sub(r"[^a-z0-9]+", "-", normalized)
    normalized = normalized.strip("-")
    return normalized[:120] or "article"


def clean_html_to_markdown(html_body: str) -> str:
    """Convert raw article HTML into clean Markdown while preserving links, code, and headings."""
    soup = BeautifulSoup(html_body, "html.parser")

    for tag_name in NOISE_TAGS:
        for tag in soup.find_all(tag_name):
            tag.decompose()

    # Remove empty named anchor tags such as <a name="SectionName"></a>
    for anchor in soup.find_all("a"):
        if not anchor.get("href") and not anchor.get_text(strip=True):
            anchor.decompose()

    # Unwrap purely presentational spans to keep Markdown clean
    for span in soup.find_all("span"):
        span.unwrap()

    markdown_text = markdownify(
        str(soup),
        heading_style="ATX",
        bullets="-",
        strip=["div"],
    )

    lines = [line.rstrip() for line in markdown_text.splitlines()]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def format_article_markdown(article: RawArticle) -> str:
    """Build a complete Markdown document with embedded title and canonical Article URL."""
    body_markdown = clean_html_to_markdown(article.body_html)
    header_lines = [
        f"# {article.title}",
        f"Article URL: {article.html_url}",
        f"Updated At: {article.updated_at}",
        "",
        "---",
        "",
    ]
    return "\n".join(header_lines) + body_markdown + "\n"


def enrich_markdown_with_section_context(
    markdown_text: str,
    title: str,
    article_url: str,
) -> str:
    """Inject a compact context reference under each H2 heading outside code blocks."""
    lines: list[str] = []
    in_code_block = False
    for line in markdown_text.splitlines():
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
        lines.append(line)
        if not in_code_block and line.startswith("## "):
            lines.append(f"> Context: {title} | Article URL: {article_url}")
    return "\n".join(lines) + "\n"


def write_article_file(article: ProcessedArticle, output_dir: Path) -> Path:
    """Persist a processed article as `<slug>.md` inside `output_dir`."""
    output_dir.mkdir(parents=True, exist_ok=True)
    file_path = output_dir / f"{article.slug}.md"
    file_path.write_text(article.markdown_content, encoding="utf-8")
    return file_path
