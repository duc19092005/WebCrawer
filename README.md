# WebCrawer — KB RAG Sync Pipeline

[![CI](https://github.com/duc19092005/WebCrawer/actions/workflows/ci.yml/badge.svg)](https://github.com/duc19092005/WebCrawer/actions/workflows/ci.yml)
[![Daily Knowledge-Base Sync](https://github.com/duc19092005/WebCrawer/actions/workflows/daily_sync.yml/badge.svg)](https://github.com/duc19092005/WebCrawer/actions/workflows/daily_sync.yml)

Automated pipeline that scrapes support articles via the public Zendesk Help Center API, normalizes them into context-rich Markdown, and performs stateless delta uploads into a **Google Gemini File Search Store** (managed vector store) via API.

## Architecture

```mermaid
flowchart LR
    A["Zendesk Help Center API"] --> B["Clean Markdown\n(HTML → .md + Article URL)"]
    B --> C["3-Layer Chunker\n(Structure + Context + Overlap)"]
    C --> D["Stateless SHA-256\nDelta Detection"]
    D -->|"added / updated only"| E["Gemini File Search Store\n(API Vector DB)"]
    F["GitHub Actions\nDaily Cron (Docker)"] -.-> A
    E --> G["Web Chat UI (chat_ui.py)\n& CLI (assistant_query.py)"]
```

## 1. Setup

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt -r requirements-dev.txt
cp .env.sample .env
```

Set **`GEMINI_API_KEY`** in `.env` (from [Google AI Studio](https://aistudio.google.com/apikey)). All other parameters have working defaults:

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `GEMINI_API_KEY` | Yes | — | Gemini API key (`API_KEY` is also accepted for Docker runs) |
| `VECTOR_STORE_NAME` | No | `support-kb-store` | Display name of the persistent File Search Store |
| `ARTICLE_LIMIT` | No | `40` | Articles pulled (`>= 30`, auto-merges YouTube guides) |
| `MAX_TOKENS_PER_CHUNK` | No | `500` | Maximum tokens per chunk |
| `OVERLAP_TOKENS` | No | `100` | Token overlap between consecutive chunks (20%) |
| `GEMINI_MODEL` | No | `gemini-2.5-flash` | Model used by CLI & Web Chat UI |
| `OUTPUT_DIR` | No | `data/articles` | Local folder for generated `<slug>.md` files |

## 2. Chunking & Stateless Delta Strategy

1. **Structure-aware splitting:** Splits Markdown by headings (`##`, `###`) and paragraphs (`\n\n`) while keeping fenced code blocks intact.
2. **Contextual header injection:** Embeds `# Title`, `Article URL:`, and `> Context: <Title> | Article URL: <url>` under each `##` heading so isolated chunks retain full identity and citation URLs.
3. **Token budget + overlap:** Uploaded with Gemini `white_space_config` (`max_tokens_per_chunk=500`, `max_overlap_tokens=100`) to preserve continuity across chunk boundaries.
4. **Stateless delta sync:** Each remote document encodes `{article_id}__{sha256_12}__{slug}.md` in its `display_name`, so fresh Docker/CI containers accurately classify `added`, `updated`, and `skipped` with zero local database state.

## 3. Run Locally & Docker

```bash
# Scrape, clean, and delta-sync to Gemini File Search Store
python main.py

# Sanity check via CLI (verbatim system prompt)
python -m src.assistant_query "How do I add a YouTube video?"

# Launch the local Gemini-style web chat UI (stdlib only, zero extra deps)
python chat_ui.py
# Open http://127.0.0.1:8000

# Lint & unit tests (15 tests)
ruff check .
pytest

# Docker (runs once and exits 0)
docker build -t kb-rag-sync .
docker run --rm -e API_KEY="your_gemini_api_key" kb-rag-sync main.py
```

## 4. Daily Job Logs

Scheduled daily at `02:00 UTC` via [`.github/workflows/daily_sync.yml`](.github/workflows/daily_sync.yml) running the Docker image with repository secret `GEMINI_API_KEY` and uploading `last_run.log` as an artifact.

- **Daily Sync runs & artifacts:** [GitHub Actions — Daily Knowledge-Base Sync](https://github.com/duc19092005/WebCrawer/actions/workflows/daily_sync.yml)
- **CI runs (lint, tests, Docker build):** [GitHub Actions — CI](https://github.com/duc19092005/WebCrawer/actions/workflows/ci.yml)

## 5. Assistant Screenshot & Demo Note

> **Note on Google AI Studio UI:** Google AI Studio's default web chat interface (`aistudio.google.com/prompts/new_chat`) currently does **not** support attaching an existing API-created **File Search Store** (`fileSearchStores/...`). Because the Gemini File Search RAG feature is **API-only**, the store is populated and queried programmatically via the official `google-genai` SDK. A lightweight local web chat UI (`chat_ui.py` + `web/`, zero extra dependencies) is included to demonstrate live grounded Q&A with clickable `Article URL:` citations using the exact verbatim system prompt.

![OptiBot Web Chat UI answering how to add a YouTube video with cited URL](docs/screenshot.png)
