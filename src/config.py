"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_VECTOR_STORE_NAME = "support-kb-store"
DEFAULT_ARTICLE_LIMIT = 40
DEFAULT_MAX_TOKENS_PER_CHUNK = 500
DEFAULT_OVERLAP_TOKENS = 100
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_OUTPUT_DIR = "data/articles"


@dataclass(frozen=True)
class Settings:
    """Validated runtime settings for the sync pipeline."""

    gemini_api_key: str
    vector_store_name: str = DEFAULT_VECTOR_STORE_NAME
    article_limit: int = DEFAULT_ARTICLE_LIMIT
    max_tokens_per_chunk: int = DEFAULT_MAX_TOKENS_PER_CHUNK
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS
    gemini_model: str = DEFAULT_GEMINI_MODEL
    output_dir: Path = Path(DEFAULT_OUTPUT_DIR)

    @classmethod
    def from_env(cls, require_api_key: bool = True) -> Settings:
        """Load settings from `.env` and process environment variables."""
        load_dotenv()

        api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("API_KEY") or "").strip()
        if require_api_key and not api_key:
            raise ValueError(
                "Missing API key. Set GEMINI_API_KEY (or API_KEY) in environment or .env."
            )

        article_limit = int(os.getenv("ARTICLE_LIMIT", str(DEFAULT_ARTICLE_LIMIT)))
        max_tokens = int(os.getenv("MAX_TOKENS_PER_CHUNK", str(DEFAULT_MAX_TOKENS_PER_CHUNK)))
        overlap_tokens = int(os.getenv("OVERLAP_TOKENS", str(DEFAULT_OVERLAP_TOKENS)))

        if article_limit < 1:
            raise ValueError("ARTICLE_LIMIT must be >= 1.")
        if overlap_tokens < 0 or overlap_tokens >= max_tokens:
            raise ValueError("OVERLAP_TOKENS must be >= 0 and < MAX_TOKENS_PER_CHUNK.")

        return cls(
            gemini_api_key=api_key,
            vector_store_name=os.getenv("VECTOR_STORE_NAME", DEFAULT_VECTOR_STORE_NAME).strip(),
            article_limit=article_limit,
            max_tokens_per_chunk=max_tokens,
            overlap_tokens=overlap_tokens,
            gemini_model=os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip(),
            output_dir=Path(os.getenv("OUTPUT_DIR", DEFAULT_OUTPUT_DIR)),
        )
