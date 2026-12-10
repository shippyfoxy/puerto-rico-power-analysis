# Puerto Rico's power: price and reliability, 2014 to 2026

Puerto Rico runs an island grid on imported fuel: it is expensive because of the fuel and unreliable because of the equipment. Households pay more per kWh than in most states, the bill takes a bigger share of income than in any state, and everyday outage time is worse than every state and almost every country in Europe. This project measures both gaps with public data, shows where on the island outages are worst, and tracks how fast people are installing their own solar and batteries. It also includes a small tool that answers plain-English questions about the data using Claude.

This is a rebuild of a Python project I first did in 2025, when I plotted EIA customer counts for Puerto Rico with seaborn. That version mislabeled customer counts as consumption; this one fixes that and goes much further.

**Report (PDF, 19 pages):** [`report/Puerto_Rico_Power_Report.pdf`](report/Puerto_Rico_Power_Report.pdf)

![Report cover](report/pages/page-01.png)

## What the data shows

**1. Price.** In 2025 the average residential price in Puerto Rico was 24.6 cents per kWh, against a US average of 17.2 cents, about 43% higher. Over 2015 to 2025 the premium ranged from 42% to 88%, peaking in 2022, the year fuel prices spiked worldwide.

**2. Outage time.** Excluding major event days such as hurricanes, a Puerto Rico customer averaged about 36 hours without power in 2025, against about 2.1 hours for a US customer: roughly 17 times as much. That figure was 26 hours in 2021, so day-to-day reliability has gotten worse, not better. Including major events, 2022 (Hurricane Fiona) reached about 199 hours per customer.

**3. Regions.** On LUMA's own grid metric, the island averaged 27.6 outage hours per customer in fiscal year 2026 (July 2025 to June 2026), the highest since LUMA took over in June 2021. The gap between regions is large: Utuado had 61.5 hours and Guayama 11.9. Vega Baja more than doubled, from 14.9 hours in FY2022 to 39.2 in FY2026.

![Outage hours vs every US state](report/pages/page-10.png)

**4. Solar and batteries.** Installed distributed solar grew from 160 MW in June 2019 to 1,666 MW in September 2026, about ten times as much. Installed battery storage went from 401 MWh in June 2021 to 3,155 MWh. For a sense of scale, the system's peak demand over the last 12 months was 3,207 MW (solar capacity and peak demand are not the same thing, but it shows the size of the shift).

**5. Against the states.** On price, only 8 states pay more per kWh than Puerto Rico (Hawaii is highest at 40.4¢). On reliability, Puerto Rico's 36 outage hours are about 4 times West Virginia's 8.3, the worst state. All measures are per customer or per kWh, so state size does not skew the comparison.

**6. More KPIs in the report.** A Puerto Rico home used 460 kWh a month in 2025, about half of a US home's 874, yet its bill ($113) was 75% of the US bill ($151). Outages are mostly a frequency problem: 15.5 a year per customer against 1.1 in the US, while each one lasts about 20% longer (139 vs 116 minutes). On the supply side, only about half of power plant capacity is ready to run at any time, and utility-scale renewables supplied under 3% of sales (Law 17-2019 had aimed for 40% by 2025; Act 1-2025 dropped that interim goal).

**7. What is in the bill.** For October to December 2026 the Energy Bureau set the standard residential price at 32.86¢ per kWh plus an $8 monthly charge. Fuel (17.36¢) and power bought from private plants (4.51¢) make up 67% of the price per kWh, and both are passed through at cost. The base charge that pays for running the grid and the plants is 8.65¢, or 26%. For a home using 460 kWh, that is a $159 bill, $80 of it fuel.

**8. Against US utilities.** At the major US investor-owned utilities, fuel and purchased power were about 29% of 2025 electric revenue (EIA Electric Power Annual Table 8.3), against 67% of the Puerto Rico price. That is roughly 4¢ per kWh in the US against 21.9¢ in Puerto Rico. US utilities kept about 19% of revenue as operating income.

**9. Share of income.** The average 2025 home bill was 4.7% of Puerto Rico's median household income ($29,272, ACS 2025), against 2.1% in the US and 3.4% in Mississippi, the highest state. At the Oct to Dec 2026 rate a typical bill would take about 6.5%.

**10. Against the world.** Among the European countries in the regulators' 2024 benchmark (CEER), only Kosovo (39.5 hours) loses more time to everyday outages than Puerto Rico (36). Countries of similar size such as Lithuania, Ireland and Croatia lose about two hours or less.

**11. The human cost.** Hurricane Maria was linked to 2,975 deaths (GWU, 2018) and caused the second largest blackout in recorded history (3.4 billion customer-hours, Rhodium Group). The island went fully or almost fully dark twice in four months without a storm (Dec 31, 2024 and Apr 16, 2025). 40,789 Medicare patients in Puerto Rico rely on electricity-dependent medical equipment (HHS emPOWER, Nov 2026), 5.2% of beneficiaries against 4.4% in the US.

**12. Generation per person.** In 2025 Puerto Rico's plants produced 5.1 MWh per resident against 12.9 for the US, and residents used 5.4 MWh against 11.9, the lowest use per person of the 50 states, DC and Puerto Rico. 97% of Puerto Rico's generation came from natural gas, fuel oil, coal and diesel.

The report pages are built by `report/build_report.py` straight from the database, so every figure refreshes with the data. Exploratory charts are in [`charts/`](charts) and the full analysis, with every number printed, is in [`notebooks/analysis.ipynb`](notebooks/analysis.ipynb).

## Data sources

| Source | What it provides |
|---|---|
| [EIA-861M](https://www.eia.gov/electricity/data/eia861m/) `sales_revenue.xlsx` | Monthly revenue, sales, customers and average price by sector, for Puerto Rico and the US |
| [EIA-861](https://www.eia.gov/electricity/data/eia861/) Reliability files, 2021 to 2025 | Annual SAIDI and SAIFI for every US utility and for PREPA, IEEE standard |
| [EIA-923](https://www.eia.gov/electricity/data/eia923/) 2025 | Net generation for every power plant, Puerto Rico included |
| [EIA Electric Power Annual Table 8.3](https://www.eia.gov/electricity/annual/html/epa_08_03.html) | Revenue and expenses of the major US investor-owned utilities (FERC Form 1) |
| [Census ACS 2025 1-year, table B19013](https://www2.census.gov/programs-surveys/acs/summary_file/2025/table-based-SF/) | Median household income for every state and Puerto Rico |
| [HHS emPOWER Map dataset](https://empowerprogram.hhs.gov/) 2026 | Medicare patients who rely on electricity-dependent medical equipment |
| [CEER Benchmarking Report 7.1](https://www.ceer.eu/) (Nov 2026), Annex 3 Table 21 | Everyday outage minutes for European countries, 2024 (entered by hand from the PDF) |
| GWU Milken Institute (2018), Rhodium Group (2018), NPR and PBS reporting | Hurricane Maria deaths, blackout size, the 2024 and 2025 island-wide blackouts |
| [Census Bureau population estimates](https://www2.census.gov/programs-surveys/popest/datasets/2020-2025/state/totals/), Vintage 2025 | Population of every state and Puerto Rico |
| Energy Bureau rate orders, cases NEPR-AP-2023-0003 and NEPR-MI-2020-0001 | The parts of the residential price per kWh, Oct to Dec 2026 (entered by hand from the PDF orders in `src/build_dataset.py`) |
| [Puerto Rico Energy Bureau performance dashboard](https://dashboard.energia.pr.gov) | LUMA's monthly SAIDI and SAIFI by region, sales by class, peak demand, distributed solar, batteries, generation by plant |

All of it is public. `src/fetch_data.py` downloads everything; nothing is checked in from a manual download.

## Caveats

- **Two outage measures.** EIA's numbers for Puerto Rico come from the PREPA filing and include outages caused by generation shortfalls. LUMA's regional numbers on the Energy Bureau dashboard cover grid-caused outages as LUMA reports them, so they are lower. The project never mixes the two in one comparison.
- **The US average** is a customer-weighted average of the utilities that report to EIA, which is how EIA summarizes national reliability.
- **Price** is revenue divided by kWh sold, so it reflects everything on the bill (base rate, fuel and purchased power adjustments, riders), not just the posted rate. In months when sales collapse, like after Hurricane Maria in 2017, it spikes.
- **Generation** counts plants of 1 MW and up, so rooftop solar is not in it for any state. EIA says its Puerto Rico plant data may be incomplete, and the reported total is slightly below sales, so Puerto Rico's true generation is somewhat higher.
- **World comparison.** European regulators exclude "exceptional events" by their own rules and EIA uses IEEE major event days, so small gaps between places are not meaningful. The large ones are.
- **Share of income** divides the average bill by median income, a rough measure, not any one household's share.
- **Preliminary data.** The most recent months from both EIA and LUMA are preliminary and can be revised.
- **Pre-LUMA values** (June 2019 to May 2021) on the dashboard were reported by PREPA and may use a different method.

## Ask the data questions

`ask/ask.py` lets you ask questions in plain English. Claude gets a description of each table, writes SQL, runs it through a single read-only tool against the local DuckDB file, and answers with the numbers that came back. Every query is printed so you can check the work.

Questions it is built for:

- Which LUMA region improved the most between FY2022 and FY2026?
- How did the residential price in Puerto Rico compare with the US in the summer of 2022?
- Which municipalities added the most battery storage in the last year?
- What share of electricity sales came from renewables in 2025?

The tool can only run `SELECT` queries, caps results at 200 rows, and tells Claude to answer only from query results.

## How AI was used

I rebuilt this project with Claude Code as a pair programmer. I set the questions, chose what to compare and checked the numbers against the source files. Claude helped find the Energy Bureau's data export, write the download and cleaning scripts, and draft the charts and this write-up. The Q&A tool uses the Claude API (`claude-opus-5-5`) at run time.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python src/fetch_data.py       # downloads into data/raw/
python src/build_dataset.py    # writes data/processed/*.csv and data/pr_power.duckdb
jupyter notebook notebooks/analysis.ipynb
python report/build_report.py  # needs Google Chrome; writes the PDF

# optional, for the Q&A tool
ant auth login                 # or set ANTHROPIC_API_KEY
python ask/ask.py
```

## Project layout

```
src/fetch_data.py       download EIA and Energy Bureau data
src/build_dataset.py    clean into tidy tables + DuckDB
notebooks/analysis.ipynb  analysis and exploratory charts
report/build_report.py  designed 19-page PDF report (LinkedIn carousel size)
charts/                 exported charts
data/processed/         cleaned CSVs (checked in)
ask/ask.py              plain-English Q&A over the data
legacy/energy_analysis.py  the original 2025 script
```

## Copyright

© 2026 Eduardo Bonilla. All rights reserved. The report, analysis, writing and design are my own work. The underlying data comes from the public sources listed above. You may share the report unchanged with credit to the author.
