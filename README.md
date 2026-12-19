# WebCrawer — KB RAG Sync Pipeline

Automated pipeline that scrapes support articles via the Zendesk Help Center API, normalizes them into context-rich Markdown, and performs stateless delta uploads into a **Google Gemini File Search Store** (managed vector store) via API.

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

Set **`GEMINI_API_KEY`** in `.env` (from [Google AI Studio](https://aistudio.google.com/apikey)). All other variables have working defaults:

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `GEMINI_API_KEY` | Yes | — | Gemini API key (`API_KEY` is also accepted for Docker runs) |
| `VECTOR_STORE_NAME` | No | `support-kb-store` | Display name of the persistent File Search Store |
| `ARTICLE_LIMIT` | No | `40` | Number of articles to pull (`>= 30`, auto-includes YouTube docs) |
| `MAX_TOKENS_PER_CHUNK` | No | `500` | Maximum tokens per chunk |
| `OVERLAP_TOKENS` | No | `100` | Token overlap between consecutive chunks (20%) |
| `GEMINI_MODEL` | No | `gemini-2.5-flash` | Model used by `src/assistant_query.py` |
| `OUTPUT_DIR` | No | `data/articles` | Local folder where `<slug>.md` files are saved |

## 2. Chunking Strategy (3 Layers)

1. **Structure-aware splitting:** Splits Markdown by headings (`##`, `###`) and paragraphs (`\n\n`) while keeping fenced code blocks intact.
2. **Contextual header injection:** Adds `# Title`, `Article URL:`, and `> Context: <Title> | Article URL: <url>` under each `##` section so standalone chunks retain identity and citation URLs.
3. **Token budget + overlap:** Uploaded with Gemini `white_space_config` (`max_tokens_per_chunk=500`, `max_overlap_tokens=100`) to preserve continuity across boundaries.

Delta sync is **stateless**: each remote document's `display_name` encodes `{article_id}__{sha256_12}__{slug}.md`, so runs on fresh containers accurately classify `added`, `updated`, and `skipped` with zero local database state.

## 3. Run Locally

```bash
# Scrape, clean, and delta-sync to Gemini File Search Store
python main.py

# Sanity check assistant via CLI with verbatim system prompt
python -m src.assistant_query "How do I add a YouTube video?"

# Optional: Launch the local Gemini-style web chat UI (zero extra deps)
python chat_ui.py
# Open http://127.0.0.1:8000

# Run tests and lint
pytest
ruff check .
```

## 4. Run with Docker

```bash
docker build -t kb-rag-sync .
docker run --rm -e API_KEY="your_gemini_api_key" kb-rag-sync main.py
```

Exits with code `0` on success and logs `added`, `updated`, `skipped`, `files_embedded`, and `chunks_embedded`.

## 5. Daily Job Logs

Scheduled daily at `02:00 UTC` via [`.github/workflows/daily_sync.yml`](.github/workflows/daily_sync.yml) running the Docker image with repository secret `GEMINI_API_KEY` and uploading `last_run.log` as an artifact.

- **Latest workflow runs:** [Daily Knowledge-Base Sync (GitHub Actions)](https://github.com/duc19092005/WebCrawer/actions/workflows/daily_sync.yml)

## 6. Assistant Screenshot

![Assistant answering sample question with citations](docs/screenshot.png)
