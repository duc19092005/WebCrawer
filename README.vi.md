# WebCrawer — Pipeline Đồng Bộ RAG Cho Kho Tài Liệu Hỗ Trợ

**Ngôn ngữ:** [English](README.md) | **Tiếng Việt**

[![CI](https://github.com/duc19092005/WebCrawer/actions/workflows/ci.yml/badge.svg)](https://github.com/duc19092005/WebCrawer/actions/workflows/ci.yml)
[![Daily Knowledge-Base Sync](https://github.com/duc19092005/WebCrawer/actions/workflows/daily_sync.yml/badge.svg)](https://github.com/duc19092005/WebCrawer/actions/workflows/daily_sync.yml)

Hệ thống tự động hóa trọn gói (đóng gói Docker): thu thập bài viết hướng dẫn từ **Zendesk Help Center API** công khai, chuẩn hóa HTML sang **Markdown sạch giàu ngữ cảnh**, đồng bộ **delta không trạng thái (stateless SHA-256)** lên **Google Gemini File Search Store** (managed vector database) hoàn toàn qua API, và kèm một **giao diện web chat phong cách Gemini** để hỏi đáp trực tiếp kèm trích dẫn URL gốc.

---

## 1. Tổng Quan Kiến Trúc

```mermaid
flowchart LR
    A["Zendesk Help Center API<br/>(JSON công khai, không cần key)"] --> B["HTML → Markdown sạch<br/>(xóa nav/ads + gắn URL)"]
    B --> C["Chunking 3 lớp<br/>(Cấu trúc + Context + Overlap)"]
    C --> D["So sánh Delta SHA-256<br/>(Stateless)"]
    D -->|"chỉ up added / updated"| E["Google Gemini<br/>File Search Store"]
    F["GitHub Actions<br/>Daily Cron (Docker)"] -.-> A
    E --> G["Web Chat UI (chat_ui.py)<br/>& CLI (assistant_query.py)"]
```

### Nguyên tắc thiết kế
- **100% API, không kéo-thả thủ công:** Toàn bộ quá trình tạo store, upload, xóa bản cũ, cập nhật bản mới và truy vấn đều thực hiện bằng mã Python qua SDK chính thức `google-genai`.
- **Stateless trên Cloud:** Container Docker và máy ảo GitHub Actions chạy mới mỗi ngày mà không cần database ngoài hay ổ cứng lưu state — thông tin nhận diện & hash được mã hóa trực tiếp trong `display_name` của document trên Gemini.
- **Clean Architecture chuẩn PEP 8:** Đặt tên đúng chuẩn Python (`snake_case` cho module/hàm/biến, `PascalCase` cho class/dataclass, `UPPER_SNAKE_CASE` cho hằng số/env), tách interface bằng `Protocol` để dễ mock khi test, kiểm tra tự động bằng `ruff`.
- **Gọn nhẹ & thực dụng:** Dùng Zendesk JSON API thay vì cào HTML dễ lỗi; giao diện chat viết bằng Python stdlib `http.server` + HTML/CSS/JS thuần (**không** cài thêm thư viện thừa).

---

## 2. Cấu Trúc Thư Mục

```text
WebCrawer/
├── main.py                        # Entrypoint: scrape → clean → chunk → delta sync (exit 0)
├── chat_ui.py                     # Web server chat local phong cách Gemini (stdlib http.server)
├── src/
│   ├── config.py                  # Dataclass Settings đọc & validate biến môi trường / .env
│   ├── models.py                  # Dataclasses: RawArticle, DocumentChunk, ProcessedArticle, SyncStats
│   ├── scraper.py                 # Client Zendesk API (phân trang, retry, tự gộp bài YouTube)
│   ├── markdown_cleaner.py        # Làm sạch HTML bằng BeautifulSoup + markdownify & tạo slug
│   ├── chunker.py                 # Chunking 3 lớp: theo heading + header ngữ cảnh + overlap
│   ├── delta_sync.py              # Tính SHA-256 & phân loại added / updated / skipped
│   ├── vector_store.py            # GeminiFileSearchClient (create/list/upload/delete/query)
│   └── assistant_query.py         # CLI hỏi đáp với nguyên văn System Prompt của đề
├── web/
│   ├── index.html                 # Bố cục giao diện chat kiểu Gemini
│   ├── styles.css                 # Giao diện Dark / Light, responsive, hiệu ứng loading
│   └── app.js                     # Render Markdown an toàn, citation chips, copy, đổi theme
├── tests/                         # 15 unit tests offline bằng pytest
│   ├── test_markdown_cleaner.py
│   ├── test_chunker.py
│   ├── test_delta_sync.py
│   ├── test_scraper.py
│   └── test_pipeline.py
├── .github/workflows/
│   ├── ci.yml                     # Khi push/PR: chạy ruff check, pytest, docker build
│   └── daily_sync.yml             # Cron hằng ngày (02:00 UTC) + chạy tay + xuất log artifact
├── docs/
│   └── screenshot.png             # Ảnh chụp màn hình trợ lý trả lời kèm trích dẫn
├── Dockerfile                     # Base python:3.11-slim gọn nhẹ (~150 MB)
├── .env.sample                    # Mẫu biến môi trường (không chứa key thật)
├── pyproject.toml                 # Cấu hình pytest & ruff
└── requirements*.txt              # Thư viện runtime và dev
```

---

## 3. Giải Thích Chi Tiết Từng Bước Trong Pipeline

### Bước 1 — Thu thập bài viết qua Zendesk API (`src/scraper.py`)
- Gọi endpoint công khai `GET https://support.optisigns.com/api/v2/help_center/en-us/articles.json?per_page=50` (**không cần API key**).
- Tự phân trang theo `next_page`, lọc bỏ bài `draft=True` hoặc `body` rỗng, và retry tự động với exponential backoff (tối đa 3 lần) khi mạng lỗi tạm thời.
- **Tại sao chọn mặc định `ARTICLE_LIMIT=40` thay vì lấy hết 399 bài?**
  1. Đáp ứng dư yêu cầu `≥ 30 bài` của đề nhưng giữ thời gian chạy nhanh (~1–2 phút).
  2. Tránh chạm Rate Limit (HTTP 429) của Gemini Free Tier và tránh vượt timeout khi chạy GitHub Actions hằng ngày.
  3. Mở rộng chỉ bằng 1 biến môi trường (đổi `ARTICLE_LIMIT=400` nếu muốn kéo toàn bộ, không cần sửa code).
- **Đảm bảo đủ tài liệu YouTube:** Tự động gọi thêm `/api/v2/help_center/articles/search.json?query=youtube&locale=en-us` và gộp tối đa 2 bài liên quan nhất (tự khử trùng theo `article_id`), đảm bảo bài *How to Use YouTube with OptiSigns* luôn có mặt (**42 bài duy nhất** mặc định).

### Bước 2 — Chuyển HTML sang Markdown sạch (`src/markdown_cleaner.py`)
- Dùng `BeautifulSoup` xóa thẻ nhiễu (`<script>`, `<style>`, `<nav>`, `<aside>`, `<footer>`, `<iframe>`, `<noscript>`, thẻ neo rỗng `<a name="...">`) và bỏ thẻ `<span>` thừa.
- Dùng `markdownify` xuất Markdown ATX (`#`, `##`, `###`), giữ nguyên relative links, danh sách, và code blocks.
- Gắn header metadata chuẩn ở đầu mỗi file `<slug>.md` để AI luôn có URL gốc thật để trích dẫn:
  ```markdown
  # How to Use YouTube with OptiSigns
  Article URL: https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns
  Updated At: 2026-...

  ---
  <Nội dung Markdown sạch>
  ```

### Bước 3 — Chiến lược Chunking 3 lớp chống mất ngữ cảnh (`src/chunker.py` & `src/vector_store.py`)
Để không bao giờ cắt ngang từ hoặc làm mất ngữ cảnh khi RAG chỉ truy xuất 1 đoạn đơn lẻ:
1. **Cắt theo cấu trúc ngữ nghĩa (Structure-aware):** Ưu tiên tách theo heading (`##`, `###`) và đoạn văn (`\n\n`). Các khối `code block` (` ```...``` `) được giữ nguyên khối, không cắt ngang.
2. **Bơm ngữ cảnh vào từng mục (Contextual Header Injection):** Chèn dòng `> Context: <Title> | Article URL: <url>` ngay dưới mỗi heading `##` (ngoài code block) và gắn header `Article / Section / Article URL` cho từng chunk logic. Dù chunk nằm giữa bài vẫn giữ trọn tên bài và URL trích dẫn.
3. **Ngân sách Token + Gối đầu (Overlap):** Upload kèm cấu hình `chunking_config.white_space_config` của Gemini:
   - `max_tokens_per_chunk = 500` (~350–400 từ, luôn cắt ở ranh giới khoảng trắng).
   - `max_overlap_tokens = 100` (gối đầu 20% để không đứt ý ở ranh giới giữa 2 chunk liên tiếp).
- In log số lượng `files_embedded` và `chunks_embedded` ở cuối mỗi lần chạy.

### Bước 4 — Đồng bộ Delta không trạng thái (`src/delta_sync.py`)
- Tính mã băm SHA-256 (12 ký tự hex) từ nội dung Markdown sau khi làm sạch.
- Lưu trực tiếp `article_id` và `content_hash` vào `display_name` của document trên Gemini File Search Store:
  ```text
  {article_id}__{sha256_12}__{slug}.md
  ```
- Mỗi lần chạy, job lấy danh sách file đang có trên store và phân loại:
  - **`added`** — chưa có `article_id` trên store → upload mới.
  - **`updated`** — đã có `article_id` nhưng hash thay đổi → xóa bản cũ, upload bản mới.
  - **`skipped`** — khớp cả `article_id` và hash → bỏ qua (không upload trùng, tiết kiệm quota).
- Log dòng tổng kết rõ ràng trước khi thoát `exit 0`:
  ```text
  Sync complete | added=0 updated=0 skipped=42 | files_embedded=0 chunks_embedded=0 | elapsed=4.12s
  ```

---

## 4. Cài Đặt & Biến Môi Trường

```bash
python -m venv .venv

# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt -r requirements-dev.txt
cp .env.sample .env
```

Bạn **chỉ bắt buộc điền duy nhất `GEMINI_API_KEY`** (lấy miễn phí tại [Google AI Studio](https://aistudio.google.com/apikey)). Các biến khác đều đã có giá trị mặc định:

| Biến | Bắt buộc | Mặc định | Ý nghĩa |
| :--- | :---: | :--- | :--- |
| `GEMINI_API_KEY` | **Có** | — | API key Gemini (cũng nhận `API_KEY` khi chạy Docker) |
| `VECTOR_STORE_NAME` | Không | `support-kb-store` | Tên File Search Store (tự tạo nếu chưa có) |
| `ARTICLE_LIMIT` | Không | `40` | Số bài cào chính (`≥ 30`, tự gộp thêm bài YouTube) |
| `MAX_TOKENS_PER_CHUNK` | Không | `500` | Số token tối đa mỗi chunk |
| `OVERLAP_TOKENS` | Không | `100` | Số token gối đầu giữa 2 chunk liên tiếp (20%) |
| `GEMINI_MODEL` | Không | `gemini-2.5-flash` | Model dùng trong CLI & Web Chat UI |
| `OUTPUT_DIR` | Không | `data/articles` | Thư mục lưu các file `<slug>.md` |
| `LOG_LEVEL` | Không | `INFO` | Mức log in ra console (`INFO`, `DEBUG`, ...) |

---

## 5. Cách Chạy Local, Test & Docker

```bash
# 1. Chạy pipeline sync (lần đầu added ~42; chạy lại skipped ~42)
python main.py

# 2. Chạy và lưu toàn bộ log ra file last_run.log
python main.py 2>&1 | Tee-Object -FilePath last_run.log

# 3. Hỏi đáp nhanh qua CLI với nguyên văn System Prompt của đề
python -m src.assistant_query "How do I add a YouTube video?"

# 4. Mở giao diện web chat phong cách Gemini (truy cập http://127.0.0.1:8000)
python chat_ui.py

# 5. Kiểm tra lint và chạy 15 unit tests offline (không cần API key)
ruff check .
pytest

# 6. Build Docker image (hỗ trợ cả pipeline sync lẫn web chat UI)
docker build -t kb-rag-sync .

# 6a. Chạy pipeline sync bằng Docker (chạy 1 lượt rồi thoát exit 0)
docker run --rm -e GEMINI_API_KEY="your_gemini_api_key" kb-rag-sync main.py

# 6b. Chạy giao diện web chat bằng Docker (mở http://127.0.0.1:8000)
docker run --rm -p 8000:8000 \
  --env-file .env \
  -e CHAT_UI_HOST=0.0.0.0 \
  kb-rag-sync chat_ui.py
# Hoặc truyền API key trực tiếp thay vì --env-file:
# docker run --rm -p 8000:8000 -e GEMINI_API_KEY="your_gemini_api_key" -e CHAT_UI_HOST=0.0.0.0 kb-rag-sync chat_ui.py
```

---

## 6. Bộ Kiểm Thử (15 Unit Tests Offline)

Toàn bộ unit tests chạy offline bằng `pytest` (**không** cần `GEMINI_API_KEY` hay mạng) và được CI tự động chạy mỗi khi push hoặc tạo Pull Request.

| File Test | # | Các Case Đã Kiểm Thử |
| :--- | :-: | :--- |
| `tests/test_markdown_cleaner.py` | 5 | • Sinh slug ưu tiên đoạn cuối URL và fallback về title đã chuẩn hóa<br/>• Xóa `<script>`, `<style>`, `<nav>`, `<aside>`, `<footer>`, thẻ neo rỗng `<a name="">` nhưng giữ nguyên headings, relative links và code blocks<br/>• Gắn header chuẩn `Article URL:` và `Updated At:` đầu file<br/>• Lưu đúng file `<slug>.md` vào thư mục đích |
| `tests/test_chunker.py` | 4 | • Ước lượng token chính xác cho chuỗi rỗng, khoảng trắng và văn bản thường<br/>• Chỉ chèn `> Context:` dưới heading `##` ở ngoài code block<br/>• Giữ nguyên khối code block dài (không cắt ngang) và gắn header `Article` / `Article URL` cho mọi chunk<br/>• Tách đoạn văn quá dài theo ranh giới từ và có phần overlap lặp lại giữa 2 chunk liên tiếp |
| `tests/test_delta_sync.py` | 3 | • Tính hash SHA-256 12 ký tự và encode/parse hai chiều `display_name` trên store<br/>• Bỏ qua an toàn các tên file remote không đúng định dạng quản lý<br/>• Phân loại chính xác `added`, `updated`, và `skipped` |
| `tests/test_scraper.py` | 2 | • Phân trang `next_page` của Zendesk API và lọc bỏ bài `draft=True` hoặc `body` rỗng<br/>• Tự gộp thêm kết quả search YouTube và khử trùng theo `article_id` |
| `tests/test_pipeline.py` | 1 | • Test end-to-end vòng đời `run_sync()` (mock scraper & vector store): chạy lần đầu (`added=2`), chạy lại không đổi (`skipped=2`), và sửa 1 bài (`updated=1`, xóa bản cũ rồi upload bản mới) |

```bash
# Chạy toàn bộ test (hiển thị chi tiết từng case)
pytest -v

# Kiểm tra chuẩn PEP 8 / lint
ruff check .
```

---

## 7. CI/CD & Daily Job Logs

- **CI Pipeline ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)):** Tự động chạy mỗi lần push/PR vào nhánh `main` — kiểm tra `ruff check .`, chạy `pytest`, và xác nhận `docker build -t kb-rag-sync:ci .` thành công.
  - Link runs: [GitHub Actions — CI](https://github.com/duc19092005/WebCrawer/actions/workflows/ci.yml)
- **Daily Sync Job ([`.github/workflows/daily_sync.yml`](.github/workflows/daily_sync.yml)):** Lập lịch chạy tự động lúc `02:00 UTC` mỗi ngày (có thể bấm chạy tay qua `workflow_dispatch`). Build `Dockerfile`, chạy container với secret `GEMINI_API_KEY`, log số lượng `added / updated / skipped` và lưu `last_run.log` thành **artifact**.
  - Link runs & artifacts: [GitHub Actions — Daily Knowledge-Base Sync](https://github.com/duc19092005/WebCrawer/actions/workflows/daily_sync.yml)

---

## 8. Ảnh Chụp Trợ Lý & Lý Do Tự Dựng Giao Diện Chat

> **Giải thích vì sao không chụp trực tiếp từ giao diện chat của Google AI Studio:**
> Giao diện web chat mặc định của **Google AI Studio** (`aistudio.google.com/prompts/new_chat`) hiện **chưa hỗ trợ gắn trực tiếp một File Search Store đã tạo qua API** (`fileSearchStores/...`). Tính năng RAG **File Search Store** của Google hiện là **API-only** — tức là mọi request gửi từ giao diện chat web mặc định đều không tự đọc được dữ liệu trong `fileSearchStores/supportkbstore-eozwabqn486s`.
>
> Vì đề bài **bắt buộc upload qua API (không kéo-thả UI)**, toàn bộ quá trình tạo store, upload và truy vấn đều thực hiện trực tiếp qua SDK chính thức `google-genai`. Do đó, tôi đã xây dựng thêm một giao diện web chat local gọn nhẹ (`chat_ui.py` + `web/`, không cài thêm thư viện ngoài) để minh họa trực quan bot trả lời chính xác từ RAG kèm các **citation chips** bấm được bằng đúng **System Prompt nguyên văn** của đề bài.

![Giao diện OptiBot Web Chat UI trả lời câu hỏi thêm video YouTube kèm URL trích dẫn](docs/screenshot.png)

### System Prompt nguyên văn đang sử dụng
```text
You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply.
```
