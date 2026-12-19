"""Structure-aware Markdown chunker with contextual headers and token overlap."""

from __future__ import annotations

import re

from src.models import DocumentChunk

HEADING_PATTERN = re.compile(r"^(#{2,3})\s+(.+)$")


def estimate_token_count(text: str) -> int:
    """Estimate token count deterministically (~4/3 tokens per whitespace word)."""
    words = text.split()
    if not words:
        return 0
    return max(1, (len(words) * 4 + 2) // 3)


def enrich_markdown_with_section_context(
    markdown_text: str,
    title: str,
    article_url: str,
) -> str:
    """Inject a compact context reference under each H2 heading to preserve RAG grounding."""
    enriched_lines: list[str] = []
    in_code_block = False

    for line in markdown_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            enriched_lines.append(line)
            continue

        enriched_lines.append(line)
        if not in_code_block and line.startswith("## "):
            enriched_lines.append(f"> Context: {title} | Article URL: {article_url}")

    return "\n".join(enriched_lines) + "\n"


def chunk_markdown(
    markdown_text: str,
    title: str,
    article_url: str,
    max_tokens: int = 500,
    overlap_tokens: int = 100,
) -> list[DocumentChunk]:
    """Split Markdown into context-preserving chunks without breaking fenced code blocks."""
    sections = _split_by_headings(markdown_text)
    chunks: list[DocumentChunk] = []

    for section_title, section_body in sections:
        context_header = (
            f"Article: {title}\n"
            f"Section: {section_title}\n"
            f"Article URL: {article_url}\n"
            "---\n"
        )
        header_tokens = estimate_token_count(context_header)
        body_budget = max(50, max_tokens - header_tokens)

        blocks = _split_into_atomic_blocks(section_body)
        sub_bodies = _pack_blocks_with_overlap(
            blocks=blocks,
            max_tokens=body_budget,
            overlap_tokens=min(overlap_tokens, body_budget // 2),
        )

        for body_part in sub_bodies:
            if not body_part.strip():
                continue
            full_text = f"{context_header}{body_part.strip()}"
            chunks.append(
                DocumentChunk(
                    index=len(chunks),
                    section=section_title,
                    content=full_text,
                    token_count=estimate_token_count(full_text),
                )
            )

    if not chunks:
        fallback = f"Article: {title}\nArticle URL: {article_url}\n---\n{markdown_text.strip()}"
        chunks.append(
            DocumentChunk(
                index=0,
                section="Overview",
                content=fallback,
                token_count=estimate_token_count(fallback),
            )
        )

    return chunks


def _split_by_headings(markdown_text: str) -> list[tuple[str, str]]:
    """Group Markdown lines by H2/H3 headings while respecting fenced code blocks."""
    sections: list[tuple[str, str]] = []
    current_heading = "Overview"
    current_lines: list[str] = []
    in_code_block = False

    for line in markdown_text.splitlines():
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
            current_lines.append(line)
            continue

        heading_match = HEADING_PATTERN.match(line) if not in_code_block else None
        if heading_match:
            if current_lines:
                sections.append((current_heading, "\n".join(current_lines).strip()))
            current_heading = heading_match.group(2).strip()
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_heading, "\n".join(current_lines).strip()))

    return [(heading, body) for heading, body in sections if body]


def _split_into_atomic_blocks(section_body: str) -> list[str]:
    """Split a section into paragraphs while keeping fenced code blocks intact."""
    blocks: list[str] = []
    buffer: list[str] = []
    in_code_block = False

    for line in section_body.splitlines():
        if line.strip().startswith("```"):
            if not in_code_block and buffer:
                blocks.append("\n".join(buffer).strip())
                buffer = []
            in_code_block = not in_code_block
            buffer.append(line)
            if not in_code_block:
                blocks.append("\n".join(buffer).strip())
                buffer = []
            continue

        if in_code_block:
            buffer.append(line)
            continue

        if not line.strip():
            if buffer:
                blocks.append("\n".join(buffer).strip())
                buffer = []
        else:
            buffer.append(line)

    if buffer:
        blocks.append("\n".join(buffer).strip())

    return [block for block in blocks if block]


def _pack_blocks_with_overlap(
    blocks: list[str],
    max_tokens: int,
    overlap_tokens: int,
) -> list[str]:
    """Pack atomic blocks into chunks within `max_tokens`, carrying trailing overlap."""
    packed: list[str] = []
    current_blocks: list[str] = []
    current_tokens = 0

    for block in blocks:
        block_tokens = estimate_token_count(block)
        is_code_block = block.startswith("```")

        if not is_code_block and block_tokens > max_tokens:
            if current_blocks:
                packed.append("\n\n".join(current_blocks))
                current_blocks = []
                current_tokens = 0
            packed.extend(_split_oversized_paragraph(block, max_tokens, overlap_tokens))
            continue

        if current_blocks and current_tokens + block_tokens > max_tokens:
            packed.append("\n\n".join(current_blocks))
            overlap_tail = _take_overlap_tail(current_blocks, overlap_tokens)
            current_blocks = overlap_tail + [block]
            current_tokens = sum(estimate_token_count(item) for item in current_blocks)
        else:
            current_blocks.append(block)
            current_tokens += block_tokens

    if current_blocks:
        packed.append("\n\n".join(current_blocks))

    return packed


def _split_oversized_paragraph(
    paragraph: str,
    max_tokens: int,
    overlap_tokens: int,
) -> list[str]:
    """Split a single long paragraph on word boundaries with word-level overlap."""
    words = paragraph.split()
    max_words = max(20, (max_tokens * 3) // 4)
    overlap_words = min((overlap_tokens * 3) // 4, max_words // 2)
    step = max(1, max_words - overlap_words)

    pieces: list[str] = []
    for start in range(0, len(words), step):
        segment = words[start : start + max_words]
        if not segment:
            break
        pieces.append(" ".join(segment))
        if start + max_words >= len(words):
            break
    return pieces


def _take_overlap_tail(blocks: list[str], overlap_tokens: int) -> list[str]:
    """Extract trailing text up to `overlap_tokens` to prepend to the next chunk."""
    if overlap_tokens <= 0 or not blocks:
        return []

    combined_words = "\n\n".join(blocks).split()
    target_words = max(1, (overlap_tokens * 3) // 4)
    tail_words = combined_words[-target_words:]
    return [" ".join(tail_words)] if tail_words else []
