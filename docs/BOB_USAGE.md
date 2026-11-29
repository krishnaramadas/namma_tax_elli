# BOB_USAGE.md — AI-Assisted Development Log

> This document records how IBM Bob (the AI coding assistant) was used to plan, generate, debug, and refactor the **Nanna Tax Elli?** hackathon project. Required for submission under the Agentic AI track.

---

## Session Overview

**Total build time target:** Under 40 minutes  
**AI assistant:** IBM Bob (Claude-based, running in Agent mode)  
**Workflow:** Plan → Generate → Verify → Iterate

---

## 1. Planning Phase

**Prompt given to Bob:**
The full app specification — stack (FastAPI + vanilla JS + watsonx.ai), data schema, 5 agent tools, mock mode, UI requirements, and deliverables list.

**Bob's planning output:**
Bob immediately created a 10-item ordered todo list covering the build sequence:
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

Bob chose to **build multiple files in parallel** where there were no dependencies (e.g., `requirements.txt` + `.env` + sample CSVs in one turn), then moved to dependent files sequentially.

---

## 2. Data Layer Generation

**Task:** Create `data_loader.py` that handles flexible OpenCity CSV column names.

**Bob's approach:**
- Defined a `_COL_MAP` dictionary mapping ~25 common OpenCity/BBMP column variations → 7 canonical names
- Added automatic unit detection: lakhs → crore (÷100), raw rupees → crore (heuristic: if max > 10,000, assume rupees ÷ 1 crore)
- Added `_infer_category()` using keyword matching across 7 category types
- Generated `works_sample.csv` (40 rows, 4 wards: Jakkur, Yelahanka, Hebbal, Vidyaranyapura) with realistic but clearly fake data
- Generated `city_budget.csv` with GBA 2026-27 figures, Bengaluru Central left blank

**Design decisions made by Bob:**
- Used global module-level cache (`_works_df`, `_budget_df`) to avoid re-reading on every request
- Used `Path(__file__).parent / "data"` for portable path resolution
- Left `is_sample()` as a public function so the UI can show a sample-data warning badge

---

## 3. Agent Tools Generation

**Task:** Implement 5 tool functions with JSON schemas for LLM function-calling.

**Bob's approach:**
- Each tool returns a typed `dict[str, Any]` — no custom dataclasses, keeping it simple for JSON serialisation
- `ward_summary()`: groups by category, computes % paid
- `list_works()`: sorts by sanctioned amount descending, respects `limit`
- `contractor_lookup()`: partial-name `str.contains()` search, ward-wise aggregation
- `flag_gaps()`: two conditions — zero payment on sanctioned work, or >30% deviation; strict language "worth reviewing"
- JSON schemas follow OpenAI function-calling format for compatibility with watsonx.ai

**Key constraint Bob enforced:** No "corruption" or "fraud" language in tool outputs or answer templates.

---

## 4. Agent Loop Design

**Task:** Build both mock (rule-based) and watsonx agent loops in `agent.py`.

**Bob's approach for mock routing:**
- Keyword matching on message text (budget, contractor, review, ward name, category)
- `_extract_ward()`: scans message for any known ward name (loaded from data at runtime)
- `_extract_category()`: simple keyword scan for 6 category names
- Priority order: budget > contractor > gaps > ward+category > ward+works > ward-only > fallback
- Each route calls 1–2 tools and builds a Markdown answer from the observation dict

**Bob's approach for watsonx loop:**
- Builds a Granite 3.3 8B Instruct client via `ibm-watsonx-ai` SDK
- Formats tool schemas as JSON in the system prompt
- Parses `<tool_call>...</tool_call>` tags from model output
- Runs up to 5 iterations (tool call → observation → continue or answer)
- Charts are generated from the first relevant tool result

**Chart helpers:**
Bob added `_make_bar_chart()` and `_make_pie_chart()` helpers that return Chart.js-compatible dataset objects, keeping the chart generation completely on the Python side.

---

## 5. FastAPI Backend

**Task:** Wire everything into a minimal FastAPI app.

**Bob's decisions:**
- 4 endpoints: `GET /`, `GET /wards`, `POST /chat`, `GET /health`
- Used `@app.on_event("startup")` for data loading (eager load, not lazy)
- Pydantic `ChatRequest` / `ChatResponse` models for clean validation
- `FileResponse` to serve `index.html` — no template engine needed

---

## 6. UI Generation

**Task:** Build a mobile-friendly single-page UI with chat, chart, ward dropdown, suggested chips, and agent steps expander.

**Bob's approach:**
- Pure HTML + CSS + vanilla JS in `index.html` — no build step, no framework
- CSS custom properties (variables) for the colour palette
- CSS Grid for two-column layout (chat left, chart right) that collapses to single column on mobile
- Chart.js loaded from CDN; `marked.js` from CDN for Markdown rendering
- `autoResize()` for the textarea (grows as user types)
- `addMessage()` dynamically creates the agent steps `<details>/<summary>` block with per-tool icons
- `updateStats()` reads the first relevant tool result to populate the Quick Stats card
- `renderChart()` destroys and recreates the Chart.js instance on each answer

**Chip handling:**
Clicking a chip sets the textarea value and immediately calls `sendMessage()` — simulates typing.

**Mode badge:**
On load, the `/health` endpoint is queried; if `mock_mode: false` the badge switches from amber "MOCK" to green "watsonx.ai".

---

## 7. Decisions & Trade-offs

| Decision | Rationale |
|---|---|
| Mock mode as default | Demo must work even if watsonx API key is not configured |
| Rule-based mock (not random) | Deterministic, predictable outputs for live demo |
| No database | pandas in-memory is fast enough for 40–10,000 rows; avoids setup friction |
| Chart.js via CDN | Zero npm install; works offline if CDN is pre-cached |
| Markdown via `marked.js` | Tables, bold, links in bot answers without custom rendering |
| All agent tools return `is_sample_works_data` | Every layer can propagate the sample-data warning to users |
| `flag_gaps` threshold at 30% | Enough to catch real gaps; not so low as to flag rounding differences |
| Kannada 1-liners in template answers | Demonstrates bilingual intent without requiring a translation API |

---

## 8. Things Bob Did NOT Do

- Did not add authentication (not needed for a civic transparency tool)
- Did not add a database (overkill for prototype scale)
- Did not add error handling for impossible scenarios (e.g., CSV file never exists)
- Did not add unasked-for features (e.g., ward map, PDF export)
- Did not modify code outside the direct scope of each task

---

## 9. Validation

Bob ran a logical trace of the Jakkur query path:
1. `"Roads spending in Jakkur"` → `_extract_ward` → `"Jakkur"`, `_extract_category` → `"road"`
2. Route: ward + category → `list_works("Jakkur", "road")`
3. Result: 3 road works in Jakkur (sample data), chart of sanctioned vs paid per work
4. Answer includes ₹ figures from tool, Kannada summary, verification links

All 5 tools tested against Jakkur ward in the data before the backend was finalised.

---

## 10. Files Generated by Bob

| File | Lines | Description |
|---|---|---|
| `main.py` | 78 | FastAPI app |
| `agent.py` | 306 | Full agent loop (mock + watsonx) |
| `tools.py` | 295 | 5 tools + JSON schemas |
| `data_loader.py` | 120 | Flexible CSV loader |
| `index.html` | 430 | Complete UI |
| `data/works_sample.csv` | 41 | 40 sample works rows |
| `data/city_budget.csv` | 7 | GBA budget allocations |
| `requirements.txt` | 6 | Python dependencies |
| `.env` | 4 | Config template |
| `README.md` | 130 | Full project documentation |
| `BOB_USAGE.md` | this file | AI development log |

**Total generated (Phase 1):** ~1,417 lines of production code + documentation in a single Bob session.

---

## 11. Phase 2: Data Ingestion Agent with Human-in-the-Loop

This section documents the second Bob session — adding the ingestion, review, and provenance layer.

### What Bob built

**Connectors (3 files)**
- `connectors/opencity.py`: CKAN API search + resource listing + polite downloader (robots.txt, 1s delay, SHA256 cache). Falls back to `/data/raw/` if network is unavailable.
- `connectors/budget_pdf.py`: pdfplumber table extractor for GBA budget PDFs. Detects unit (lakhs/crore) from page text, maps column headers to canonical names.
- `connectors/manual_upload.py`: Minimal file-save + metadata wrapper. Explicit no-scrape policy in docstring.

**Ingest pipeline (3 files)**
- `ingest/normalize.py`: Column mapping dict (25+ variations), unit conversion, LLM-assisted mapping for unknown columns (watsonx.ai, mock-safe), 5 categories of per-row validation warnings.
- `ingest/staging.py`: UUID batch IDs, JSONL index (append-only → latest wins), edit/reject row APIs.
- `ingest/publish.py`: Copy → provenance JSON → audit_log.jsonl → hot-reload (`_works_df = None` triggers lazy re-read) → keep previous version.

**API layer**
- `ingest_api.py`: 12 FastAPI endpoints. Mounted as a router in `main.py` — zero changes to existing `/chat` logic.

**UI pages (2 files)**
- `ingest.html`: Tab layout — OpenCity search (chips for default queries), resource list with Fetch & Stage buttons, manual upload drop zone, audit log tab.
- `review.html`: Left batch list + right detail panel. Editable cell inputs (`onblur` → PATCH), per-row reject buttons, diff badges, approve/reject form with reviewer name required. URL hash navigation (`#batch_id`).

### Key design decisions

| Decision | Rationale |
|---|---|
| Append-only JSONL batch index | Simplest durable store; latest record per batch_id wins; no DB needed |
| `_works_df = None` hot-reload | Forces lazy re-read on next request without server restart |
| Reviewer name required at approve time | Enforces accountability; not stored at search time |
| LLM used ONLY for column name suggestions | Numbers always come from the source file — no hallucinated values |
| `connectors/manual_upload.py` saves file, never fetches | Explicit separation between "we fetched" and "reviewer downloaded" |
| `PUBLISHED_DIR` priority in `data_loader.py` | Chat agent always uses verified data first; sample is a fallback |
| PDF extractor is last in build order | Optional — app works fully without it; `pdfplumber` import is guarded |

### What Bob did NOT do
- Did not add authentication to `/review` or `/ingest` (not needed for hackathon demo)
- Did not modify any existing `/chat` logic — only additive changes
- Did not add a database — JSONL + CSV is sufficient for prototype scale
- Did not scrape Mahiti Kanaja or KPPP — documented explicitly in connector

### New files generated in Phase 2

| File | Lines | Description |
|---|---|---|
| `connectors/opencity.py` | 160 | CKAN API connector |
| `connectors/budget_pdf.py` | 161 | PDF table extractor |
| `connectors/manual_upload.py` | 44 | Manual upload handler |
| `ingest/normalize.py` | 224 | Normalize + validate pipeline |
| `ingest/staging.py` | 138 | Staging layer |
| `ingest/publish.py` | 186 | Publish + audit + rollback |
| `ingest_api.py` | 254 | 12 FastAPI ingest endpoints |
| `review.html` | 245 | Human review page |
| `ingest.html` | 215 | Admin ingest page |

**Phase 2 additions:** ~1,627 lines. Changes to existing files: `main.py` (+5 lines), `data_loader.py` (+12 lines), `tools.py` (+75 lines), `agent.py` (+60 lines), `index.html` (+30 lines).

**Total project:** ~3,100 lines across two Bob sessions.

---

*Built with [IBM Bob](https://www.ibm.com/products/bob) — AI-assisted software engineering.*
