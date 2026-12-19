"""CLI helper to test OptiBot answers against the populated Gemini File Search Store."""

from __future__ import annotations

import logging
import sys
import time

from src.config import Settings
from src.vector_store import GeminiFileSearchClient

logger = logging.getLogger(__name__)

OPTIBOT_SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""

DEFAULT_QUESTION = "How do I add a YouTube video?"


def main() -> int:
    """Query the configured File Search Store and print the assistant's reply."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
    )
    question = " ".join(sys.argv[1:]).strip() or DEFAULT_QUESTION
    settings = Settings.from_env(require_api_key=True)
    client = GeminiFileSearchClient(api_key=settings.gemini_api_key)

    logger.info("Looking up File Search Store: %s", settings.vector_store_name)
    store_name = client.get_or_create_store(settings.vector_store_name)

    logger.info("Querying model=%s against store=%s...", settings.gemini_model, store_name)
    started_at = time.perf_counter()
    answer = client.query_assistant(
        store_name=store_name,
        question=question,
        system_prompt=OPTIBOT_SYSTEM_PROMPT,
        model_name=settings.gemini_model,
    )
    elapsed_seconds = time.perf_counter() - started_at
    logger.info("Answered in %.2fs.", elapsed_seconds)

    print(f"\nStore: {store_name}")
    print(f"Question: {question}\n")
    print(answer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
