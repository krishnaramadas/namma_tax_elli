# Problem & Solution — Nanna Tax Elli?
### Hackathon Submission · Agentic AI Track

---

## The Problem

Bengaluru's city budget is public — but completely inaccessible to ordinary citizens.

The Greater Bengaluru Authority (GBA) manages a **₹20,216 crore budget** across five corporations and hundreds of wards. BBMP ward-level works data — covering thousands of sanctioned projects, bill payments, and contractor assignments — is technically available on government portals. But in practice:

- It lives in **dense spreadsheets** with inconsistent column names and mixed units (lakhs vs crore)
- There is **no plain-language interface** — a citizen cannot ask "What was built in my ward?"
- It is **impossible to audit** without downloading, cleaning, and cross-referencing multiple CSVs
- There is **no provenance** — a dataset you download has no indication of when it was fetched or whether it has been verified

The result: civic transparency exists on paper, but not in practice. Citizens pay taxes and cannot answer the most basic question — *"Nanna Tax Elli?"* — Where is my tax?

---

## Who Is Affected

- **Citizens** who want to know what infrastructure was built or repaired in their ward
- **Journalists and civic groups** who want to identify anomalies in payment vs sanctioned amounts
- **Ward councillors and local government staff** who need a fast way to answer constituent queries
- **Civic data organisations** (OpenCity, Mahiti Kanaja) whose open data goes underused because the barrier to access is too high

---

## The Solution

**Nanna Tax Elli?** is a conversational AI agent that makes Bengaluru's civic financial data queryable in plain English.

### How It Works

A citizen visits the web app and types (or clicks a suggested query):

> *"What roads were built in Jakkur?"*
> *"How much was sanctioned vs paid in Hebbal?"*
> *"Which contractors have the most work in Yelahanka?"*
> *"Which works in my ward need a closer look?"*

The agent — powered by **IBM watsonx.ai Granite 3.3 8B Instruct** — interprets the question, calls one or more structured data tools, and returns a clear answer with:
- ₹ figures from the actual data (never hallucinated)
- A bar or pie chart for visual context
- A provenance citation: *"Source: OpenCity, fetched 2024-11-20, ✅ verified by [reviewer name]"*
- A Kannada summary line, recognising the language of the community

### What Makes It Different

| Traditional civic portal | Nanna Tax Elli? |
|---|---|
| Download a CSV, open in Excel | Ask in plain English |
| No context — raw numbers only | Contextualised answers with charts |
| No data freshness indicator | Every answer shows source + reviewer |
| No anomaly detection | `flag_gaps` highlights works worth reviewing |
| English-only | Bilingual (English + ಕನ್ನಡ summary) |

### The Human-in-the-Loop Ingestion Pipeline

The agent only ever answers from **verified, published data**. A separate admin interface allows civic data stewards to:

1. Search and fetch datasets from OpenCity (CKAN API) or upload BBMP/KPPP exports
2. Review each batch — edit cells, reject rows, see warnings (missing ward, negative amounts, duplicate rows)
3. Approve with their name — which is then shown in every chat answer that uses that dataset

This means citizens always know *who* verified the data they are reading — a first for civic data transparency in this space.

### Responsible AI Design

- The `flag_gaps` tool flags anomalies as **"worth reviewing"** — it never accuses anyone of fraud or corruption
- The LLM is used only to interpret questions and suggest column mappings — **all numbers come directly from source files**
- Sample data is clearly watermarked in the UI so citizens know when they are looking at demo data
- No personally identifiable information is collected or stored

---

## Impact

A working prototype that demonstrates:

1. **Accessibility**: Any citizen can query ₹20,000+ crore of civic data without downloading a single spreadsheet
2. **Accountability**: Every answer is traceable to a named human reviewer and a source URL
3. **Anomaly awareness**: The `flag_gaps` tool surfaces payment discrepancies at ward level, giving citizens and journalists a starting point for deeper investigation
4. **Scalability**: The ingestion pipeline is designed to handle all 5 GBA corporations and all ~225 Bengaluru wards with real OpenCity data

---

## Technical Stack

- **Backend**: Python / FastAPI
- **AI**: IBM watsonx.ai — Granite 3.3 8B Instruct (function-calling mode)
- **Data**: OpenCity CKAN API · GBA Budget PDFs (pdfplumber) · BBMP ward works CSVs
- **Frontend**: Vanilla JS + Chart.js (zero build step — runs anywhere)
- **Ingestion**: Human-in-the-loop pipeline with provenance JSON + audit log

---

*Built with IBM Bob — AI-assisted software engineering.*
