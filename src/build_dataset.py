"""Turn the raw downloads into tidy CSVs and one DuckDB file.

Run after fetch_data.py:  python src/build_dataset.py
Outputs data/processed/*.csv and data/pr_power.duckdb
"""
import pathlib

import duckdb
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW, OUT = ROOT / "data" / "raw", ROOT / "data" / "processed"

SECTORS = ["residential", "commercial", "industrial", "transportation", "total"]
FIELDS = ["revenue_thousand_usd", "sales_mwh", "customers", "price_cents_kwh"]


def _eia_sheet(sheet: str, state_col: bool) -> pd.DataFrame:
    """EIA sheets have a 3-row header: sector / measure / unit. Flatten to long format."""
    df = pd.read_excel(RAW / "eia861m_sales_revenue.xlsx", sheet, header=None, skiprows=3)
    id_cols = ["year", "month", "state", "status"] if state_col else ["year", "month", "status"]
    df.columns = id_cols + [f"{s}|{f}" for s in SECTORS for f in FIELDS]
    df = df.dropna(subset=["year", "month"])
    df = df[pd.to_numeric(df["year"], errors="coerce").notna() & pd.to_numeric(df["month"], errors="coerce").notna()]
    if not state_col:
        df["state"] = "US"
    df["date"] = pd.to_datetime(dict(year=df.year.astype(int), month=df.month.astype(int), day=1))
    long = df.melt(id_vars=["date", "state", "status"], value_vars=[c for c in df if "|" in c])
    long[["sector", "field"]] = long["variable"].str.split("|", expand=True)
    long["value"] = pd.to_numeric(long["value"], errors="coerce")
    wide = long.pivot_table(index=["date", "state", "status", "sector"], columns="field", values="value").reset_index()
    wide.columns.name = None
    return wide[["date", "state", "sector", "status"] + FIELDS]


def build_eia() -> pd.DataFrame:
    pr = _eia_sheet("Monthly-Ter", state_col=True)
    pr = pr[pr.state == "PR"]
    us = _eia_sheet("US-YTD", state_col=False)
    out = pd.concat([pr, us]).sort_values(["state", "sector", "date"])
    out = out[out.sector != "transportation"]  # PR has none
    return out


def build_eia861_reliability() -> pd.DataFrame:
    """Annual SAIDI/SAIFI (IEEE standard) for PREPA and a customer-weighted US average.

    The US figure weights each reporting utility by its customers, which is how EIA
    summarizes national reliability. Utilities that do not report a value are skipped.
    """
    rows = []
    cols = {5: "saidi_all", 6: "saifi_all", 8: "saidi_no_med", 9: "saifi_no_med", 14: "customers"}
    for path in sorted(RAW.glob("eia861_reliability_*.xlsx")):
        year = int(path.stem[-4:])
        for sheet, label in (("Reliability_States", "US average"), ("Reliability_Territories", "Puerto Rico")):
            df = pd.read_excel(path, sheet, header=None, skiprows=3)
            df = df[pd.to_numeric(df[0], errors="coerce").notna()]
            if label == "Puerto Rico":
                df = df[df[3] == "PR"]
            df = df[list(cols)].rename(columns=cols).apply(pd.to_numeric, errors="coerce")
            rec = {"year": year, "area": label}
            for metric in ("saidi_all", "saifi_all", "saidi_no_med", "saifi_no_med"):
                ok = df.dropna(subset=[metric, "customers"])
                rec[metric] = (ok[metric] * ok.customers).sum() / ok.customers.sum()
            rec["utilities_reporting"] = int(df.dropna(subset=["saidi_no_med"]).shape[0])
            rows.append(rec)
    out = pd.DataFrame(rows)
    out["date"] = pd.to_datetime(out.year.astype(str) + "-01-01")
    return out


def build_state_comparison(year: int = 2025) -> pd.DataFrame:
    """One row per state (plus DC, PR and the US): residential price, bill, usage and outage time.

    Price, bill and usage come from EIA-861M. Outage time comes from the EIA-861
    'State Totals' sheet, 'Any Standard' columns (IEEE or the utility's own method),
    which cover more customers than the IEEE-only columns. Puerto Rico uses its
    PREPA row (IEEE).
    """
    states = _eia_sheet("Monthly-States", state_col=True)
    pr = _eia_sheet("Monthly-Ter", state_col=True)
    us = _eia_sheet("US-YTD", state_col=False)
    eia = pd.concat([states, pr[pr.state == "PR"], us])
    eia = eia[(eia.sector == "residential") & (eia.date.dt.year == year)]
    g = eia.groupby("state").agg(rev=("revenue_thousand_usd", "sum"), mwh=("sales_mwh", "sum"),
                                 cust=("customers", "mean"), months=("date", "nunique"))
    g = g[g.months == 12]
    out = pd.DataFrame({
        "price_cents_kwh": g.rev / g.mwh * 100,
        "bill_usd_month": g.rev * 1000 / g.cust / 12,
        "kwh_month": g.mwh * 1000 / g.cust / 12,
    })
    rel = pd.read_excel(RAW / f"eia861_reliability_{year}.xlsx", "State Totals", header=None, skiprows=3)
    rel = rel[pd.to_numeric(rel[0], errors="coerce").notna()]
    rel = rel[[1, 13, 14, 16, 17]].set_axis(["state", "saidi_all", "saifi_all", "saidi_no_med", "saifi_no_med"], axis=1)
    rel = rel.set_index("state").apply(pd.to_numeric, errors="coerce")
    pr_rel = build_eia861_reliability().query("year == @year").set_index("area")
    for area, code in (("Puerto Rico", "PR"), ("US average", "US")):
        rel.loc[code] = pr_rel.loc[area, ["saidi_all", "saifi_all", "saidi_no_med", "saifi_no_med"]].values
    out = out.join(rel, how="left").reset_index().rename(columns={"index": "state"})
    out.insert(1, "year", year)
    out["date"] = pd.Timestamp(f"{year}-01-01")
    return out


def _preb(name: str, value_col: str, group_col: str | None) -> pd.DataFrame:
    df = pd.read_csv(RAW / f"preb_{name}.csv")
    df["date"] = pd.to_datetime(df["Date"], format="mixed")
    keep = {"date": "date", "Value": value_col}
    if group_col:
        keep["Sub-Group"] = group_col
    out = df.rename(columns=keep)[list(keep.values())]
    return out.dropna(subset=[value_col]).sort_values(list(keep.values())[:2] if group_col else ["date"])


def build_preb() -> dict[str, pd.DataFrame]:
    saidi = _preb("saidi", "saidi_minutes", "region")
    saifi = _preb("saifi", "saifi_interruptions", "region")
    reliability = saidi.merge(saifi, on=["date", "region"], how="outer")
    reliability["region"] = reliability["region"].replace({"System": "Puerto Rico (system)"})

    caidi = _preb("caidi", "caidi_minutes", None)
    sales = _preb("sales", "sales_gwh", "customer_class")
    peak = _preb("peak", "peak_mw", None)
    gen_cost = _preb("gen_cost", "gen_cost_usd_per_customer", None)
    avail = _preb("plant_avail", "plant_availability_pct", None)
    rps = _preb("rps_sales", "renewable_pct_of_sales", None)
    solar = _preb("dg_pv", "rooftop_solar_mw", "area")
    battery = _preb("bess", "battery_kwh", "municipality")

    gen = pd.read_csv(RAW / "preb_system_gen.csv")
    gen["date"] = pd.to_datetime(gen["Date"], format="mixed")
    gen = gen.rename(columns={"Value": "generation_gwh", "Plant": "plant", "Fuel": "unit_type"})
    gen["plant"], gen["unit_type"] = gen["plant"].str.strip(), gen["unit_type"].str.strip()
    gen = gen[["date", "plant", "unit_type", "generation_gwh"]].dropna(subset=["generation_gwh"])

    system = (caidi.merge(peak, on="date", how="outer").merge(gen_cost, on="date", how="outer")
              .merge(avail, on="date", how="outer").merge(rps, on="date", how="outer"))
    return {
        "reliability_by_region": reliability,
        "system_monthly": system,
        "sales_by_class": sales,
        "rooftop_solar_by_area": solar,
        "battery_by_municipality": battery,
        "generation_by_plant": gen,
    }


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    tables = {"eia_price_sales": build_eia(), "reliability_pr_vs_us": build_eia861_reliability(),
              "state_comparison": build_state_comparison(), **build_preb()}
    db_path = ROOT / "data" / "pr_power.duckdb"
    db_path.unlink(missing_ok=True)
    con = duckdb.connect(str(db_path))
    for name, df in tables.items():
        df.to_csv(OUT / f"{name}.csv", index=False)
        con.register("tmp", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM tmp")
        con.unregister("tmp")
        print(f"{name:<26} {len(df):>6} rows  {df['date'].min():%Y-%m} to {df['date'].max():%Y-%m}")
    con.close()
