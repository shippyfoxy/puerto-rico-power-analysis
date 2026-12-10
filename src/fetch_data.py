"""Download the public data this project uses into data/raw/.

Sources
- EIA-861M "sales_revenue.xlsx": monthly revenue, sales, customers and average
  price by sector for every US state and territory, Puerto Rico included.
- EIA-861 annual "Reliability_<year>.xlsx": SAIDI/SAIFI for every US utility
  and PREPA (IEEE standard), used to compare Puerto Rico with the US average.
- EIA-923 (2025, final): net generation for every power plant, Puerto Rico's
  plants on their own sheet. Used for generation per person.
- EIA Electric Power Annual Table 8.3: revenue and expenses of the major US
  investor-owned utilities (from FERC Form 1). Used to compare bill makeup.
- Census ACS 2025 1-year, table B19013 (median household income), every
  state and Puerto Rico (Puerto Rico Community Survey).
- HHS emPOWER 2026 dataset: Medicare beneficiaries who rely on electricity-
  dependent medical equipment, by state and territory.
- Census Bureau population estimates (Vintage 2025) for states and Puerto Rico.
- Puerto Rico Energy Bureau (PREB) performance dashboard, dashboard.energia.pr.gov:
  the CSV exports behind its download buttons (LUMA and Genera PR filings).

Run:  python src/fetch_data.py
"""
import base64
import json
import pathlib
import urllib.error
import urllib.request

RAW = pathlib.Path(__file__).resolve().parent.parent / "data" / "raw"

EIA_URL = "https://www.eia.gov/electricity/data/eia861m/xls/sales_revenue.xlsx"
EIA861_YEARS = range(2021, 2026)  # earlier files use a different header layout
EIA861_URL = "https://www.eia.gov/electricity/data/eia861/{folder}zip/f861{year}.zip"
PREB_DASH = "https://dashboard.energia.pr.gov"
EIA923_URL = "https://www.eia.gov/electricity/data/eia923/xls/f923_2025.zip"
EPA_83_URL = "https://www.eia.gov/electricity/annual/html/epa_08_03.html"
ACS_B19013_URL = ("https://www2.census.gov/programs-surveys/acs/summary_file/2025/"
                  "table-based-SF/data/1YRData/acsdt1y2025-b19013.dat")
EMPOWER_URL = "https://empowerprogram.hhs.gov/2026_HHSemPOWERMapHistoricalDataset.xlsx"
CENSUS_URL = ("https://www2.census.gov/programs-surveys/popest/datasets/2020-2025/"
              "state/totals/NST-EST2025-ALLDATA.csv")

# Download-button ids on the PREB dashboard and what each one returns.
PREB_EXPORTS = {
    "saidi": "Monthly SAIDI (T&D) by region",
    "saifi": "Monthly SAIFI (T&D) by region",
    "caidi": "Monthly CAIDI, system",
    "annual_saidi": "Fiscal-year-to-date SAIDI",
    "annual_saifi": "Fiscal-year-to-date SAIFI",
    "sales": "Monthly sales by customer class (GWh)",
    "peak": "Monthly system peak (MW)",
    "gen_cost": "Cost of generation per customer",
    "system_gen": "Monthly generation by plant",
    "plant_avail": "Plant availability",
    "dg_pv": "Installed rooftop/distributed solar (MW) by region",
    "bess": "Installed battery storage (kWh) by municipality",
    "rps_sales": "Renewable generation as % of sales",
}


def fetch_eia() -> None:
    out = RAW / "eia861m_sales_revenue.xlsx"
    urllib.request.urlretrieve(EIA_URL, out)
    print(f"EIA-861M -> {out.name} ({out.stat().st_size:,} bytes)")


def fetch_eia861_reliability() -> None:
    """Pull just the reliability workbook out of each annual EIA-861 zip."""
    import io
    import zipfile
    for year in EIA861_YEARS:
        for folder in ("archive/", ""):  # the newest year sits outside the archive folder
            try:
                with urllib.request.urlopen(EIA861_URL.format(folder=folder, year=year), timeout=300) as r:
                    blob = r.read()
            except urllib.error.HTTPError:
                continue
            if blob[:2] == b"PK":  # a missing file comes back as an HTML page, not a 404
                break
        else:
            raise RuntimeError(f"EIA-861 {year} not found")
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            name = next(n for n in z.namelist() if n.lower().startswith("reliability"))
            out = RAW / f"eia861_reliability_{year}.xlsx"
            out.write_bytes(z.read(name))
        print(f"EIA-861 {year} -> {out.name}")


def fetch_eia923() -> None:
    """Pull the generation-and-fuel workbook out of the EIA-923 zip."""
    import io
    import zipfile
    with urllib.request.urlopen(EIA923_URL, timeout=300) as r:
        blob = r.read()
    if blob[:2] != b"PK":
        raise RuntimeError("EIA-923 zip not found (got a web page instead)")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = next(n for n in z.namelist() if "Schedules_2_3_4_5" in n)
        out = RAW / "eia923_2025.xlsx"
        out.write_bytes(z.read(name))
    print(f"EIA-923 2025 -> {out.name}")


def fetch_epa_83() -> None:
    out = RAW / "eia_epa_08_03.html"
    urllib.request.urlretrieve(EPA_83_URL, out)
    print(f"EIA Electric Power Annual 8.3 -> {out.name}")


def fetch_simple(url: str, name: str) -> None:
    out = RAW / name
    urllib.request.urlretrieve(url, out)
    print(f"{name} ({out.stat().st_size:,} bytes)")


def fetch_census() -> None:
    out = RAW / "census_nst_est2025.csv"
    urllib.request.urlretrieve(CENSUS_URL, out)
    print(f"Census population -> {out.name}")


def fetch_preb(button: str) -> None:
    """Ask the dashboard's Dash backend for the file a download button returns."""
    body = {
        "output": f"download_{button}.data",
        "outputs": {"id": f"download_{button}", "property": "data"},
        "inputs": [{"id": f"{button}_btn", "property": "n_clicks", "value": 1}],
        "changedPropIds": [f"{button}_btn.n_clicks"],
        "state": [],
    }
    req = urllib.request.Request(
        PREB_DASH + "/_dash-update-component",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        payload = json.load(resp)["response"][f"download_{button}"]["data"]
    content = payload["content"]
    raw = base64.b64decode(content) if payload.get("base64") else content.encode()
    out = RAW / f"preb_{button}.csv"
    out.write_bytes(raw)
    print(f"PREB {button:<12} -> {out.name} ({len(raw):,} bytes)  {PREB_EXPORTS[button]}")


if __name__ == "__main__":
    RAW.mkdir(parents=True, exist_ok=True)
    fetch_eia()
    fetch_eia861_reliability()
    fetch_eia923()
    fetch_census()
    fetch_epa_83()
    fetch_simple(ACS_B19013_URL, "acs2025_b19013.dat")
    fetch_simple(EMPOWER_URL, "hhs_empower_2026.xlsx")
    for button in PREB_EXPORTS:
        fetch_preb(button)
