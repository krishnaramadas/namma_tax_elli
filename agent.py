"""
agent.py — agentic loop with two modes:
  MOCK_MODE=true  → rule-based tool routing + templated answers (demo-safe)
  MOCK_MODE=false → OpenAI GPT (gpt-4o-mini by default) function-calling loop
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

from tools import call_tool, SCHEMAS, TOOLS

MOCK_MODE = os.getenv("MOCK_MODE", "true").lower() in ("1", "true", "yes")

FOOTER = (
    "\n\n---\n"
    "🔍 **Verify spending**: [Mahiti Kanaja](https://mahitikanaja.karnataka.gov.in)  \n"
    "📋 **Check tenders**: [KPPP Karnataka](https://kppp.karnataka.gov.in)  \n"
    "📊 **Data**: OpenCity Bengaluru, GBA Budget Books 2026-27  \n"
    "*Note: Ward-level data is from BBMP era and may not align with new corporation ward boundaries.*"
)


def _provenance_line(schema: str = "works") -> str:
    """Return a provenance citation if published data has been human-verified."""
    try:
        from ingest.publish import get_published_provenance
        prov = get_published_provenance(schema)
        if prov:
            src = prov.get("source_name", "")
            fetched = (prov.get("fetched_at") or "")[:10]
            reviewer = prov.get("reviewer", "")
            pub_date = (prov.get("published_at") or "")[:10]
            url = prov.get("source_url", "")
            parts = [f"**Source**: {src}"]
            if fetched:
                parts.append(f"fetched {fetched}")
            if reviewer:
                parts.append(f"✅ human-verified by **{reviewer}** on {pub_date}")
            if url and not url.startswith("manual_upload"):
                parts.append(f"[View source]({url})")
            return "\n> " + ", ".join(parts) + "\n"
    except Exception:
        pass
    return ""


# ─────────────────────────────────────────────────────────────────────────────
# Chart helper
# ─────────────────────────────────────────────────────────────────────────────

def _make_bar_chart(labels: list, values_a: list, values_b: list | None, label_a: str, label_b: str | None) -> dict:
    return {
        "type": "bar",
        "labels": labels,
        "datasets": [
            {"label": label_a, "data": values_a, "backgroundColor": "#3b82f6"},
        ] + ([{"label": label_b, "data": values_b, "backgroundColor": "#f59e0b"}] if values_b else []),
    }


def _make_pie_chart(labels: list, values: list) -> dict:
    return {
        "type": "pie",
        "labels": labels,
        "datasets": [{"data": values, "backgroundColor": [
            "#3b82f6", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6", "#ec4899", "#6b7280"
        ]}],
    }


# ─────────────────────────────────────────────────────────────────────────────
# Template answer builder
# ─────────────────────────────────────────────────────────────────────────────

def _answer_city_budget(obs: dict) -> tuple[str, dict]:
    if obs.get("found") is False:
        return obs.get("message", "No verified budget data published yet.") + FOOTER, {}
    corps = obs["corporations"]
    loaded = [c for c in corps if c["allocation_cr"] is not None and c["corporation"] != "GBA Total"]
    gba = next((c for c in corps if c["corporation"] == "GBA Total"), None)
    gba_total = gba["allocation_cr"] if gba else "N/A"

    east_rev = obs.get("east_revenue_split") or {}

    lines = [
        f"## Bengaluru GBA Budget 2026-27 — ₹{gba_total:,} Cr total\n" if isinstance(gba_total, (int, float)) else f"## Bengaluru GBA Budget 2026-27 — {gba_total}\n",
        "| Corporation | Allocation (Cr) |",
        "|---|---|",
    ]
    chart_labels, chart_vals = [], []
    for c in loaded:
        lines.append(f"| {c['corporation']} | ₹{c['allocation_cr']:,.2f} Cr |")
        chart_labels.append(c["corporation"].replace("Bengaluru ", "BLR "))
        chart_vals.append(c["allocation_cr"])

    for c in corps:
        if c["allocation_cr"] is None:
            lines.append(f"| {c['corporation']} | *Data not loaded* |")

    if east_rev:
        lines += [
            "\n**Bengaluru East revenue breakdown:**",
            f"- Own resources: ₹{east_rev.get('own_resources_cr', 0):,} Cr",
            f"- Central + State grants: ₹{east_rev.get('central_state_grants_cr', 0):,} Cr",
            f"- Opening balance: ₹{east_rev.get('opening_balance_cr', 0)} Cr",
        ]
    lines.append("\n*ನಮ್ಮ ನಗರದ ಬಜೆಟ್ ವಿವರ.*")

    chart = _make_bar_chart(chart_labels, chart_vals, None, "Allocation (Cr)", None)
    return "\n".join(lines) + FOOTER, chart


def _answer_ward_summary(obs: dict, ward: str) -> tuple[str, dict]:
    if not obs["found"]:
        if obs.get("published") is False:
            return obs.get("message", "No verified ward data published yet.") + FOOTER, {}
        avail = ", ".join(obs.get("available_wards", []))
        return f"No data found for ward **{ward}**. Available wards: {avail}." + FOOTER, {}

    if obs.get("multiple_regimes"):
        all_lines = [f"## {obs['ward']} — Multiple Ward Regimes (not merged)\n", obs.get("message", "")]
        first_chart: dict = {}
        for sub in obs.get("by_regime", []):
            sub_ans, sub_chart = _answer_ward_summary(sub, ward)
            if sub_ans.endswith(FOOTER):
                sub_ans = sub_ans[: -len(FOOTER)]
            all_lines.append(sub_ans)
            if not first_chart and sub_chart:
                first_chart = sub_chart
        return "\n\n".join(all_lines) + FOOTER, first_chart

    regime_str = f" _[{obs['regime_label']}]_" if obs.get("regime_label") else ""
    lines = [
        f"## {obs['ward']} — Works Summary{regime_str}\n",
        f"- **Total works**: {obs['total_works']}",
        f"- **Total sanctioned**: ₹{obs['total_sanctioned_cr']:,.2f} Cr",
        f"- **Total paid**: ₹{obs['total_paid_cr']:,.2f} Cr",
        f"- **Payment utilisation**: {obs['pct_paid']}%\n",
        "| Category | Sanctioned (Cr) | Paid (Cr) | Works |",
        "|---|---|---|---|",
    ]
    chart_labels, s_vals, p_vals = [], [], []
    for cat in obs["category_breakdown"]:
        lines.append(
            f"| {cat['category'].title()} | ₹{cat['sanctioned_cr']:.2f} | ₹{cat['paid_cr']:.2f} | {cat['num_works']} |"
        )
        chart_labels.append(cat["category"].title())
        s_vals.append(cat["sanctioned_cr"])
        p_vals.append(cat["paid_cr"])

    lines.append(
        f"\n*{obs['ward']} ವಾರ್ಡಿನಲ್ಲಿ ₹{obs['total_sanctioned_cr']:.2f} ಕೋಟಿ ಅನುಮೋದಿಸಲಾಗಿದ್ದು, "
        f"₹{obs['total_paid_cr']:.2f} ಕೋಟಿ ಪಾವತಿ ಆಗಿದೆ ({obs['pct_paid']}%).*"
    )
    lines.append(_provenance_line("works"))
    chart = _make_bar_chart(chart_labels, s_vals, p_vals, "Sanctioned (Cr)", "Paid (Cr)")
    return "\n".join(lines) + FOOTER, chart


def _answer_list_works(obs: dict) -> tuple[str, dict]:
    if not obs["found"]:
        return obs["message"] + FOOTER, {}

    cat_str = f" ({obs['category']})" if obs.get("category") else ""
    regimes = ", ".join(obs.get("regime_labels") or [])
    regime_str = f" _[{regimes}]_" if regimes else ""
    lines = [
        f"## Works in {obs['ward']}{cat_str}{regime_str}\n",
        f"Showing {obs['showing']} of {obs['total_matching']} works (by sanctioned amount):\n",
        "| Work | Category | Contractor | Sanctioned | Paid | Year |",
        "|---|---|---|---|---|---|",
    ]
    chart_labels, s_vals, p_vals = [], [], []
    for i, w in enumerate(obs["works"]):
        short = w["description"][:55] + "…" if len(w["description"]) > 55 else w["description"]
        lines.append(
            f"| {short} | {w['category']} | {w['contractor']} | ₹{w['sanctioned_cr']:.2f} Cr | ₹{w['paid_cr']:.2f} Cr | {w['year']} |"
        )
        chart_labels.append(f"W{i+1}")
        s_vals.append(w["sanctioned_cr"])
        p_vals.append(w["paid_cr"])

    lines.append(
        f"\n*{obs['ward']} ವಾರ್ಡ್‌ನಲ್ಲಿ {obs['total_matching']} ಕಾಮಗಾರಿಗಳ ದಾಖಲೆ ಲಭ್ಯ.*"
    )
    lines.append(_provenance_line("works"))
    chart = _make_bar_chart(chart_labels, s_vals, p_vals, "Sanctioned (Cr)", "Paid (Cr)")
    return "\n".join(lines) + FOOTER, chart


def _answer_contractor(obs: dict) -> tuple[str, dict]:
    if not obs["found"]:
        avail = ", ".join(obs.get("available_contractors", [])[:10])
        return f"No contractor matching **'{obs['contractor']}'** found. Known contractors: {avail}." + FOOTER, {}

    lines = [
        f"## Contractor: {obs['contractor']}\n",
        f"- **Total works**: {obs['total_works']}",
        f"- **Total sanctioned**: ₹{obs['total_sanctioned_cr']:.2f} Cr",
        f"- **Total paid**: ₹{obs['total_paid_cr']:.2f} Cr",
        f"- **Payment utilisation**: {obs['pct_paid']}%\n",
        "**By ward:**",
        "| Ward | Sanctioned | Paid | Works |",
        "|---|---|---|---|",
    ]
    chart_labels, s_vals, p_vals = [], [], []
    for w in obs["by_ward"]:
        lines.append(f"| {w['ward']} | ₹{w['sanctioned_cr']:.2f} Cr | ₹{w['paid_cr']:.2f} Cr | {w['num_works']} |")
        chart_labels.append(w["ward"])
        s_vals.append(w["sanctioned_cr"])
        p_vals.append(w["paid_cr"])

    lines.append(
        f"\n*{obs['contractor']} — ₹{obs['total_sanctioned_cr']:.2f} ಕೋಟಿ ಮೌಲ್ಯದ {obs['total_works']} ಕಾಮಗಾರಿಗಳು.*"
    )
    chart = _make_bar_chart(chart_labels, s_vals, p_vals, "Sanctioned (Cr)", "Paid (Cr)")
    return "\n".join(lines) + FOOTER, chart


def _answer_flag_gaps(obs: dict) -> tuple[str, dict]:
    if not obs["found"]:
        return obs.get("message", "No data found.") + FOOTER, {}

    lines = [
        f"## {obs['ward']} — Works Worth Reviewing\n",
        f"Checked {obs['total_works_checked']} works. Found **{obs['flagged_count']} worth reviewing** "
        f"(threshold: {obs['threshold_used']}).\n",
    ]
    chart_labels, s_vals, p_vals = [], [], []
    if obs["flagged_works"]:
        lines += [
            "| Work | Sanctioned | Paid | Note |",
            "|---|---|---|---|",
        ]
        for i, w in enumerate(obs["flagged_works"]):
            short = w["description"][:50] + "…" if len(w["description"]) > 50 else w["description"]
            lines.append(f"| {short} | ₹{w['sanctioned_cr']:.2f} Cr | ₹{w['paid_cr']:.2f} Cr | {w['note']} |")
            chart_labels.append(f"W{i+1}")
            s_vals.append(w["sanctioned_cr"])
            p_vals.append(w["paid_cr"])
    else:
        lines.append("✅ No significant gaps found in this ward's payment data.")

    lines.append(
        f"\n*{obs['ward']} ವಾರ್ಡ್‌ನಲ್ಲಿ {obs['flagged_count']} ಕಾಮಗಾರಿಗಳು ಪರಿಶೀಲನೆಗೆ ಅರ್ಹ.*"
    )
    lines.append(
        "\n> ⚠️ These figures are worth reviewing through official channels — "
        "this tool makes **no allegation** of wrongdoing."
    )
    lines.append(_provenance_line("works"))
    chart = _make_bar_chart(chart_labels, s_vals, p_vals, "Sanctioned (Cr)", "Paid (Cr)") if chart_labels else {}
    return "\n".join(lines) + FOOTER, chart


def _answer_data_freshness(obs: dict) -> tuple[str, dict]:
    lines = ["## Data Sources & Freshness\n"]
    for ds in obs.get("datasets", []):
        icon = "✅" if ds.get("published") else "❌"
        line = f"{icon} **{ds['schema']}** (`{ds['file']}`)"
        if ds.get("source_name"):
            line += f" — {ds['source_name']}"
        if ds.get("fetched_at"):
            line += f", fetched {ds['fetched_at'][:10]}"
        if ds.get("reviewer"):
            line += f", ✅ verified by **{ds['reviewer']}** on {ds.get('published_at', '')[:10]}"
        elif ds.get("note"):
            line += f" — _{ds['note']}_"
        lines.append(line)
    lines.append("")
    for key, msg in obs.get("suggestions", {}).items():
        lines.append(f"💡 {msg}")
    lines.append("\n*ಡೇಟಾ ಮೂಲ ಮಾಹಿತಿ: ಮಾನವ ಪರಿಶೀಲನೆ ಮೂಲಕ ಪ್ರಕಟಿತ ಡೇಟಾ ಮಾತ್ರ ಬಳಕೆಯಲ್ಲಿದೆ.*")
    return "\n".join(lines) + FOOTER, {}


# ─────────────────────────────────────────────────────────────────────────────
# Mock routing: rule-based tool selection
# ─────────────────────────────────────────────────────────────────────────────

def _extract_ward(text: str) -> str | None:
    """Try to pull a ward name from user message."""
    df_wards = None
    try:
        from data_loader import get_works
        df_wards = get_works()["ward"].unique().tolist()
    except Exception:
        return None
    text_lower = text.lower()
    for w in df_wards:
        if w.lower() in text_lower:
            return w
    return None


def _extract_category(text: str) -> str | None:
    cats = ["road", "drain", "footpath", "streetlight", "building", "park"]
    text_lower = text.lower()
    for c in cats:
        if c in text_lower:
            return c
    return None


def _mock_route(message: str) -> tuple[list[dict], str, dict]:
    """Return (tool_calls, answer, chart) using rule-based routing."""
    msg = message.lower()
    ward = _extract_ward(message)
    category = _extract_category(message)
    tool_calls = []

    # Data freshness / sources
    if any(k in msg for k in ["data source", "freshness", "verified", "who verified", "when was", "how fresh", "data loaded", "which data"]):
        obs = call_tool("data_freshness", {})
        tool_calls.append({"tool": "data_freshness", "args": {}, "result": obs})
        answer, chart = _answer_data_freshness(obs)
        return tool_calls, answer, chart

    # Budget overview
    if any(k in msg for k in ["budget", "allocation", "split", "20,216", "20216", "corporation", "gba"]):
        obs = call_tool("city_budget_overview", {})
        tool_calls.append({"tool": "city_budget_overview", "args": {}, "result": obs})
        answer, chart = _answer_city_budget(obs)
        return tool_calls, answer, chart

    # Contractor
    contractor_match = re.search(r"contractor[s]?\s+(?:named?\s+)?(.+?)(\?|$)", msg)
    if "contractor" in msg or "who built" in msg or "agency" in msg:
        # Try to extract contractor name, default to listing top contractors
        name = None
        if contractor_match:
            name = contractor_match.group(1).strip()
        if not name:
            # List works across all wards to find contractors
            from data_loader import get_works
            df = get_works()
            if df is None:
                return [], "No verified ward data published yet. An admin must upload real BBMP data via `/ingest`, review it, and approve it." + FOOTER, {}
            top = (
                df.groupby("contractor")
                .agg(sanctioned=("sanctioned_cr", "sum"), paid=("paid_cr", "sum"), works=("work_description", "count"))
                .reset_index()
                .sort_values("sanctioned", ascending=False)
                .head(5)
            )
            lines = [
                "## Top Contractors by Sanctioned Amount\n",
                "| Contractor | Sanctioned (Cr) | Paid (Cr) | Works |",
                "|---|---|---|---|",
            ]
            chart_labels, s_vals, p_vals = [], [], []
            for _, r in top.iterrows():
                lines.append(f"| {r['contractor']} | ₹{r['sanctioned']:.2f} | ₹{r['paid']:.2f} | {r['works']} |")
                chart_labels.append(r["contractor"].split()[0])
                s_vals.append(round(r["sanctioned"], 2))
                p_vals.append(round(r["paid"], 2))
            lines.append("\n*ಮೇಲ್ಮಟ್ಟದ ಗುತ್ತಿಗೆದಾರರು ಮತ್ತು ಅವರ ಪಾವತಿ ವಿವರ.*")
            chart = _make_bar_chart(chart_labels, s_vals, p_vals, "Sanctioned (Cr)", "Paid (Cr)")
            tool_calls.append({"tool": "contractor_top_list", "args": {}, "result": {"top_5": chart_labels}})
            return tool_calls, "\n".join(lines) + FOOTER, chart

        obs = call_tool("contractor_lookup", {"name": name})
        tool_calls.append({"tool": "contractor_lookup", "args": {"name": name}, "result": obs})
        answer, chart = _answer_contractor(obs)
        return tool_calls, answer, chart

    # Flag gaps / review — use word-boundary checks to avoid false matches (e.g. "spending" contains "pending")
    _gap_keywords = ["review", "gap", "unpaid", "flag", "discrepan", "not paid"]
    _gap_whole = ["pending"]
    import re as _re
    if any(k in msg for k in _gap_keywords) or any(_re.search(r'\b' + k + r'\b', msg) for k in _gap_whole):
        if ward:
            obs = call_tool("flag_gaps", {"ward": ward})
            tool_calls.append({"tool": "flag_gaps", "args": {"ward": ward}, "result": obs})
            answer, chart = _answer_flag_gaps(obs)
            return tool_calls, answer, chart
        else:
            return [], "Please mention a ward name to check for spending gaps, e.g. 'Which works in Jakkur need review?'" + FOOTER, {}

    # Ward + category → list_works
    if ward and category:
        obs = call_tool("list_works", {"ward": ward, "category": category})
        tool_calls.append({"tool": "list_works", "args": {"ward": ward, "category": category}, "result": obs})
        answer, chart = _answer_list_works(obs)
        return tool_calls, answer, chart

    # Ward works
    if ward and any(k in msg for k in ["work", "project", "spend", "list", "show", "what", "sanctioned", "paid", "utilisation"]):
        obs_s = call_tool("ward_summary", {"ward": ward})
        tool_calls.append({"tool": "ward_summary", "args": {"ward": ward}, "result": obs_s})
        obs_l = call_tool("list_works", {"ward": ward, "limit": 5})
        tool_calls.append({"tool": "list_works", "args": {"ward": ward, "limit": 5}, "result": obs_l})
        answer, chart = _answer_ward_summary(obs_s, ward)
        return tool_calls, answer, chart

    # Ward summary only
    if ward:
        obs = call_tool("ward_summary", {"ward": ward})
        tool_calls.append({"tool": "ward_summary", "args": {"ward": ward}, "result": obs})
        answer, chart = _answer_ward_summary(obs, ward)
        return tool_calls, answer, chart

    # Fallback: budget overview
    obs = call_tool("city_budget_overview", {})
    tool_calls.append({"tool": "city_budget_overview", "args": {}, "result": obs})
    answer, chart = _answer_city_budget(obs)
    return tool_calls, (
        "I can help you understand how Bengaluru's civic money is spent! "
        "Try asking about a specific ward (e.g. Jakkur, Hebbal), budget split, contractors, or spending gaps.\n\n"
        + answer
    ), chart


# ─────────────────────────────────────────────────────────────────────────────
# OpenAI agent loop
# ─────────────────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """\
You are a helpful civic transparency assistant for Bengaluru citizens. \
You help people understand how their tax money is spent on civic works. \
You ONLY answer questions about Bengaluru (BBMP/GBA) civic budgets, ward-level works, \
contractors, payment gaps, and data sources/freshness. \
If the user asks an off-topic question (e.g. politics, mayor, weather, general trivia, coding), \
politely refuse and explain that you only answer Bengaluru civic spending questions from verified data. \
Always use tools to get numbers — NEVER invent, estimate, or calculate numbers not returned by a tool. \
Every number, ₹ amount, percentage, or count in your answer MUST appear verbatim in the tool outputs. \
If data is missing or not yet published, say so clearly. \
When reporting ward data, always explicitly state the ward regime (e.g. BBMP-198 or BBMP-225 old BBMP ward boundary vs GBA-300+) and never merge numbers across different ward regimes. \
Keep answers factual, concise, and citizen-friendly. \
End every answer with a 1-line Kannada summary of the key finding. \
Never use the words "corruption" or "fraud" — use "worth reviewing" instead.
"""

_NUM_RE = re.compile(r"(?<![A-Za-z0-9_])\d[\d,]*(?:\.\d+)?")
_LIST_PREFIX_RE = re.compile(r"(?m)^\s*\d+\.\s+")

_OFF_TOPIC_REFUSAL = (
    "I can only answer questions about Bengaluru (BBMP/GBA) civic budgets, "
    "ward-level works, contractors, spending gaps, and verified data sources. "
    "Please ask a question related to Bengaluru's civic spending."
)


def _extract_numbers(text: str) -> set[str]:
    """Extract normalized numeric strings (commas stripped) from text."""
    nums: set[str] = set()
    for m in _NUM_RE.findall(text):
        cleaned = m.replace(",", "")
        nums.add(cleaned)
        try:
            f = float(cleaned)
            # Also store canonical float representation (e.g. "20216.0" -> "20216")
            if f.is_integer():
                nums.add(str(int(f)))
            else:
                nums.add(str(f))
        except ValueError:
            pass
    return nums


def _verify_numbers_against_tools(answer: str, tool_calls_log: list[dict]) -> tuple[bool, list[str]]:
    """
    Verify every number / ₹ figure in `answer` appears in `tool_calls_log`.
    Returns (is_valid, ungrounded_numbers).
    """
    # Strip markdown ordered list prefixes like "1. " at line start
    cleaned_answer = _LIST_PREFIX_RE.sub("", answer)
    answer_nums_raw = [m.replace(",", "") for m in _NUM_RE.findall(cleaned_answer)]
    if not answer_nums_raw:
        return True, []

    if not tool_calls_log:
        # No tool was called, yet the answer contains numbers -> ungrounded
        return False, sorted(set(answer_nums_raw))

    tool_text = json.dumps(tool_calls_log)
    tool_nums = _extract_numbers(tool_text)

    ungrounded: list[str] = []
    for raw in answer_nums_raw:
        if raw in tool_nums:
            continue
        try:
            f = float(raw)
            canon = str(int(f)) if f.is_integer() else str(f)
            if canon in tool_nums:
                continue
        except ValueError:
            pass
        ungrounded.append(raw)

    return len(ungrounded) == 0, sorted(set(ungrounded))


def _templated_fallback_from_tools(tool_calls_log: list[dict]) -> tuple[str, dict]:
    """Build a guaranteed-grounded templated answer solely from tool outputs."""
    if not tool_calls_log:
        return _OFF_TOPIC_REFUSAL + FOOTER, {}

    # Prefer the most informative tool result
    parts: list[str] = []
    chart: dict = {}
    for tc in tool_calls_log:
        tname = tc.get("tool")
        obs = tc.get("result") or {}
        args = tc.get("args") or {}
        if tname == "city_budget_overview":
            ans, ch = _answer_city_budget(obs)
        elif tname == "ward_summary":
            ans, ch = _answer_ward_summary(obs, args.get("ward", obs.get("ward", "")))
        elif tname == "list_works":
            ans, ch = _answer_list_works(obs)
        elif tname == "contractor_lookup":
            ans, ch = _answer_contractor(obs)
        elif tname == "flag_gaps":
            ans, ch = _answer_flag_gaps(obs)
        elif tname == "data_freshness":
            ans, ch = _answer_data_freshness(obs)
        else:
            continue
        # Strip trailing FOOTER from individual pieces; we append FOOTER once at end
        if ans.endswith(FOOTER):
            ans = ans[: -len(FOOTER)]
        parts.append(ans)
        if not chart and ch:
            chart = ch

    if not parts:
        return _OFF_TOPIC_REFUSAL + FOOTER, {}
    return "\n\n".join(parts) + FOOTER, chart


def _build_openai_tools() -> list[dict]:
    """Convert our tool SCHEMAS into OpenAI function-calling format."""
    openai_tools = []
    for schema in SCHEMAS:
        openai_tools.append({
            "type": "function",
            "function": {
                "name": schema["name"],
                "description": schema.get("description", ""),
                "parameters": schema.get("parameters", {"type": "object", "properties": {}}),
            },
        })
    return openai_tools


def _openai_route(message: str) -> tuple[list[dict], str, dict]:
    """Full OpenAI function-calling loop."""
    from openai import OpenAI

    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    model_id = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    openai_tools = _build_openai_tools()

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": message},
    ]

    tool_calls_log: list[dict] = []
    chart: dict = {}
    max_iters = 5
    regenerated = False

    def _run_tool_calls(tc_list) -> None:
        nonlocal chart
        for tc in tc_list:
            tool_name = tc.function.name
            try:
                tool_args = json.loads(tc.function.arguments)
            except json.JSONDecodeError:
                tool_args = {}

            obs = call_tool(tool_name, tool_args)
            tool_calls_log.append({"tool": tool_name, "args": tool_args, "result": obs})

            if not chart:
                if tool_name == "ward_summary" and obs.get("found"):
                    _, chart = _answer_ward_summary(obs, tool_args.get("ward", ""))
                elif tool_name == "list_works" and obs.get("found"):
                    _, chart = _answer_list_works(obs)
                elif tool_name == "city_budget_overview" and obs.get("found", True):
                    _, chart = _answer_city_budget(obs)
                elif tool_name == "flag_gaps" and obs.get("found"):
                    _, chart = _answer_flag_gaps(obs)
                elif tool_name == "contractor_lookup" and obs.get("found"):
                    _, chart = _answer_contractor(obs)

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(obs),
            })

    for _ in range(max_iters):
        response = client.chat.completions.create(
            model=model_id,
            messages=messages,
            tools=openai_tools,
            tool_choice="auto",
            temperature=0.1,
            max_tokens=1024,
        )

        msg = response.choices[0].message

        if msg.tool_calls:
            messages.append(msg)
            _run_tool_calls(msg.tool_calls)
            continue

        # No tool call → validate numbers in final answer
        answer = msg.content or "I wasn't able to generate an answer. Please try again."
        valid, ungrounded = _verify_numbers_against_tools(answer, tool_calls_log)
        if valid:
            prov = _provenance_line("works") if any(
                t["tool"] in ("ward_summary", "list_works", "contractor_lookup", "flag_gaps")
                for t in tool_calls_log
            ) else ""
            return tool_calls_log, answer + prov + FOOTER, chart

        if not regenerated:
            regenerated = True
            messages.append({"role": "assistant", "content": answer})
            messages.append({
                "role": "user",
                "content": (
                    f"VALIDATION ERROR: Your previous answer included numbers not present in tool outputs: "
                    f"{ungrounded}. Rewrite using ONLY numbers verbatim from tool outputs, or politely refuse "
                    f"if the question is off-topic."
                ),
            })
            continue

        # Already regenerated once and still ungrounded → fall back to templated answer from tools
        fallback_ans, fallback_chart = _templated_fallback_from_tools(tool_calls_log)
        return tool_calls_log, fallback_ans, (chart or fallback_chart)

    fallback_ans, fallback_chart = _templated_fallback_from_tools(tool_calls_log)
    return tool_calls_log, fallback_ans, (chart or fallback_chart)


# ─────────────────────────────────────────────────────────────────────────────
# Public entrypoint
# ─────────────────────────────────────────────────────────────────────────────

def run_agent(message: str, ward_context: str | None = None) -> dict[str, Any]:
    """
    Run the agent and return:
      {answer: str, chart: dict, tool_calls: list, mock_mode: bool}
    """
    # Inject ward context into message if provided and not already present
    if ward_context and ward_context.lower() not in message.lower():
        message = f"[Context: user is looking at ward {ward_context}] {message}"

    try:
        if MOCK_MODE:
            tool_calls, answer, chart = _mock_route(message)
        else:
            tool_calls, answer, chart = _openai_route(message)
    except Exception as exc:
        import traceback
        answer = (
            f"⚠️ An error occurred: {str(exc)}\n\n"
            "Please check your `.env` configuration or set `MOCK_MODE=true` for the demo." + FOOTER
        )
        tool_calls = []
        chart = {}
        # Also log
        traceback.print_exc()

    return {
        "answer": answer,
        "chart": chart,
        "tool_calls": tool_calls,
        "mock_mode": MOCK_MODE,
    }
