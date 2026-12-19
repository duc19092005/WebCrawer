"""Lightweight local web chat UI backed by the Gemini File Search Store.

Uses only Python's standard library (`http.server`) plus the existing
`GeminiFileSearchClient` so no extra dependencies are required.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import sys
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from src.assistant_query import OPTIBOT_SYSTEM_PROMPT
from src.config import Settings
from src.vector_store import GeminiFileSearchClient

logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent / "web"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
MAX_REQUEST_BYTES = 64 * 1024


class ChatAppState:
    """Shared read-only state initialized once when the web server starts."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = GeminiFileSearchClient(api_key=settings.gemini_api_key)
        self.store_name = self.client.get_or_create_store(settings.vector_store_name)

    def get_info(self) -> dict[str, Any]:
        """Return safe UI metadata about the connected knowledge base."""
        local_article_count = 0
        if self.settings.output_dir.exists():
            local_article_count = sum(1 for _ in self.settings.output_dir.glob("*.md"))

        return {
            "display_name": self.settings.vector_store_name,
            "store_name": self.store_name,
            "model": self.settings.gemini_model,
            "article_count": local_article_count,
            "system_prompt": OPTIBOT_SYSTEM_PROMPT,
        }


def _create_handler(state: ChatAppState) -> type[BaseHTTPRequestHandler]:
    """Bind shared `ChatAppState` to a request handler class."""

    class ChatRequestHandler(BaseHTTPRequestHandler):
        """HTTP handler serving static Gemini-style chat assets and JSON API routes."""

        def do_GET(self) -> None:  # noqa: N802
            parsed_path = urlparse(self.path).path
            if parsed_path == "/api/info":
                self._send_json(HTTPStatus.OK, state.get_info())
                return
            self._serve_static(parsed_path)

        def do_POST(self) -> None:  # noqa: N802
            parsed_path = urlparse(self.path).path
            if parsed_path != "/api/chat":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
                return

            payload = self._read_json_body()
            if payload is None:
                return

            message = str(payload.get("message") or "").strip()
            if not message:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Message cannot be empty."})
                return

            logger.info("Chat query received (%d chars): %s", len(message), message[:120])
            started_at = time.perf_counter()
            try:
                answer = state.client.query_assistant(
                    store_name=state.store_name,
                    question=message,
                    system_prompt=OPTIBOT_SYSTEM_PROMPT,
                    model_name=state.settings.gemini_model,
                )
            except Exception as exc:
                logger.exception("Gemini query failed.")
                self._send_json(
                    HTTPStatus.BAD_GATEWAY,
                    {"error": f"Failed to query Gemini File Search Store: {exc}"},
                )
                return

            elapsed_seconds = round(time.perf_counter() - started_at, 2)
            logger.info("Chat query answered in %.2fs.", elapsed_seconds)
            self._send_json(
                HTTPStatus.OK,
                {
                    "answer": answer,
                    "elapsed_seconds": elapsed_seconds,
                    "model": state.settings.gemini_model,
                    "store_name": state.store_name,
                },
            )

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            """Route stdlib HTTP access logs through Python's structured logger."""
            logger.info("%s - %s", self.address_string(), format % args)

        def _serve_static(self, request_path: str) -> None:
            relative = "index.html" if request_path in ("/", "") else request_path.lstrip("/")
            candidate = (WEB_DIR / relative).resolve()

            # Prevent directory traversal outside web/
            if WEB_DIR.resolve() not in candidate.parents and candidate != WEB_DIR.resolve():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden."})
                return

            if not candidate.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found."})
                return

            mime_type, _ = mimetypes.guess_type(str(candidate))
            content_type = mime_type or "application/octet-stream"
            if content_type.startswith(("text/", "application/javascript")):
                content_type = f"{content_type}; charset=utf-8"

            data = candidate.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any] | None:
            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length."})
                return None

            if content_length <= 0 or content_length > MAX_REQUEST_BYTES:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid request body size."})
                return None

            raw_body = self.rfile.read(content_length)
            try:
                data = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Malformed JSON payload."})
                return None

            if not isinstance(data, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "JSON body must be an object."})
                return None
            return data

        def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return ChatRequestHandler


def main() -> int:
    """Start the local web chat server and serve until interrupted."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
    )
    settings = Settings.from_env(require_api_key=True)
    host = os.getenv("CHAT_UI_HOST", DEFAULT_HOST)
    port = int(os.getenv("PORT", str(DEFAULT_PORT)))

    logger.info("Connecting to Gemini File Search Store '%s'...", settings.vector_store_name)
    state = ChatAppState(settings)
    handler = _create_handler(state)
    server = ThreadingHTTPServer((host, port), handler)

    url = f"http://{host}:{port}"
    logger.info("OptiBot Chat UI running at %s (store=%s)", url, state.store_name)
    logger.info("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down server...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
