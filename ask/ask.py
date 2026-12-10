"""Ask questions about Puerto Rico's power data in plain English.

Claude reads the table descriptions, writes SQL, runs it against the local DuckDB
file through one read-only tool, and answers with the numbers it got back. Every
query it runs is printed, so you can check the work.

Setup:
    pip install -r requirements.txt
    ant auth login        # or set ANTHROPIC_API_KEY
    python src/fetch_data.py && python src/build_dataset.py

Use:
    python ask/ask.py "Which LUMA region had the most outage hours in FY2026?"
    python ask/ask.py            # interactive mode, type 'exit' to quit
"""
import pathlib
import re
import sys

import anthropic
import duckdb

DB = pathlib.Path(__file__).resolve().parent.parent / "data" / "pr_power.duckdb"
MODEL = "claude-opus-5-5"
MAX_ROWS = 200

con = duckdb.connect(str(DB), read_only=True)

TABLE_NOTES = {
    "eia_price_sales": "EIA-861M monthly data for Puerto Rico (state='PR', from 2014-06) and the US total (state='US', from 2010). "
                       "sector is residential, commercial, industrial or total. price_cents_kwh = revenue / sales. "
                       "Rows with status 'Preliminary' may be revised.",
    "reliability_pr_vs_us": "Annual SAIDI (minutes of outage per customer per year) and SAIFI (interruptions per customer per year) "
                            "from EIA-861, IEEE standard, 2021-2025. area is 'Puerto Rico' (PREPA filing, covers grid and generation) or "
                            "'US average' (customer-weighted across reporting utilities). *_all includes major event days such as hurricanes; "
                            "*_no_med excludes them.",
    "reliability_by_region": "LUMA's Monthly SAIDI (T&D) in minutes and SAIFI by region from the Puerto Rico Energy Bureau dashboard. "
                             "region 'Puerto Rico (system)' is the island total and starts 2019-06 (values before 2021-06 were reported by PREPA). "
                             "Regional rows start 2021-06; Toa Baja starts 2024-07. Covers grid-caused outages as LUMA reports them; "
                             "generation shortfalls are reported separately, so values are lower than EIA's totals. "
                             "Puerto Rico's fiscal year runs July to June (FY2026 = Jul 2025 to Jun 2026). The latest month is preliminary.",
    "system_monthly": "Island-wide monthly metrics from the PREB dashboard: CAIDI (minutes per interruption), system peak demand (MW), "
                      "cost of generation per customer (USD), generating plant availability (%), renewable generation as % of sales.",
    "sales_by_class": "Monthly electricity sales in GWh by customer class from the PREB dashboard (customer_class 'Total' is the sum).",
    "rooftop_solar_by_area": "Installed distributed (mostly rooftop) solar in MW by LUMA area, cumulative. area 'Total' is the island.",
    "battery_by_municipality": "Installed battery storage in kWh by municipality, cumulative, from 2021-06. municipality 'Total' is the island.",
    "generation_by_plant": "Monthly generation in GWh by power plant and unit type, reported by the generation operator.",
    "generation_per_person": "2025, one row per state code (50 states, DC, 'PR', and 'US' = 50 states + DC). generation_mwh from EIA-923 "
                             "(plants 1 MW and up, no rooftop solar), population from Census Vintage 2025, retail_sales_mwh from EIA-861M "
                             "(all sectors). gen_mwh_per_person and use_mwh_per_person are per resident. EIA's Puerto Rico plant data may be incomplete.",
    "pr_generation_mix": "Puerto Rico 2025 net generation by fuel from EIA-923, with share of the total.",
    "pr_bill_components": "Parts of the Puerto Rico standard residential (GRS) price per kWh for Oct to Dec 2026, from Energy Bureau orders. "
                          "A fixed $8.00 monthly customer charge is not in this table.",
    "energy_burden": "Per state, DC, 'PR' and 'US': median household income (ACS 2024), average home bill 2025 (EIA), and "
                     "burden_pct = yearly bill / median income * 100.",
    "power_dependent_medical": "HHS emPOWER, latest month: Medicare beneficiaries and those relying on electricity-dependent "
                               "medical devices, by state code ('PR', 'US' = 50 states + DC).",
    "world_reliability": "Everyday outage hours per customer: European countries from CEER 2024 (no exceptional events) "
                         "and Puerto Rico, Hawaii, US average from EIA 2025 (no major event days).",
    "us_utility_expenses": "EIA Electric Power Annual Table 8.3: revenue and expenses of the major US investor-owned utilities, "
                           "million USD, 2015-2025. Items under electric operations include 'Cost of Fuel', 'Purchased Power', "
                           "'Transmission', 'Distribution', 'Depreciation'; 'Electric Utility (revenue)' and 'Electric Utility (expenses)' are the totals.",
}


def schema_text() -> str:
    parts = []
    for (table,) in con.execute("select table_name from information_schema.tables order by table_name").fetchall():
        cols = con.execute(
            "select column_name, data_type from information_schema.columns where table_name = ? order by ordinal_position",
            [table],
        ).fetchall()
        lo, hi = con.execute(f"select min(date), max(date) from {table}").fetchone()
        col_list = ", ".join(f"{c} {t}" for c, t in cols)
        parts.append(f"- {table}({col_list})\n  dates {lo:%Y-%m} to {hi:%Y-%m}. {TABLE_NOTES.get(table, '')}")
    return "\n".join(parts)


SYSTEM = f"""You answer questions about Puerto Rico's electricity system using a DuckDB database.

Tables:
{schema_text()}

How to work:
- Use the run_sql tool to get every number you report. Do not answer from memory.
- Write DuckDB SQL. Look at a few rows first if you are unsure what values a column holds.
- In the answer, give the number with its unit and time period, then one or two sentences of context.
- Convert minutes to hours when that is easier to read, and say which you used.
- If the data cannot answer the question, say so and say what data would.
- Mention a caveat only when it changes how the number should be read (preliminary month, different definitions between sources).
- Keep answers short: a few sentences, or a small table when comparing several items."""

_ALLOWED = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)


def run_query(query: str) -> str:
    """Run one read-only query and return the result as a text table."""
    if not _ALLOWED.match(query) or ";" in query.strip().rstrip(";"):
        return "Error: only a single SELECT or WITH query is allowed."
    try:
        df = con.execute(query).df()
    except duckdb.Error as e:
        return f"Error: {e}"
    note = ""
    if len(df) > MAX_ROWS:
        note = f"\n({len(df)} rows; showing the first {MAX_ROWS}. Aggregate in SQL for the full picture.)"
        df = df.head(MAX_ROWS)
    return (df.to_string(index=False) if len(df) else "(no rows)") + note


TOOLS = [{
    "name": "run_sql",
    "description": "Run a read-only DuckDB SQL query against the Puerto Rico power database and return the rows as a text table.",
    "input_schema": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "A single SELECT (or WITH ... SELECT) statement in DuckDB SQL."}},
        "required": ["query"],
        "additionalProperties": False,
    },
    "strict": True,
}]
MAX_TOOL_ROUNDS = 12


def ask(client: anthropic.Anthropic, question: str, history: list) -> str:
    """One question, answered with as many SQL calls as Claude needs. `history` keeps follow-ups in context."""
    history.append({"role": "user", "content": question})
    for _ in range(MAX_TOOL_ROUNDS):
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM,
            tools=TOOLS,
            messages=history,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # if the model declines, the API retries on a fallback model
        )
        history.append({"role": "assistant", "content": response.content})
        if response.stop_reason == "refusal":
            return "The model declined to answer that question."
        calls = [b for b in response.content if b.type == "tool_use"]
        if response.stop_reason != "tool_use" or not calls:
            return "\n".join(b.text for b in response.content if b.type == "text").strip()
        results = []
        for call in calls:
            query = call.input.get("query", "") if isinstance(call.input, dict) else ""
            print(f"\n  [sql] {' '.join(query.split())}")
            output = run_query(query)
            results.append({"type": "tool_result", "tool_use_id": call.id, "content": output,
                            "is_error": output.startswith("Error:")})
        history.append({"role": "user", "content": results})
    return "Stopped after too many queries without a final answer. Try a narrower question."


def main() -> None:
    client = anthropic.Anthropic()
    history: list = []
    if len(sys.argv) > 1:
        print(ask(client, " ".join(sys.argv[1:]), history))
        return
    print("Ask about Puerto Rico's electricity prices, outages, solar and batteries. Type 'exit' to quit.")
    while True:
        try:
            q = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if q.lower() in {"exit", "quit"}:
            break
        if q:
            print("\n" + ask(client, q, history))


if __name__ == "__main__":
    main()
