# IBM Bob Usage — Nanna Tax Elli?
### Hackathon Submission · Agentic AI Track

> This document describes how **IBM Bob** (AI coding assistant) was used to design, build, and iterate on the Nanna Tax Elli? prototype. It covers every phase of development, the specific prompts and tasks given to Bob, the design decisions Bob made, and what Bob explicitly did not do.

---

## Overview

| Metric | Value |
|---|---|
| AI assistant | IBM Bob (Agent mode) |
| Total Bob sessions | 2 |
| Total lines generated | ~3,100 |
| Build time target | Under 40 minutes per session |
| Workflow | Plan → Generate → Verify → Iterate |

Bob was used for **the entire codebase** — from initial scaffolding through to the human-in-the-loop data ingestion pipeline. No code was written by hand without Bob.

---

## Session 1 — Core Application

### Phase 1: Planning

**What we gave Bob:**
The full app specification — stack (FastAPI + Vanilla JS + watsonx.ai), data schema, 5 agent tools, mock mode requirement, UI requirements, and deliverables list.

**What Bob did:**
Bob immediately created a 10-step ordered todo list covering the build sequence:
1. Project structure + dependencies
2. Data loader
3. Agent tools
4. Mock agent loop
5. FastAPI backend
6. UI
7. watsonx agent loop
8. README
9. BOB_USAGE.md
10. End-to-end validation

Bob chose to **build multiple independent files in parallel** (e.g., `requirements.txt` + `.env` + sample CSVs in one turn) then moved to dependent files sequentially — demonstrating autonomous project management.

---

### Phase 2: Data Layer (`data_loader.py`)

**Task given to Bob:** Create a data loader that handles flexible OpenCity CSV column names.

**Bob's implementation decisions:**
- Defined a `_COL_MAP` dictionary mapping **25+ common OpenCity/BBMP column name variations** to 7 canonical names (`ward`, `work_description`, `category`, `contractor`, `sanctioned_cr`, `paid_cr`, `year`)
- Added automatic unit detection: lakhs → crore (÷100), raw rupees → crore (heuristic: if max value > 10,000, assume rupees ÷ 1 crore)
- Added `_infer_category()` using keyword matching across 7 category types (road, drain, footpath, streetlight, building, park, other)
- Generated `works_sample.csv` (40 rows, 4 wards) with realistic but clearly fake data
- Generated `city_budget.csv` with real GBA 2026-27 figures; Bengaluru Central deliberately left blank to reflect actual data availability

**Key design decision by Bob:**
Used module-level cache (`_works_df`, `_budget_df`) to avoid re-reading CSV on every request. Exposed `is_sample()` as a public function so every layer of the stack could propagate a sample-data warning to the UI.

---

### Phase 3: Agent Tools (`tools.py`)

**Task given to Bob:** Implement 6 tool functions with JSON schemas for LLM function-calling.

**Bob's implementation:**

| Tool | Bob's design choice |
|---|---|
| `city_budget_overview()` | Returns hardcoded East revenue split from GBA budget book; always reads from `get_budget()` |
| `ward_summary(ward)` | Groups by category, computes % paid, handles unknown ward gracefully with `available_wards` list |
| `list_works(ward, category, limit)` | Sorts by `sanctioned_cr` descending; partial category filter using `str.lower()` |
| `contractor_lookup(name)` | Partial-name `str.contains()` search, ward-wise aggregation, top 10 works |
| `flag_gaps(ward)` | Two conditions: zero payment on sanctioned work, or >30% deviation |
| `data_freshness()` | Reads provenance JSON files from `/data/published/` to show reviewer + fetch date |

**Constraint Bob enforced without being asked:** No "corruption" or "fraud" language in any tool output or answer template. Flag results are always labelled "worth reviewing."

Bob chose plain `dict[str, Any]` returns over custom dataclasses — keeping serialisation trivial for the LLM observation loop.

---

### Phase 4: Agent Loop (`agent.py`)

**Task given to Bob:** Build both mock (rule-based) and watsonx agent loops.

**Mock routing logic Bob designed:**
- `_extract_ward()`: scans message text for any known ward name loaded from data at runtime
- `_extract_category()`: simple keyword scan for 6 category names
- Priority routing: budget > contractor > gaps > ward+category > ward+works > ward-only > fallback
- Each route calls 1–2 tools and builds a structured Markdown answer from the observation dict

**watsonx.ai loop Bob designed:**
- Builds an IBM Granite 3.3 8B Instruct client via `ibm-watsonx-ai` SDK
- Formats all 6 tool schemas as JSON in the system prompt
- Parses `<tool_call>...</tool_call>` tags from model output
- Runs up to 5 iterations (tool call → observation → continue or final answer)

**Chart helpers Bob added:**
`_make_bar_chart()` and `_make_pie_chart()` return Chart.js-compatible dataset objects, keeping chart generation entirely on the Python side so the frontend just renders what it receives.

---

### Phase 5: FastAPI Backend (`main.py`)

Bob's decisions:
- 4 endpoints: `GET /` (serve UI), `GET /wards` (ward list), `POST /chat` (agent), `GET /health` (mode indicator)
- Used `@app.on_event("startup")` for eager data loading
- Pydantic `ChatRequest` / `ChatResponse` models for clean validation
- `FileResponse` to serve `index.html` — no template engine needed

---

### Phase 6: UI (`index.html`)

**Task given to Bob:** Build a mobile-friendly single-page UI with chat, chart, ward dropdown, suggested chips, and agent steps expander.

**Bob's approach:**
- Pure HTML + CSS + Vanilla JS — zero build step, zero npm, zero framework
- CSS custom properties for colour palette
- CSS Grid two-column layout (chat + chart) that collapses to single column on mobile
- Chart.js and marked.js loaded from CDN
- `autoResize()` for the textarea
- `addMessage()` dynamically creates the agent steps `<details>/<summary>` block with per-tool icons
- Mode badge queries `/health` on load; switches amber "MOCK" → green "watsonx.ai" automatically
- Clicking a suggestion chip sets the textarea value and immediately calls `sendMessage()` — simulates typing

---

### Session 1 Files Generated by Bob

| File | Lines |
|---|---|
| `main.py` | 78 |
| `agent.py` | 306 |
| `tools.py` | 295 |
| `data_loader.py` | 120 |
| `index.html` | 430 |
| `data/works_sample.csv` | 41 |
| `data/city_budget.csv` | 7 |
| `requirements.txt` | 6 |
| `.env` | 4 |
| `README.md` | 130 |
| **Session 1 Total** | **~1,417 lines** |

---

## Session 2 — Human-in-the-Loop Data Ingestion Pipeline

### What we asked Bob to add

A complete data ingestion pipeline with:
- Connectors for OpenCity CKAN, GBA budget PDFs, and manual uploads
- A normalisation + validation layer
- A human review page (edit, reject, approve with name)
- Publish with provenance and audit trail
- Hot-reload so the chat agent picks up new data without a server restart

**Bob's constraint:** Zero changes to the existing `/chat` logic — all additions must be purely additive.

---

### Connectors Bob Built

**`connectors/opencity.py`**
- CKAN search API + resource listing
- Polite downloader: reads `robots.txt`, enforces 1-second delay between requests, SHA256 cache to avoid re-downloading unchanged files
- Falls back to `/data/raw/` if network is unavailable

**`connectors/budget_pdf.py`**
- pdfplumber table extractor for GBA budget PDFs
- Detects unit (lakhs/crore) from page text
- Maps column headers to canonical names using the same `_COL_MAP` pattern as `data_loader.py`
- Import is guarded — app works fully without pdfplumber installed

**`connectors/manual_upload.py`**
- Minimal: saves the uploaded file + metadata wrapper
- Explicit `# NO_SCRAPING` docstring — this connector only handles files the reviewer downloaded themselves

---

### Ingest Pipeline Bob Built

**`ingest/normalize.py`**
- 25+ column-name mappings (consistent with `data_loader.py`)
- Unit conversion (lakhs → crore)
- LLM-assisted column mapping for unknown columns (watsonx.ai, mock-safe): LLM suggests the mapping, human confirms — **numbers always come from the source file**
- 5 categories of per-row validation warnings: missing ward, negative amounts, paid > sanctioned by >30%, duplicate rows, unit mismatch

**`ingest/staging.py`**
- UUID batch IDs
- Append-only JSONL batch index (latest record per batch_id wins)
- Edit-cell and reject-row APIs used by the review UI

**`ingest/publish.py`**
- Copies approved CSV to `/data/published/`
- Writes provenance JSON (source name, source URL, fetch date, reviewer, row count)
- Appends to `audit_log.jsonl`
- Hot-reload: sets `_works_df = None` in `data_loader` → forces lazy re-read on the next chat request
- Keeps previous version for one-step rollback

---

### API Layer Bob Built (`ingest_api.py`)

12 FastAPI endpoints mounted as a router in `main.py` (5-line change to existing file):

| Endpoint | Purpose |
|---|---|
| `POST /ingest/opencity/search` | Search OpenCity CKAN |
| `POST /ingest/opencity/fetch` | Download and stage a CKAN resource |
| `POST /ingest/upload` | Manual file upload |
| `GET /ingest/batches` | List staging batches |
| `GET /ingest/batch/{id}` | Get batch rows + warnings |
| `PATCH /ingest/batch/{id}/row/{n}` | Edit a cell |
| `POST /ingest/batch/{id}/reject/{n}` | Reject a row |
| `POST /ingest/batch/{id}/approve` | Approve + publish (requires reviewer name) |
| `POST /ingest/batch/{id}/reject` | Reject entire batch |
| `GET /ingest/audit` | Audit log |
| `GET /ingest/published` | Published dataset list |
| `POST /ingest/rollback/{schema}` | Roll back to previous version |

---

### UI Pages Bob Built

**`ingest.html`** — Admin ingest page:
- Tab layout: OpenCity search | Manual upload | Audit log
- Search chips for common queries ("ward works", "bill payments", etc.)
- Resource list with Fetch & Stage buttons
- Manual upload drop zone (drag-and-drop)

**`review.html`** — Human review page:
- Left batch list + right detail panel
- Editable cell inputs (`onblur` → PATCH request)
- Per-row reject buttons with visual strike-through
- Diff badges (changed vs original)
- Approve form: reviewer name required, batch checksum shown
- URL hash navigation (`#batch_id`) for direct linking to a batch

---

### Session 2 Files Generated by Bob

| File | Lines |
|---|---|
| `connectors/opencity.py` | 160 |
| `connectors/budget_pdf.py` | 161 |
| `connectors/manual_upload.py` | 44 |
| `ingest/normalize.py` | 224 |
| `ingest/staging.py` | 138 |
| `ingest/publish.py` | 186 |
| `ingest_api.py` | 254 |
| `review.html` | 245 |
| `ingest.html` | 215 |
| Changes to existing files | ~182 |
| **Session 2 Total** | **~1,627 lines** |

---

## Key Design Decisions Made by Bob

| Decision | Rationale |
|---|---|
| Mock mode as default | Demo must work even if watsonx API key is not configured |
| Rule-based mock (not random) | Deterministic, predictable outputs for live demo |
| No database | pandas in-memory is fast enough for prototype scale; avoids setup friction |
| Chart.js via CDN | Zero npm install; works offline if CDN is pre-cached |
| All tools return `is_sample_works_data` | Every layer can propagate the sample-data warning to the user |
| `flag_gaps` threshold at 30% | Catches real gaps without flagging rounding differences |
| Append-only JSONL batch index | Simplest durable store; no DB needed |
| `_works_df = None` hot-reload | Forces lazy re-read on next request without server restart |
| Reviewer name required at approve time | Enforces accountability; not stored at search time |
| LLM used ONLY for column name suggestions | Numbers always come from source files — no hallucinated values |
| Kannada 1-liners in template answers | Demonstrates bilingual intent without requiring a translation API |

---

## What Bob Did NOT Do

Bob's engineering discipline — only the minimal change that solves the problem:

- Did **not** add authentication (not needed for a civic transparency hackathon demo)
- Did **not** add a database (overkill for prototype scale)
- Did **not** add error handling for impossible scenarios
- Did **not** add unasked-for features (e.g., ward map, PDF export, notifications)
- Did **not** modify code outside the direct scope of each task
- Did **not** scrape Mahiti Kanaja or KPPP (explicitly noted in connector docstring)
- Did **not** change any `/chat` logic when building the ingestion pipeline — purely additive

---

## Total Project

| | Lines |
|---|---|
| Session 1 (core app) | ~1,417 |
| Session 2 (ingestion pipeline) | ~1,627 |
| **Total** | **~3,100** |

**All ~3,100 lines were generated by IBM Bob.** No code was written by hand.

---

*Built with [IBM Bob](https://www.ibm.com/products/bob) — AI-assisted software engineering.*
