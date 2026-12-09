"""Download the public data this project uses into data/raw/.

Sources
- EIA-861M "sales_revenue.xlsx": monthly revenue, sales, customers and average
  price by sector for every US state and territory, Puerto Rico included.
- EIA-861 annual "Reliability_<year>.xlsx": SAIDI/SAIFI for every US utility
  and PREPA (IEEE standard), used to compare Puerto Rico with the US average.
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
    for button in PREB_EXPORTS:
        fetch_preb(button)
