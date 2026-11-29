# Nanna Tax Elli? 🏙️ — Where Does Bengaluru's Money Go?

A civic transparency chat agent that helps Bengaluru citizens understand how their tax money is allocated and spent — across all five Greater Bengaluru Authority (GBA) corporations and BBMP/GBA ward-level work orders.

---

## Architecture

```
Browser (static/index.html)
  │  Vanilla JS + Chart.js
  ▼
FastAPI (main.py)
  │  POST /chat  →  run_agent(message, ward)
  ▼
Agent Loop (agent.py)
  ├─ MOCK_MODE=false → OpenAI GPT (gpt-4o-mini) native function-calling
  │                    + code-level number post-check & off-topic refusal
  └─ MOCK_MODE=true  → Rule-based router (tests/offline demo only; shows red banner)
  ▼
Tools (tools.py)                   Published Data ONLY (data_loader.py)
  ├─ city_budget_overview()          data/published/city_budget.csv
  ├─ ward_summary(ward)              data/published/works.csv (regime-aware)
  ├─ list_works(ward, category)      data/published/revenue.csv
  ├─ contractor_lookup(name)
  ├─ flag_gaps(ward)
  └─ data_freshness()                reads .provenance.json + audit_log.jsonl
```

### Key Safeguards
- **Published-only data**: `data_loader.py` reads **exclusively** from `data/published/` (human-verified via `/ingest` → `/review`). No silent fallback to sample or AI-generated data.
- **Explicit ward regimes**: `BBMP-198`, `BBMP-225`, `BBMP-243`, and `GBA-COMMON` are never silently merged; old BBMP ward boundaries are labelled explicitly.
- **Number grounding post-check**: Every number / ₹ figure in the LLM's final answer is verified against that turn's tool outputs; ungrounded answers regenerate once, then fall back to a deterministic tool template.
- **Admin auth**: `/ingest` and `/review` are protected by HTTP Basic Auth (`ADMIN_USER` / `ADMIN_PASSWORD`).

---

## Quick Start

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure `.env`
Copy `.env.example` to `.env` and fill in your credentials:
```bash
cp .env.example .env
```
Required keys:
- `OPENAI_API_KEY` — OpenAI API key
- `OPENAI_MODEL` — e.g. `gpt-4o-mini`
- `MOCK_MODE` — `false` for live OpenAI mode (`true` shows a red `DEMO MODE` banner)
- `ADMIN_USER` / `ADMIN_PASSWORD` — HTTP Basic Auth for `/ingest` and `/review`

### 3. Publish verified data
Place downloaded OpenCity BBMP work-order CSVs and GBA 2026-27 budget files in `budget/` (gitignored) and run:
```bash
python -m ingest.publish_local_real_data
```
Or upload CSVs/PDFs interactively via **`http://localhost:8000/ingest`** and approve at **`http://localhost:8000/review`**.

### 4. Start the server
```bash
uvicorn main:app --reload --port 8000
```
Open **http://localhost:8000** in your browser.

---

## Running Tests

```bash
python -m pytest tests/ -v -s
```
Includes:
- Published-only `data_loader` tests & ward-regime separation tests
- All 6 tool unit tests
- Guardrail tests (number post-check, OpenAI fallback, OpenCity 403/429 exponential backoff, Basic Auth)
- Independent `csv.DictReader` reconciliation against OpenCity's FY 2024-25 total (`₹7,528 Cr`) and all 5 GBA 2026-27 corporation budgets (`₹20,216.43 Cr`)

---

## Project Structure

```
nanna-tax-elli/
├── main.py                  FastAPI app, /chat, /wards, /health, /provenance
├── agent.py                 OpenAI function-calling loop + number post-check
├── tools.py                 6 grounded civic-data tools + OpenAI schemas
├── data_loader.py           Published-only loader + ward regime helpers
├── ingest_api.py            HTTP Basic Auth protected /ingest & /review endpoints
├── connectors/
│   ├── opencity.py          CKAN API client (User-Agent + 403/429 backoff)
│   ├── budget_pdf.py        pdfplumber table extractor for GBA budget PDFs
│   └── manual_upload.py     Manual CSV/XLSX/PDF upload handler
├── ingest/
│   ├── normalize.py         Column mapping, unit conversion, row warnings
│   ├── staging.py           UUID batch staging + JSONL index
│   ├── publish.py           Approve, provenance JSON, audit log, rollback
│   └── publish_local_real_data.py  Batch publisher for local budget/ folder
├── static/
│   ├── index.html           Citizen chat UI (Chart.js + marked.js)
│   ├── ingest.html          Admin data ingestion UI
│   └── review.html          Human-in-the-loop review UI
├── tests/                   Pytest suite + independent reconciliation
├── data/
│   └── city_budget.csv      GBA 2026-27 5-corporation allocations
├── docs/                    Hackathon docs & presentation
├── archive/                 Quarantined AI-generated prototype data (unused)
├── .env.example             Environment variable template
├── .gitignore
└── requirements.txt
```
