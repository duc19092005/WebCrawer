"""Zendesk Help Center API scraper for support articles."""

from __future__ import annotations

import logging
import time
from typing import Any

import requests

from src.models import RawArticle

logger = logging.getLogger(__name__)

DEFAULT_LOCALE = "en-us"
DEFAULT_BASE_URL = "https://support.optisigns.com/api/v2/help_center"
DEFAULT_PER_PAGE = 50
DEFAULT_TIMEOUT_SECONDS = 20
MAX_RETRIES = 3


class ZendeskScraper:
    """Fetches published articles from a public Zendesk Help Center API."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        locale: str = DEFAULT_LOCALE,
        session: requests.Session | None = None,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._locale = locale
        self._session = session or requests.Session()
        self._session.headers.setdefault("User-Agent", "kb-rag-sync/1.0")
        self._timeout_seconds = timeout_seconds

    def fetch_articles(
        self,
        limit: int = 40,
        ensure_youtube: bool = True,
    ) -> list[RawArticle]:
        """Fetch up to `limit` published articles, optionally ensuring YouTube docs are included."""
        articles_by_id: dict[int, RawArticle] = {}
        next_url: str | None = (
            f"{self._base_url}/{self._locale}/articles.json?per_page={DEFAULT_PER_PAGE}"
        )

        while next_url and len(articles_by_id) < limit:
            payload = self._get_json(next_url)
            for raw_item in payload.get("articles", []):
                parsed = self._parse_article(raw_item)
                if parsed is not None:
                    articles_by_id[parsed.article_id] = parsed
                    if len(articles_by_id) >= limit:
                        break
            next_url = payload.get("next_page")

        if ensure_youtube:
            self._merge_youtube_articles(articles_by_id, max_extra=2)

        articles = list(articles_by_id.values())
        logger.info("Fetched %d published articles from Zendesk API.", len(articles))
        return articles

    def _merge_youtube_articles(
        self,
        articles_by_id: dict[int, RawArticle],
        max_extra: int = 2,
    ) -> None:
        """Query Zendesk search API to ensure YouTube setup guides are present."""
        search_url = f"{self._base_url}/articles/search.json?query=youtube&locale={self._locale}"
        try:
            payload = self._get_json(search_url)
        except (requests.RequestException, RuntimeError) as exc:
            logger.warning("Failed to fetch supplemental YouTube articles: %s", exc)
            return

        added = 0
        for raw_item in payload.get("results", []):
            parsed = self._parse_article(raw_item)
            if parsed is not None and parsed.article_id not in articles_by_id:
                articles_by_id[parsed.article_id] = parsed
                added += 1
                if added >= max_extra:
                    break

    def _get_json(self, url: str) -> dict[str, Any]:
        """Perform an HTTP GET with simple exponential backoff on transient failures."""
        last_error: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = self._session.get(url, timeout=self._timeout_seconds)
                response.raise_for_status()
                return response.json()
            except requests.RequestException as exc:
                last_error = exc
                if attempt < MAX_RETRIES:
                    sleep_seconds = 2 ** (attempt - 1)
                    logger.warning(
                        "Request failed (attempt %d/%d) for %s: %s. Retrying in %ds...",
                        attempt,
                        MAX_RETRIES,
                        url,
                        exc,
                        sleep_seconds,
                    )
                    time.sleep(sleep_seconds)
        raise RuntimeError(f"Failed to fetch {url} after {MAX_RETRIES} attempts") from last_error

    @staticmethod
    def _parse_article(raw_item: dict[str, Any]) -> RawArticle | None:
        """Convert a Zendesk JSON article dict to `RawArticle`, skipping drafts and empty bodies."""
        if raw_item.get("draft"):
            return None
        body_html = (raw_item.get("body") or "").strip()
        if not body_html:
            return None

        return RawArticle(
            article_id=int(raw_item["id"]),
            title=(raw_item.get("title") or "Untitled").strip(),
            html_url=(raw_item.get("html_url") or "").strip(),
            updated_at=(raw_item.get("updated_at") or "").strip(),
            body_html=body_html,
        )
