"""
agent.py — agentic loop with two modes:
  MOCK_MODE=true  → rule-based tool routing + templated answers (demo-safe)
  MOCK_MODE=false → IBM watsonx.ai (Granite/Llama instruct) function-calling loop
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
    corps = obs["corporations"]
    loaded = [c for c in corps if c["allocation_cr"] is not None and c["corporation"] != "GBA Total"]
    gba = next((c for c in corps if c["corporation"] == "GBA Total"), None)
    gba_total = gba["allocation_cr"] if gba else "N/A"

    east_rev = obs["east_revenue_split"]

    lines = [
        f"## Bengaluru GBA Budget 2026-27 — ₹{gba_total:,} Cr total\n",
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

    lines += [
        "\n**Bengaluru East revenue breakdown:**",
        f"- Own resources: ₹{east_rev['own_resources_cr']:,} Cr",
        f"- Central + State grants: ₹{east_rev['central_state_grants_cr']:,} Cr",
        f"- Opening balance: ₹{east_rev['opening_balance_cr']} Cr",
        "\n*ನಮ್ಮ ನಗರದ ₹20,216 ಕೋಟಿ ಬಜೆಟ್ — ಬೆಂಗಳೂರು ಪೂರ್ವಕ್ಕೆ ₹3,890 ಕೋಟಿ ಹಂಚಿಕೆ.*",
    ]

    chart = _make_bar_chart(chart_labels, chart_vals, None, "Allocation (Cr)", None)
    return "\n".join(lines) + FOOTER, chart


def _answer_ward_summary(obs: dict, ward: str) -> tuple[str, dict]:
    if not obs["found"]:
        avail = ", ".join(obs.get("available_wards", []))
        return f"No data found for ward **{ward}**. Available wards: {avail}." + FOOTER, {}

    lines = [
        f"## {obs['ward']} — Works Summary\n",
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
    lines = [
        f"## Works in {obs['ward']}{cat_str}\n",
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
# watsonx agent loop
# ─────────────────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """\
You are a helpful civic transparency assistant for Bengaluru citizens. \
You help people understand how their tax money is spent on civic works. \
You have access to tools that query real budget and works data. \
Always use tools to get numbers — never invent data. \
If data is missing, say so clearly. \
Keep answers factual, concise, and citizen-friendly. \
End every answer with a 1-line Kannada summary of the key finding. \
Never use the words "corruption" or "fraud" — use "worth reviewing" instead.
"""

_FUNCTION_CALL_RE = re.compile(r"<tool_call>(.*?)</tool_call>", re.DOTALL)
_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


def _build_watsonx_client():
    from ibm_watsonx_ai import APIClient, Credentials
    from ibm_watsonx_ai.foundation_models import ModelInference

    creds = Credentials(
        url=os.environ["WATSONX_URL"],
        api_key=os.environ["WATSONX_APIKEY"],
    )
    client = APIClient(credentials=creds, project_id=os.environ["WATSONX_PROJECT_ID"])

    model = ModelInference(
        model_id="ibm/granite-3-3-8b-instruct",
        api_client=client,
        params={
            "max_new_tokens": 1024,
            "temperature": 0.1,
            "stop_sequences": ["</tool_call>", "Human:", "User:"],
        },
    )
    return model


def _watsonx_route(message: str) -> tuple[list[dict], str, dict]:
    """Full watsonx function-calling loop."""
    model = _build_watsonx_client()

    tools_desc = json.dumps(SCHEMAS, indent=2)
    history = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "system",
            "content": (
                f"Available tools (call with JSON in <tool_call>{{\"name\":\"...\",\"arguments\":{{...}}}}</tool_call>):\n{tools_desc}"
            ),
        },
        {"role": "user", "content": message},
    ]

    tool_calls_log: list[dict] = []
    chart: dict = {}
    answer = ""
    max_iters = 5

    for _ in range(max_iters):
        prompt = "\n".join(
            f"{'Assistant' if m['role']=='assistant' else m['role'].title()}: {m['content']}"
            for m in history
            if m["role"] != "system"
        )
        full_prompt = SYSTEM_PROMPT + "\n\n" + prompt + "\nAssistant:"

        response = model.generate_text(prompt=full_prompt)
        text = response.strip() if isinstance(response, str) else response

        # Check for tool call
        tc_match = _FUNCTION_CALL_RE.search(text)
        if tc_match:
            raw_json = tc_match.group(1).strip()
            try:
                call = json.loads(raw_json)
                tool_name = call.get("name") or call.get("tool")
                tool_args = call.get("arguments") or call.get("args") or {}
                obs = call_tool(tool_name, tool_args)
                tool_calls_log.append({"tool": tool_name, "args": tool_args, "result": obs})

                # Build chart from first ward_summary / list_works response
                if not chart:
                    if tool_name == "ward_summary" and obs.get("found"):
                        _, chart = _answer_ward_summary(obs, tool_args.get("ward", ""))
                    elif tool_name == "list_works" and obs.get("found"):
                        _, chart = _answer_list_works(obs)
                    elif tool_name == "city_budget_overview":
                        _, chart = _answer_city_budget(obs)
                    elif tool_name == "flag_gaps" and obs.get("found"):
                        _, chart = _answer_flag_gaps(obs)
                    elif tool_name == "contractor_lookup" and obs.get("found"):
                        _, chart = _answer_contractor(obs)

                history.append({"role": "assistant", "content": text})
                history.append({
                    "role": "tool",
                    "content": f"Tool '{tool_name}' result:\n{json.dumps(obs, indent=2)}",
                })
                continue
            except (json.JSONDecodeError, KeyError) as exc:
                # Treat as final answer
                answer = text
                break
        else:
            answer = text
            break

    if not answer:
        answer = "I wasn't able to generate an answer. Please try again."

    answer += FOOTER
    return tool_calls_log, answer, chart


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
            tool_calls, answer, chart = _watsonx_route(message)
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
