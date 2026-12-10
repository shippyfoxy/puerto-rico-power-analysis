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


STATE_CODES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
    "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC", "Florida": "FL", "Georgia": "GA",
    "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS",
    "Kentucky": "KY", "Louisiana": "LA", "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA",
    "Michigan": "MI", "Minnesota": "MN", "Mississippi": "MS", "Missouri": "MO", "Montana": "MT",
    "Nebraska": "NE", "Nevada": "NV", "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM",
    "New York": "NY", "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK",
    "Oregon": "OR", "Pennsylvania": "PA", "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD",
    "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT", "Virginia": "VA", "Washington": "WA",
    "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY", "Puerto Rico": "PR",
}
EIA923_GEN = "Net Generation\n(Megawatthours)"


def build_generation_per_person(year: int = 2025) -> pd.DataFrame:
    """Power plant output and electricity use per resident, for each state, DC, PR and the US.

    Generation is EIA-923 net generation from utility-scale plants (1 MW and up), so
    rooftop solar is not in it for any state. Use is EIA-861M retail sales, all sectors.
    A state that generates more than it uses exports power to its neighbors.
    """
    path = RAW / f"eia923_{year}.xlsx"
    gen = {}
    for sheet in ("Page 1 Generation and Fuel Data", "Page 1 Puerto Rico"):
        raw = pd.read_excel(path, sheet, header=None, nrows=12)
        hdr = raw.index[raw[0].astype(str).str.strip() == "Plant Id"][0]
        df = pd.read_excel(path, sheet, header=hdr)
        df[EIA923_GEN] = pd.to_numeric(df[EIA923_GEN], errors="coerce")
        gen.update(df.groupby("Plant State")[EIA923_GEN].sum().to_dict())
    gen = pd.Series(gen, name="generation_mwh")
    gen = gen[gen.index.isin(STATE_CODES.values())]

    pop = pd.read_csv(RAW / "census_nst_est2025.csv", encoding="latin1")
    pop = pop[pop.NAME.isin(STATE_CODES)].assign(state=lambda d: d.NAME.map(STATE_CODES))
    pop = pop.set_index("state")[f"POPESTIMATE{year}"].rename("population")

    states = _eia_sheet("Monthly-States", state_col=True)
    pr = _eia_sheet("Monthly-Ter", state_col=True)
    eia = pd.concat([states, pr[pr.state == "PR"]])
    use = eia[(eia.sector == "total") & (eia.date.dt.year == year)].groupby("state").sales_mwh.sum()

    out = pd.concat([gen, pop, use.rename("retail_sales_mwh")], axis=1).dropna()
    fifty = out.drop(index="PR")  # 50 states + DC
    out.loc["US"] = fifty.sum()
    out["gen_mwh_per_person"] = out.generation_mwh / out.population
    out["use_mwh_per_person"] = out.retail_sales_mwh / out.population
    out = out.reset_index().rename(columns={"index": "state"})
    out.insert(1, "year", year)
    out["date"] = pd.Timestamp(f"{year}-01-01")
    return out


def build_pr_generation_mix(year: int = 2025) -> pd.DataFrame:
    """Puerto Rico net generation by fuel, from the EIA-923 Puerto Rico sheet."""
    path = RAW / f"eia923_{year}.xlsx"
    df = pd.read_excel(path, "Page 1 Puerto Rico", header=6)
    df[EIA923_GEN] = pd.to_numeric(df[EIA923_GEN], errors="coerce")
    names = {"NG": "Natural gas", "RFO": "Fuel oil (heavy)", "DFO": "Diesel", "BIT": "Coal",
             "SUN": "Solar (utility-scale)", "WND": "Wind", "WAT": "Hydro"}
    df["fuel"] = df["Reported\nFuel Type Code"].map(names).fillna("Other")
    out = df.groupby("fuel")[EIA923_GEN].sum().clip(lower=0).rename("generation_mwh").reset_index()
    out["share"] = out.generation_mwh / out.generation_mwh.sum()
    out.insert(0, "year", year)
    out["date"] = pd.Timestamp(f"{year}-01-01")
    return out.sort_values("generation_mwh", ascending=False)


def build_bill_components() -> pd.DataFrame:
    """What a Puerto Rico residential (GRS) customer pays per kWh, October to December 2026.

    Entered by hand from the Energy Bureau's orders, because they are published as PDFs:
    - Base energy charge: final rate order, case NEPR-AP-2023-0003 (April 15, 2026).
    - FCA and PPCA: Resolution and Order, case NEPR-MI-2020-0001 (September 30, 2026).
    - CILT, SUBA and EE: same case, set June 30, 2026, for July 2026 to June 2027.
    A fixed customer charge of $8.00 a month is added on top of these.
    """
    rows = [
        ("Fuel (FCA)", "Fuel burned in the power plants, passed through at cost", 17.3576),
        ("Purchased power (PPCA)", "Power bought from private plants (EcoEléctrica, AES, solar and wind farms)", 4.5090),
        ("Base energy charge", "Running the grid and the plants: LUMA, Genera PR, PREPA", 8.6480),
        ("Subsidies (SUBA)", "Discounts for low-income and other subsidized customers", 1.4338 + 0.0865),
        ("Municipalities (CILT)", "Power given to towns instead of taxes", 0.7386),
        ("Energy efficiency (EE)", "Efficiency programs", 0.0853),
    ]
    out = pd.DataFrame(rows, columns=["component", "what_it_pays_for", "cents_per_kwh"])
    out["share_of_kwh_price"] = out.cents_per_kwh / out.cents_per_kwh.sum()
    out["date"] = pd.Timestamp("2026-10-01")
    return out



def build_us_utility_expenses() -> pd.DataFrame:
    """Revenue and expenses of the major US investor-owned utilities, million USD, by year.

    EIA Electric Power Annual Table 8.3 (FERC Form 1). The page splits the years over
    two tables; leading dots in the labels show the nesting and are stripped here.
    """
    tables = pd.read_html(RAW / "eia_epa_08_03.html")
    parts = [t.set_index("Description") for t in tables if "Description" in t.columns]
    wide = pd.concat([t.reset_index(drop=True) for t in parts], axis=1)
    labels = [str(i).lstrip(".") for i in parts[0].index]
    # Some labels repeat under different parents; name them by position so each row is unique.
    seen = {}
    for i, lab in enumerate(labels):
        seen[lab] = seen.get(lab, 0) + 1
        if seen[lab] > 1 or lab == "Other":
            parent = {"Electric Utility": "expenses", "Other Utility": "expenses", "Other": "production"}[lab]
            labels[i] = f"{lab} ({parent})"
        elif lab in ("Electric Utility", "Other Utility"):
            labels[i] = f"{lab} (revenue)"
    wide.index = labels
    out = wide.reset_index().melt(id_vars="index", var_name="year", value_name="million_usd")
    out = out.rename(columns={"index": "item"})
    out["year"] = out.year.astype(int)
    out["million_usd"] = pd.to_numeric(out.million_usd, errors="coerce")
    out["date"] = pd.to_datetime(out.year.astype(str) + "-01-01")
    return out



def build_energy_burden() -> pd.DataFrame:
    """Average yearly residential electricity bill as a share of median household income.

    Bill: EIA-861M 2025 (residential revenue / customers). Income: ACS 2024 1-year,
    table B19013, the latest published. A rough measure of how heavy the bill is
    for a typical household; it is not the same as the bill of the median household.
    """
    acs = pd.read_csv(RAW / "acs2024_b19013.dat", sep="|", dtype=str)
    acs = acs[acs.GEO_ID.str.match(r"^(0400000US\d\d|0100000US)$")]
    fips = {r.STATE: STATE_CODES[r.NAME] for r in
            pd.read_csv(RAW / "census_nst_est2025.csv", encoding="latin1").itertuples() if r.NAME in STATE_CODES}
    acs["state"] = acs.GEO_ID.map(lambda g: "US" if g == "0100000US" else fips.get(int(g[-2:])))
    inc = acs.dropna(subset=["state"]).set_index("state")["B19013_E001"].astype(float).rename("median_household_income")
    bill = build_state_comparison().set_index("state")["bill_usd_month"]
    out = pd.concat([inc, bill], axis=1, join="inner")
    out["bill_usd_year"] = out.bill_usd_month * 12
    out["burden_pct"] = out.bill_usd_year / out.median_household_income * 100
    out = out.reset_index().rename(columns={"index": "state"})
    out["date"] = pd.Timestamp("2025-01-01")
    return out


def build_power_dependent() -> pd.DataFrame:
    """Medicare beneficiaries who rely on electricity-dependent medical equipment (HHS emPOWER), latest month."""
    df = pd.read_excel(RAW / "hhs_empower_2026.xlsx", "State")
    month = [c for c in df.columns if c.endswith("_Power_Dependent_Devices_DME")][-1].split("_Power")[0]
    out = df[["State", f"{month}_Medicare_Benes", f"{month}_Power_Dependent_Devices_DME"]]
    out.columns = ["state", "medicare_beneficiaries", "power_dependent_device_users"]
    total = out[out.state.isin(set(STATE_CODES.values()) - {"PR"})][["medicare_beneficiaries", "power_dependent_device_users"]].sum()
    out = pd.concat([out, pd.DataFrame([{"state": "US", **total}])], ignore_index=True)
    out["share_pct"] = out.power_dependent_device_users / out.medicare_beneficiaries * 100
    out["date"] = pd.to_datetime(month.replace("_", " "), format="%b %Y")
    return out


def build_world_reliability() -> pd.DataFrame:
    """Hours without power per customer, everyday outages only, for European countries near Puerto Rico's size.

    Europe: CEER Benchmarking Report 7.1 (Nov 2026), Annex 3, Table 21, unplanned SAIDI
    without exceptional events, 2024, minutes (entered by hand from the PDF).
    Puerto Rico, Hawaii and the US: EIA-861 2025, SAIDI without major event days.
    Each regulator defines exceptional or major events its own way, so treat small gaps loosely.
    """
    ceer_2024 = {  # country: (minutes, population in millions, rounded, for context)
        "Kosovo": (2370.60, 1.6), "Georgia": (1447.10, 3.7), "Montenegro": (742.07, 0.6),
        "North Macedonia": (631.00, 1.8), "Bosnia and Herzegovina": (431.62, 3.2), "Moldova": (150.89, 2.4),
        "Ireland": (117.50, 5.4), "Croatia": (114.31, 3.9), "Lithuania": (81.00, 2.9), "Latvia": (71.00, 1.9),
        "Portugal": (69.70, 10.6), "Slovenia": (51.70, 2.1), "Cyprus": (37.00, 1.0), "Switzerland": (10.00, 9.0),
        "Germany": (7.48, 83.5),
    }
    rows = [{"place": k, "source": "CEER 2024", "outage_hours": v[0] / 60, "population_m": v[1]} for k, v in ceer_2024.items()]
    st = build_state_comparison().set_index("state")
    for code, name in (("PR", "Puerto Rico"), ("HI", "Hawaii"), ("US", "US average")):
        rows.append({"place": name, "source": "EIA 2025", "outage_hours": st.at[code, "saidi_no_med"] / 60, "population_m": None})
    out = pd.DataFrame(rows).sort_values("outage_hours", ascending=False)
    out["date"] = pd.Timestamp("2024-01-01")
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
              "state_comparison": build_state_comparison(),
              "generation_per_person": build_generation_per_person(),
              "pr_generation_mix": build_pr_generation_mix(),
              "pr_bill_components": build_bill_components(),
              "us_utility_expenses": build_us_utility_expenses(),
              "energy_burden": build_energy_burden(),
              "power_dependent_medical": build_power_dependent(),
              "world_reliability": build_world_reliability(), **build_preb()}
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
