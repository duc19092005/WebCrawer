"""Unit tests for the 3-layer structure-aware Markdown chunker."""

from src.chunker import (
    chunk_markdown,
    enrich_markdown_with_section_context,
    estimate_token_count,
)


def test_estimate_token_count_handles_empty_and_normal_text() -> None:
    assert estimate_token_count("") == 0
    assert estimate_token_count("   ") == 0
    assert estimate_token_count("one two three") == 4


def test_enrich_markdown_injects_context_only_outside_code_blocks() -> None:
    sample = (
        "# Title\n\n"
        "## Step 1\n"
        "Do something.\n\n"
        "```markdown\n"
        "## Not A Heading\n"
        "```\n"
    )
    enriched = enrich_markdown_with_section_context(
        markdown_text=sample,
        title="YouTube Guide",
        article_url="https://support.optisigns.com/hc/en-us/articles/42",
    )
    expected_context = (
        "> Context: YouTube Guide | "
        "Article URL: https://support.optisigns.com/hc/en-us/articles/42"
    )
    assert expected_context in enriched
    assert "## Not A Heading\n> Context:" not in enriched


def test_chunk_markdown_keeps_code_blocks_intact_and_adds_headers() -> None:
    code_lines = "\n".join(f"print('line {idx}')" for idx in range(60))
    markdown = (
        "## API Example\n"
        "Intro sentence before code.\n\n"
        f"```python\n{code_lines}\n```\n\n"
        "Closing note after code.\n"
    )
    chunks = chunk_markdown(
        markdown_text=markdown,
        title="API Setup",
        article_url="https://support.optisigns.com/hc/en-us/articles/77",
        max_tokens=120,
        overlap_tokens=20,
    )

    assert len(chunks) >= 2
    code_chunks = [chunk for chunk in chunks if "print('line 0')" in chunk.content]
    assert len(code_chunks) == 1
    assert "print('line 59')" in code_chunks[0].content
    for chunk in chunks:
        assert "Article: API Setup" in chunk.content
        assert "Article URL: https://support.optisigns.com/hc/en-us/articles/77" in chunk.content


def test_chunk_markdown_splits_long_paragraph_with_overlap() -> None:
    words = [f"word{i}" for i in range(220)]
    long_paragraph = "## Details\n" + " ".join(words)

    chunks = chunk_markdown(
        markdown_text=long_paragraph,
        title="Long Guide",
        article_url="https://support.optisigns.com/hc/en-us/articles/88",
        max_tokens=120,
        overlap_tokens=30,
    )

    assert len(chunks) >= 2
    first_words = set(chunks[0].content.split())
    second_words = set(chunks[1].content.split())
    overlap_words = {w for w in first_words & second_words if w.startswith("word")}
    assert len(overlap_words) > 0
