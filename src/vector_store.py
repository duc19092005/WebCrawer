"""Google Gemini File Search Store client for programmatic vector-store uploads."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from src.delta_sync import parse_remote_display_name
from src.models import RemoteDocument

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = 2
MAX_POLL_ATTEMPTS = 90


class GeminiFileSearchClient:
    """Manages a persistent Google Gemini File Search Store via the official GenAI SDK."""

    def __init__(self, api_key: str) -> None:
        self._client = genai.Client(api_key=api_key)

    def get_or_create_store(self, display_name: str) -> str:
        """Return the resource name of an existing store matching `display_name`, or create one."""
        for store in self._client.file_search_stores.list():
            if getattr(store, "display_name", None) == display_name and store.name:
                logger.info("Reusing existing File Search Store: %s (%s)", display_name, store.name)
                return store.name

        created = self._client.file_search_stores.create(
            config={"display_name": display_name}
        )
        if not created.name:
            raise RuntimeError("Gemini API returned a File Search Store without a resource name.")
        logger.info("Created new File Search Store: %s (%s)", display_name, created.name)
        return created.name

    def list_documents(self, store_name: str) -> list[RemoteDocument]:
        """List all indexed documents in `store_name` that follow our stateless naming scheme."""
        documents: list[RemoteDocument] = []
        for doc in self._client.file_search_stores.documents.list(parent=store_name):
            display_name = getattr(doc, "display_name", "") or ""
            parsed = parse_remote_display_name(display_name)
            if parsed is None or not doc.name:
                continue
            article_id, content_hash = parsed
            documents.append(
                RemoteDocument(
                    document_name=doc.name,
                    display_name=display_name,
                    article_id=article_id,
                    content_hash=content_hash,
                )
            )
        logger.info("Found %d tracked documents in store %s.", len(documents), store_name)
        return documents

    def delete_document(self, document_name: str) -> None:
        """Delete an outdated document from the File Search Store."""
        self._client.file_search_stores.documents.delete(
            name=document_name,
            config={"force": True},
        )
        logger.info("Deleted outdated document: %s", document_name)

    def upload_file(
        self,
        store_name: str,
        file_path: Path,
        display_name: str,
        max_tokens_per_chunk: int = 500,
        overlap_tokens: int = 100,
    ) -> None:
        """Upload a Markdown file to the File Search Store and wait for indexing to finish."""
        upload_config: dict[str, Any] = {
            "display_name": display_name,
            "mime_type": "text/markdown",
            "chunking_config": {
                "white_space_config": {
                    "max_tokens_per_chunk": max_tokens_per_chunk,
                    "max_overlap_tokens": overlap_tokens,
                }
            },
        }
        operation = self._client.file_search_stores.upload_to_file_search_store(
            file=str(file_path),
            file_search_store_name=store_name,
            config=upload_config,
        )
        self._wait_for_operation(operation, display_name)

    def query_assistant(
        self,
        store_name: str,
        question: str,
        system_prompt: str,
        model_name: str = "gemini-2.5-flash",
    ) -> str:
        """Query Gemini grounded on the File Search Store with the verbatim system prompt."""
        response = self._client.models.generate_content(
            model=model_name,
            contents=question,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                tools=[
                    types.Tool(
                        file_search=types.FileSearch(
                            file_search_store_names=[store_name]
                        )
                    )
                ],
            ),
        )
        return response.text or ""

    def _wait_for_operation(self, operation: Any, label: str) -> None:
        """Poll a long-running Gemini upload/indexing operation until completion."""
        for _ in range(MAX_POLL_ATTEMPTS):
            if getattr(operation, "done", False):
                if getattr(operation, "error", None):
                    raise RuntimeError(f"Indexing failed for {label}: {operation.error}")
                return
            time.sleep(POLL_INTERVAL_SECONDS)
            operation = self._client.operations.get(operation)
        raise TimeoutError(f"Timed out waiting for indexing operation to finish for {label}.")
