"""Unit tests for the Zendesk Help Center API scraper."""

from __future__ import annotations

from typing import Any

from src.scraper import ZendeskScraper


class FakeResponse:
    """Minimal mock response object mimicking `requests.Response`."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class FakeSession:
    """Minimal mock HTTP session serving pre-registered URL payloads."""

    def __init__(self, routes: dict[str, dict[str, Any]]) -> None:
        self._routes = routes
        self.headers: dict[str, str] = {}

    def get(self, url: str, timeout: int = 20) -> FakeResponse:
        if url not in self._routes:
            raise AssertionError(f"Unexpected URL requested: {url}")
        return FakeResponse(self._routes[url])


def test_scraper_paginates_and_filters_drafts_and_empty_bodies() -> None:
    base = "https://example.test/api/v2/help_center"
    page_1 = f"{base}/en-us/articles.json?per_page=50"
    page_2 = f"{base}/en-us/articles.json?page=2&per_page=50"

    session = FakeSession(
        {
            page_1: {
                "articles": [
                    {
                        "id": 1,
                        "title": "Getting Started",
                        "html_url": "https://example.test/1",
                        "updated_at": "2026-12-01T00:00:00Z",
                        "draft": False,
                        "body": "<p>Welcome</p>",
                    },
                    {
                        "id": 2,
                        "title": "Draft Article",
                        "html_url": "https://example.test/2",
                        "updated_at": "2026-12-01T00:00:00Z",
                        "draft": True,
                        "body": "<p>Hidden</p>",
                    },
                    {
                        "id": 3,
                        "title": "Empty Body",
                        "html_url": "https://example.test/3",
                        "updated_at": "2026-12-01T00:00:00Z",
                        "draft": False,
                        "body": "   ",
                    },
                ],
                "next_page": page_2,
            },
            page_2: {
                "articles": [
                    {
                        "id": 4,
                        "title": "How to Add a YouTube Video",
                        "html_url": "https://example.test/4",
                        "updated_at": "2026-12-02T00:00:00Z",
                        "draft": False,
                        "body": "<p>Paste YouTube URL.</p>",
                    }
                ],
                "next_page": None,
            },
        }
    )

    scraper = ZendeskScraper(base_url=base, session=session)  # type: ignore[arg-type]
    articles = scraper.fetch_articles(limit=2, ensure_youtube=False)

    assert [a.article_id for a in articles] == [1, 4]


def test_scraper_merges_youtube_article_when_missing_from_initial_batch() -> None:
    base = "https://example.test/api/v2/help_center"
    page_1 = f"{base}/en-us/articles.json?per_page=50"
    search_url = f"{base}/articles/search.json?query=youtube&locale=en-us"

    session = FakeSession(
        {
            page_1: {
                "articles": [
                    {
                        "id": 10,
                        "title": "Trash Restore Guide",
                        "html_url": "https://example.test/10",
                        "updated_at": "2026-12-01T00:00:00Z",
                        "draft": False,
                        "body": "<p>Restore items.</p>",
                    }
                ],
                "next_page": None,
            },
            search_url: {
                "results": [
                    {
                        "id": 99,
                        "title": "How to use YouTube Live",
                        "html_url": "https://example.test/99",
                        "updated_at": "2026-12-03T00:00:00Z",
                        "draft": False,
                        "body": "<p>Add YouTube Live URL.</p>",
                    }
                ]
            },
        }
    )

    scraper = ZendeskScraper(base_url=base, session=session)  # type: ignore[arg-type]
    articles = scraper.fetch_articles(limit=1, ensure_youtube=True)

    assert [a.article_id for a in articles] == [10, 99]
