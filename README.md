# Nanna Tax Elli? 🏙️ — Where Does Bengaluru's Money Go?

> **Hackathon Prototype · Agentic AI Track**

A civic transparency chat agent that helps Bengaluru citizens understand how their tax money is allocated and actually spent — at both city (GBA corporation) level and ward level.

---

## The Problem

Bengaluru's ₹20,216 crore Greater Bengaluru Authority budget is public, but inaccessible. Ward-level works data from BBMP runs to thousands of rows in spreadsheets. Citizens cannot easily answer: *"What was built in my ward? Was it paid? Who got the contract?"*

## The Solution

A conversational agent backed by real civic data. Users ask in plain English; the agent picks the right tools, queries data, and answers with numbers, tables, and charts — not hallucinations.

---

## Architecture

```
Browser (index.html)
  │  Vanilla JS + Chart.js
  │
  ▼
FastAPI (main.py)
  │  POST /chat  →  run_agent(message, ward)
  │
  ▼
Agent Loop (agent.py)
  │
  ├─ MOCK_MODE=true  →  Rule-based tool router  →  Templated Markdown answer
  │
  └─ MOCK_MODE=false →  IBM watsonx.ai Granite 3.3 8B Instruct
                         Function-calling loop (up to 5 iterations)
                         → LLM picks tool → run → LLM writes answer
  │
  ▼
Tools (tools.py)                   Data — PUBLISHED ONLY (data_loader.py)
  ├─ city_budget_overview()          /data/published/works.csv  ← hot-reload on approve
  ├─ ward_summary(ward)              /data/published/city_budget.csv
  ├─ list_works(ward, category)      /data/works_sample.csv      (fallback)
  ├─ contractor_lookup(name)
  ├─ flag_gaps(ward)
  └─ data_freshness()   ← shows provenance + reviewer for each dataset


DATA INGESTION PIPELINE (Human-in-the-loop)
============================================

External sources                Connectors                 Staging
─────────────────────────       ──────────────────         ─────────────────────────────────
OpenCity CKAN API         ───►  connectors/opencity.py  ─► /data/staging/<batch_id>/data.csv
Manual CSV/XLSX/PDF       ───►  connectors/manual_upload.py     + meta.json
GBA Budget PDF            ───►  connectors/budget_pdf.py         (pdfplumber table extractor)
                                      │
                                      ▼
                               ingest/normalize.py
                               • column mapping (LLM assists — numbers from source only)
                               • unit conversion (lakhs → crore)
                               • per-row warnings (missing ward, negative, duplicates)
                                      │
                                      ▼
                          /review  ←─ Human reviewer
                          • Batch info + checksum
                          • Edit cells, reject rows
                          • Side-by-side diff vs published
                          • "Approve & Publish" requires reviewer name
                                      │
                                      ▼
                          ingest/publish.py
                          • Copy to /data/published/
                          • Write provenance JSON
                          • Write audit_log.jsonl
                          • Hot-reload agent data (no restart)
                          • Keep prev version for rollback
                                      │
                                      ▼
                          Chat agent reads /data/published/ ONLY
                          Every answer shows:
                          "Source: X, fetched <date>, ✅ verified by <reviewer>"
```

---

## How to Run

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure `.env`

```bash
# Already present — edit as needed:
WATSONX_APIKEY=your_api_key_here
WATSONX_URL=https://us-south.ml.cloud.ibm.com
WATSONX_PROJECT_ID=your_project_id_here
MOCK_MODE=true        # Set false to use watsonx.ai
```

### 3. (Optional) Add real data

Drop `works.csv` from [OpenCity Bengaluru](https://opencity.in/bengaluru) into `/data/`.
The loader auto-maps common column names from BBMP exports.
Without it, the app uses `works_sample.csv` (40 fake rows, clearly labelled **SAMPLE**).

### 4. Start the server

```bash
uvicorn main:app --reload
```

Open **http://localhost:8000** in your browser.

---

## Agent Tools

| Tool | What it does |
|---|---|
| `city_budget_overview()` | GBA 2026-27 corporation totals + East revenue breakdown |
| `ward_summary(ward)` | Sanctioned vs paid, % utilisation, category breakdown |
| `list_works(ward, category, limit)` | Individual works/projects, filtered by category |
| `contractor_lookup(name)` | All works by a contractor, ward-wise totals |
| `flag_gaps(ward)` | Works where paid deviates >30% from sanctioned — labelled "worth reviewing" |
| `data_freshness()` | Which datasets are loaded, when fetched, verified by whom |

The agent calls 1–3 tools per query, shows the **🔧 Agent steps** trail in the UI, and generates a matching bar/pie chart. Every answer from published data shows a provenance citation with source name, fetch date, and reviewer.

---

## Data Ingestion (Human-in-the-Loop)

### Pages
- **`/ingest`** — Admin page: search OpenCity CKAN, pick resources, download & stage. Or upload a manual export from Mahiti Kanaja / KPPP.
- **`/review`** — Human review page: view batch details, edit cells, reject rows, approve & publish with your name.

### Demo path (for the video)
1. Open `/ingest` → search "ward works bill payments" → pick a CSV → "Fetch & Stage"
2. Open `/review` → select the batch → review warnings, edit one row → enter reviewer name → "Approve & Publish"
3. Chat agent immediately uses the published data — answer shows "✅ human-verified by [name]"

### Connectors

| Connector | Source | Method |
|---|---|---|
| `connectors/opencity.py` | data.opencity.in CKAN | API — polite, 1s delay, robots.txt |
| `connectors/budget_pdf.py` | GBA budget PDFs | pdfplumber table extraction |
| `connectors/manual_upload.py` | Mahiti Kanaja, KPPP exports | Reviewer uploads downloaded file — no scraping |

### Validation warnings per row
- Missing ward name
- Negative amounts
- Paid > sanctioned by >30%
- Duplicate rows
- Unit mismatch

---

## Data Sources

| Source | What |
|---|---|
| [OpenCity Bengaluru](https://opencity.in/bengaluru) | Ward-wise works & bill payments (BBMP era) |
| GBA Budget Books 2026-27 | Corporation-level allocations, revenue breakdown |
| [Mahiti Kanaja](https://mahitikanaja.karnataka.gov.in) | Official Karnataka government data portal |
| [KPPP Karnataka](https://kppp.karnataka.gov.in) | Public procurement / tender portal |

**Important:** Ward-level data reflects BBMP-era boundaries and may not align exactly with the new five Greater Bengaluru Authority corporation wards.

---

## Demo Queries

- *"How is Bengaluru's ₹20,216 Cr budget split?"*
- *"Roads spending in Jakkur"*
- *"Sanctioned vs paid in Hebbal"*
- *"Which works in Jakkur need review?"*
- *"Who are the top contractors?"*
- *"Show me drain works in Yelahanka"*

---

## Responsible Use

- Results say **"worth reviewing"** — never "corruption" or "fraud"
- Every answer links to official portals for verification
- Sample data is clearly watermarked in the UI
- No PII is collected or stored

---

## Scale Plan (Post-Hackathon)

| Capability | How |
|---|---|
| All 5 corporations | Load all five GBA corporation budget books; create corporation-level tool |
| All Bengaluru wards (~225) | Full OpenCity dataset + BBMP ward shapefiles for map view |
| KPPP tender matching | API/scrape KPPP to match works with published tenders; flag works with no tender |
| Kannada voice input | Web Speech API (browser) + Indic STT for voice queries in Kannada |
| Real-time updates | Nightly ETL from OpenCity + BBMP open data portal |
| Citizen alerts | Subscribe to ward; email/SMS when new works are sanctioned or gaps found |
| LLM grounding | RAG over full budget PDFs using watsonx.ai embeddings |

---

## Project Structure

```
nanna-tax-elli/
├── main.py           FastAPI app + endpoints
├── agent.py          Agentic loop (mock + watsonx)
├── tools.py          5 agent tools + JSON schemas
├── data_loader.py    Flexible CSV loader, column normalisation
├── index.html        Single-page UI (vanilla JS + Chart.js)
├── requirements.txt
├── .env              Credentials (not committed)
├── README.md
├── BOB_USAGE.md      AI-assisted development log
└── data/
    ├── works_sample.csv   40 fake rows across 4 wards
    └── city_budget.csv    GBA 2026-27 corporation allocations
```
