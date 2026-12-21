# WebCrawer — Knowledge-Base RAG Sync Pipeline

**Language:** **English** | [Tiếng Việt](README.vi.md)

[![CI](https://github.com/duc19092005/WebCrawer/actions/workflows/ci.yml/badge.svg)](https://github.com/duc19092005/WebCrawer/actions/workflows/ci.yml)
[![Daily Knowledge-Base Sync](https://github.com/duc19092005/WebCrawer/actions/workflows/daily_sync.yml/badge.svg)](https://github.com/duc19092005/WebCrawer/actions/workflows/daily_sync.yml)

An end-to-end, containerized pipeline that collects support documentation from the public Zendesk Help Center API, normalizes HTML into clean context-enriched Markdown, performs **stateless SHA-256 delta synchronization** into a **Google Gemini File Search Store** (managed vector database) via API, and serves a lightweight local **Gemini-style web chat UI** for grounded Q&A with clickable source citations.

---

## 1. Architecture Overview

```mermaid
flowchart LR
    A["Zendesk Help Center API<br/>(public JSON, no key needed)"] --> B["HTML → Clean Markdown<br/>(strip nav/ads + embed URL)"]
    B --> C["3-Layer Chunker<br/>(Structure + Context + Overlap)"]
    C --> D["Stateless SHA-256<br/>Delta Detection"]
    D -->|"added / updated only"| E["Google Gemini<br/>File Search Store"]
    F["GitHub Actions<br/>Daily Cron (Docker)"] -.-> A
    E --> G["Web Chat UI (chat_ui.py)<br/>& CLI (assistant_query.py)"]
```

### Design Principles
- **API-first, zero manual drag-and-drop:** Every article is scraped, cleaned, chunked, uploaded, updated, and queried programmatically through the official `google-genai` SDK.
- **Stateless cloud execution:** Fresh Docker containers and GitHub Actions runners retain no local disk state. Delta state is stored directly in each remote document's `display_name`, so there is no external database to provision.
- **Clean Python architecture (PEP 8):** Strictly typed dataclasses, dependency-injection protocols (`ScraperProtocol`, `VectorStoreProtocol`), `snake_case` / `PascalCase` / `UPPER_SNAKE_CASE` naming, verified automatically by `ruff`.
- **Lean & pragmatic:** Uses Zendesk's public JSON API instead of brittle HTML scraping, and stdlib `http.server` + vanilla HTML/CSS/JS for the chat UI (zero extra runtime dependencies).

---

## 2. Project Structure

```text
WebCrawer/
├── main.py                        # Entrypoint: scrape → clean → chunk → delta sync (exit 0)
├── chat_ui.py                     # Local Gemini-style web chat server (stdlib http.server)
├── src/
│   ├── config.py                  # Settings dataclass loaded & validated from env / .env
│   ├── models.py                  # Dataclasses: RawArticle, DocumentChunk, ProcessedArticle, SyncStats
│   ├── scraper.py                 # Zendesk API client (pagination, retry, YouTube guide merge)
│   ├── markdown_cleaner.py        # BeautifulSoup + markdownify normalization & slug generator
│   ├── chunker.py                 # 3-layer chunker: structure-aware + context header + overlap
│   ├── delta_sync.py              # SHA-256 hashing & added / updated / skipped classifier
│   ├── vector_store.py            # GeminiFileSearchClient (create/list/upload/delete/query)
│   └── assistant_query.py         # CLI query helper with the verbatim OptiBot system prompt
├── web/
│   ├── index.html                 # Gemini-inspired chat UI layout
│   ├── styles.css                 # Dark / Light theme, responsive layout, animations
│   └── app.js                     # Safe Markdown renderer, citation chips, copy, theme toggle
├── tests/                         # 15 offline pytest unit tests
│   ├── test_markdown_cleaner.py
│   ├── test_chunker.py
│   ├── test_delta_sync.py
│   ├── test_scraper.py
│   └── test_pipeline.py
├── .github/workflows/
│   ├── ci.yml                     # On push/PR: ruff check, pytest, docker build
│   └── daily_sync.yml             # Daily cron (02:00 UTC) + manual run + log artifact
├── docs/
│   └── screenshot.png             # Live assistant screenshot with citations
├── Dockerfile                     # Slim Python 3.11 image (~150 MB)
├── .env.sample                    # Environment template (no secrets committed)
├── pyproject.toml                 # pytest & ruff configuration
└── requirements*.txt              # Runtime and dev dependencies
```

---

## 3. Pipeline Deep Dive

### Step 1 — Scrape via Zendesk Help Center API (`src/scraper.py`)
- Calls the public endpoint `GET https://support.optisigns.com/api/v2/help_center/en-us/articles.json?per_page=50` (no API key required).
- Paginates via `next_page`, skips `draft=True` or empty articles, and retries transient errors with exponential backoff (up to 3 attempts).
- **Why `ARTICLE_LIMIT=40` instead of all 399 articles?**
  1. Satisfies the `≥ 30 articles` requirement while keeping runtime fast (~1–2 minutes).
  2. Avoids Gemini Free Tier rate limits (HTTP 429) and keeps GitHub Actions daily runs well below timeout.
  3. Fully configurable via a single environment variable (`ARTICLE_LIMIT=400` pulls the entire catalog with zero code changes).
- **Guaranteed YouTube coverage:** Also queries `/api/v2/help_center/articles/search.json?query=youtube&locale=en-us` and merges up to 2 deduplicated top results (so guides like *How to Use YouTube with OptiSigns* are always indexed, giving **42 unique articles** by default).

### Step 2 — Clean HTML → Markdown (`src/markdown_cleaner.py`)
- Strips noisy elements (`<script>`, `<style>`, `<nav>`, `<aside>`, `<footer>`, `<iframe>`, `<noscript>`, and empty `<a name="...">` anchors) and unwraps presentational `<span>` tags.
- Converts HTML to ATX Markdown (`#`, `##`, `###`), preserving relative links, bullet lists, and fenced code blocks.
- Prepends canonical metadata at the top of every `<slug>.md` file so the LLM always knows the real citation URL:
  ```markdown
  # How to Use YouTube with OptiSigns
  Article URL: https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns
  Updated At: 2026-...

  ---
  <Clean Markdown body>
  ```

### Step 3 — 3-Layer Chunking Strategy (`src/chunker.py` & `src/vector_store.py`)
To prevent mid-word slicing or loss of context when an isolated chunk is retrieved:
1. **Structure-aware splitting:** Splits by Markdown headings (`##`, `###`) and paragraphs (`\n\n`). Fenced code blocks (` ```...``` `) are treated as atomic blocks and never cut in half.
2. **Contextual header injection:** Injects `> Context: <Title> | Article URL: <url>` immediately under every `##` heading (outside code blocks), and prepends `Article / Section / Article URL` to each logical chunk. Even a middle-of-article chunk retains full identity and citation link.
3. **Token budget + overlap:** Uploads files with Gemini's `chunking_config.white_space_config`:
   - `max_tokens_per_chunk = 500` (~350–400 words, respecting word boundaries).
   - `max_overlap_tokens = 100` (20% overlap so boundary sentences retain continuity across adjacent chunks).
- Logs estimated `files_embedded` and `chunks_embedded` on every sync run.

### Step 4 — Stateless Delta Sync (`src/delta_sync.py`)
- Computes a deterministic 12-character SHA-256 digest of the normalized Markdown content.
- Encodes identity and version directly into each remote document's `display_name`:
  ```text
  {article_id}__{sha256_12}__{slug}.md
  ```
- On every run, the job lists existing documents in the Gemini File Search Store and classifies each article:
  - **`added`** — `article_id` not present remotely → upload new file.
  - **`updated`** — `article_id` exists, but SHA-256 hash changed → delete old document, upload new version.
  - **`skipped`** — `article_id` and hash both match → do nothing (zero redundant embedding cost).
- Prints a structured summary line before exiting `0`:
  ```text
  Sync complete | added=0 updated=0 skipped=42 | files_embedded=0 chunks_embedded=0 | elapsed=4.12s
  ```

---

## 4. Setup & Environment Variables

```bash
python -m venv .venv

# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt -r requirements-dev.txt
cp .env.sample .env
```

Only **`GEMINI_API_KEY`** is required (free tier available at [Google AI Studio](https://aistudio.google.com/apikey)). All other parameters have sensible defaults:

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `GEMINI_API_KEY` | **Yes** | — | Gemini API key (`API_KEY` is also accepted for Docker runs) |
| `VECTOR_STORE_NAME` | No | `support-kb-store` | Display name of the persistent File Search Store |
| `ARTICLE_LIMIT` | No | `40` | Target article count (`≥ 30`, plus deduplicated YouTube guides) |
| `MAX_TOKENS_PER_CHUNK` | No | `500` | Maximum tokens per chunk |
| `OVERLAP_TOKENS` | No | `100` | Overlapping tokens between adjacent chunks (20%) |
| `GEMINI_MODEL` | No | `gemini-2.5-flash` | Gemini model used for Q&A in CLI & Web Chat UI |
| `OUTPUT_DIR` | No | `data/articles` | Local folder where `<slug>.md` files are written |
| `LOG_LEVEL` | No | `INFO` | Console logging verbosity (`INFO`, `DEBUG`, etc.) |

---

## 5. Running Locally, Tests & Docker

```bash
# 1. Run full scrape + delta sync (cold run adds ~42; second run skips ~42)
python main.py

# 2. Save full console output to a log file
python main.py 2>&1 | Tee-Object -FilePath last_run.log

# 3. Query via CLI using the verbatim OptiBot system prompt
python -m src.assistant_query "How do I add a YouTube video?"

# 4. Launch the local Gemini-style web chat UI (open http://127.0.0.1:8000)
python chat_ui.py

# 5. Lint & run offline unit tests (15 tests, no API key required)
ruff check .
pytest

# 6. Build the Docker image (supports both sync pipeline and web chat UI)
docker build -t kb-rag-sync .

# 6a. Run the sync pipeline via Docker (runs once and exits 0)
docker run --rm -e GEMINI_API_KEY="your_gemini_api_key" kb-rag-sync main.py

# 6b. Run the Gemini-style web chat UI via Docker (open http://127.0.0.1:8000)
docker run --rm -p 8000:8000 \
  --env-file .env \
  -e CHAT_UI_HOST=0.0.0.0 \
  kb-rag-sync chat_ui.py
# Or pass the key directly instead of --env-file:
# docker run --rm -p 8000:8000 -e GEMINI_API_KEY="your_gemini_api_key" -e CHAT_UI_HOST=0.0.0.0 kb-rag-sync chat_ui.py
```

---

## 6. Test Suite (15 Offline Unit Tests)

All unit tests run completely offline via `pytest` (no `GEMINI_API_KEY` or network access required) and are executed automatically in CI on every push and pull request.

| Test File | # | Cases Covered |
| :--- | :-: | :--- |
| `tests/test_markdown_cleaner.py` | 5 | • Slug generation prefers URL segment and falls back to sanitized title<br/>• Strips `<script>`, `<style>`, `<nav>`, `<aside>`, `<footer>`, and empty `<a name="">` anchors while preserving headings, relative links, and fenced code blocks<br/>• Embeds canonical `Article URL:` and `Updated At:` header<br/>• Writes processed article to `<slug>.md` |
| `tests/test_chunker.py` | 4 | • Token estimation handles empty, whitespace, and normal text<br/>• Injects `> Context:` header under `##` headings only outside code blocks<br/>• Keeps long fenced code blocks intact and attaches `Article` / `Article URL` header to every chunk<br/>• Splits oversized paragraphs on word boundaries with overlapping words across adjacent chunks |
| `tests/test_delta_sync.py` | 3 | • Deterministic 12-char SHA-256 hash & remote `display_name` round-trip encoding/parsing<br/>• Rejects untracked remote filenames safely<br/>• Classifies `added`, `updated`, and `skipped` accurately |
| `tests/test_scraper.py` | 2 | • Follows Zendesk `next_page` pagination while filtering out `draft=True` and empty bodies<br/>• Merges supplemental YouTube search results with deduplication by `article_id` |
| `tests/test_pipeline.py` | 1 | • End-to-end `run_sync()` lifecycle with mocked scraper & vector store: cold run (`added=2`), unchanged rerun (`skipped=2`), and modified article (`updated=1`, deletes old doc & uploads new) |

```bash
# Run all tests with verbose output
pytest -v

# Check PEP 8 / lint rules
ruff check .
```

---

## 7. CI/CD & Daily Job Logs

- **Continuous Integration ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)):** Runs on every push and pull request to `main` — executes `ruff check .`, `pytest`, and `docker build -t kb-rag-sync:ci .`.
  - Runs: [GitHub Actions — CI](https://github.com/duc19092005/WebCrawer/actions/workflows/ci.yml)
- **Daily Sync Job ([`.github/workflows/daily_sync.yml`](.github/workflows/daily_sync.yml)):** Scheduled daily at `02:00 UTC` (plus manual `workflow_dispatch`). Builds the `Dockerfile`, runs the sync container with repository secret `GEMINI_API_KEY`, logs `added / updated / skipped`, and uploads `last_run.log` as a downloadable artifact.
  - Runs & artifacts: [GitHub Actions — Daily Knowledge-Base Sync](https://github.com/duc19092005/WebCrawer/actions/workflows/daily_sync.yml)

---

## 8. Assistant Demo & Why a Custom Web UI Was Built

> **Why not a screenshot directly from Google AI Studio's chat UI?**
> Google AI Studio's default web chat interface (`aistudio.google.com/prompts/new_chat`) currently does **not** expose a UI selector to attach an existing API-created **File Search Store** (`fileSearchStores/...`). In other words, Google's managed RAG File Search tool is **API-only** — requests sent from the default web chat UI cannot automatically read documents stored inside `fileSearchStores/supportkbstore-eozwabqn486s`.
>
> To stay 100% compliant with the mandatory **API upload (no UI drag-and-drop)** requirement while still providing a clean visual demo, the store is created, indexed, and queried directly through the official `google-genai` SDK. A lightweight, zero-dependency local web chat UI (`chat_ui.py` + `web/`) is included to demonstrate live grounded answers using the exact **verbatim OptiBot system prompt** with clickable `Article URL:` citations.

![OptiBot Web Chat UI answering how to add a YouTube video with cited URL](docs/screenshot.png)

### Verbatim System Prompt Used
```text
You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply.
```
