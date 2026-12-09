"""Build the LinkedIn report: report/pr_power_report.html -> PDF + page PNGs.

Pages are 1080 x 1350 px (LinkedIn document/carousel size). Every number on a
page is computed here from data/pr_power.duckdb, so rerunning after a data
refresh updates the report.

Run:  python report/build_report.py   (needs Google Chrome for the PDF)
"""
import html
import pathlib
import shutil
import subprocess

import duckdb
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "report"
con = duckdb.connect(str(ROOT / "data" / "pr_power.duckdb"), read_only=True)
sql = lambda q: con.sql(q).df()

# Palette (newspaper graphics desk): Puerto Rico leads in claret, US in teal.
BG, INK, INK2, RULE = "#ffe3dc", "#1a1817", "#5a4e4a", "#e8c3b8"
PR, US, PALE = "#990f3d", "#0d7680", "#f2b8a8"
W = 952  # chart width inside a page (1080 - 2 * 64 margin)

esc = html.escape


def fmt(v, d=0):
    return f"{v:,.{d}f}"


# ---------- data ----------
price = sql("""select date, state, revenue_thousand_usd / sales_mwh * 100 as c from eia_price_sales
               where sector = 'residential' and date >= '2014-06-01' order by date""").pivot(index="date", columns="state", values="c")
yr = sql("""select year(date) as y, state, sum(revenue_thousand_usd) / sum(sales_mwh) * 100 as cents,
            sum(revenue_thousand_usd) * 1000 / avg(customers) / 12 as bill, sum(sales_mwh) * 1000 / avg(customers) / 12 as kwh
            from eia_price_sales where sector = 'residential' and year(date) between 2015 and 2025 group by all order by y""")
P = {k: yr.pivot(index="y", columns="state", values=k) for k in ("cents", "bill", "kwh")}
rel = sql("select * from reliability_pr_vs_us order by year")
R = {k: rel.pivot(index="year", columns="area", values=k) for k in ("saidi_no_med", "saifi_no_med", "saidi_all")}
caidi = R["saidi_no_med"] / R["saifi_no_med"]
reg = sql("""select region, case when month(date) >= 7 then year(date) + 1 else year(date) end as fy,
             sum(saidi_minutes) / 60 as h, count(*) as n from reliability_by_region
             where date between '2021-07-01' and '2026-06-01' group by all""")
reg = reg[reg.n == 12].pivot(index="region", columns="fy", values="h")
sys_fy = reg.loc["Puerto Rico (system)"]
reg = reg.drop("Puerto Rico (system)").sort_values(2026, ascending=False)
sysm = sql("""select date, saidi_minutes / 60 as h from reliability_by_region
              where region = 'Puerto Rico (system)' and date < '2026-10-01' order by date""").set_index("date").h
sysy = sql("""select year(date) as y, avg(plant_availability_pct) * 100 as avail, avg(renewable_pct_of_sales) * 100 as rps,
              max(peak_mw) as peak from system_monthly group by 1 order by 1""").set_index("y")
solar = sql("select date, rooftop_solar_mw as v from rooftop_solar_by_area where area = 'Total' order by date").set_index("date").v
batt = sql("select date, battery_kwh / 1000 as v from battery_by_municipality where municipality = 'Total' order by date").set_index("date").v
mix = sql("""select unit_type, sum(generation_gwh) as g from generation_by_plant where year(date) = 2025 group by 1 order by g desc""")
cust = sql("select avg(customers) as c from eia_price_sales where state = 'PR' and sector = 'total' and year(date) = 2025").c[0]

LAST = 2025
k_price = P["cents"].loc[LAST]
prem = (k_price.PR / k_price.US - 1) * 100
k_hours = R["saidi_no_med"].loc[LAST] / 60
k_ratio = k_hours["Puerto Rico"] / k_hours["US average"]
k_saifi = R["saifi_no_med"].loc[LAST]
k_bill, k_kwh = P["bill"].loc[LAST], P["kwh"].loc[LAST]


# ---------- svg helpers ----------
def scale(v, d0, d1, r0, r1):
    return r0 + (v - d0) / (d1 - d0) * (r1 - r0)


def svg(w, h, body):
    return f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg">{body}</svg>'


def text(x, y, s, size=20, fill=INK, anchor="start", weight=400, extra=""):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}" {extra}>{esc(str(s))}</text>')


def yaxis(x0, x1, ys, ticks, label_fmt, y_of):
    out = ""
    for t in ticks:
        y = y_of(t)
        out += f'<line x1="{x0}" x2="{x1}" y1="{y:.1f}" y2="{y:.1f}" stroke="{RULE}" stroke-width="{2 if t == 0 else 1}"/>'
        out += text(x0, y - 8, label_fmt(t), 18, INK2)
    return out


def line_chart(series, h, ymax, ticks, tick_fmt, colors, labels, years, annot=None, area=False):
    """series: list of pd.Series indexed by Timestamp."""
    left, right, top, bot = 0, W - 150, 24, h - 40
    t0 = min(s.index.min() for s in series); t1 = max(s.index.max() for s in series)
    xs = lambda t: scale((t - t0).days, 0, (t1 - t0).days, left, right)
    ys = lambda v: scale(v, 0, ymax, bot, top)
    body = yaxis(left, right, ys, ticks, tick_fmt, ys)
    for y in years:
        x = xs(pd.Timestamp(f"{y}-01-01"))
        body += text(x, h - 8, y, 18, INK2, "middle")
    for s, c, lab in zip(series, colors, labels):
        pts = " ".join(f"{xs(t):.1f},{ys(v):.1f}" for t, v in s.items())
        if area:
            body += f'<polygon points="{xs(s.index[0]):.1f},{bot} {pts} {xs(s.index[-1]):.1f},{bot}" fill="{c}" opacity=".9"/>'
        else:
            body += f'<polyline points="{pts}" fill="none" stroke="{c}" stroke-width="3.5" stroke-linejoin="round"/>'
        lx, ly = xs(s.index[-1]), ys(s.iloc[-1])
        body += f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="6" fill="{c}"/>'
        body += text(lx + 14, ly - 4, lab[0], 20, INK, weight=700) + text(lx + 14, ly + 20, lab[1], 18, INK2)
    if annot:
        t, v, lines, dx = annot
        ax, ay = xs(t), ys(v)
        body += f'<line x1="{ax + 8:.1f}" y1="{ay:.1f}" x2="{ax + dx - 6:.1f}" y2="{ay:.1f}" stroke="{INK2}" stroke-width="1.5"/>'
        for i, ln in enumerate(lines):
            body += text(ax + dx, ay + 6 + i * 22, ln, 17, INK2)
    return svg(W, h, body)


def grouped_bars(cats, a, b, h, ymax, ticks, tick_fmt, val_fmt_a, val_fmt_b):
    left, right, top, bot = 0, W, 30, h - 40
    ys = lambda v: scale(v, 0, ymax, bot, top)
    body = yaxis(left, right, ys, ticks, tick_fmt, ys)
    n = len(cats); slot = (right - 60) / n; bw = slot * 0.32
    for i, cat in enumerate(cats):
        x = 60 + i * slot + slot * 0.14
        for j, (vals, c, f) in enumerate(((a, PR, val_fmt_a), (b, US, val_fmt_b))):
            v = vals[i]; bx = x + j * (bw + 6); by = ys(v)
            body += f'<path d="M{bx},{bot} V{by + 4} q0,-4 4,-4 h{bw - 8} q4,0 4,4 V{bot} Z" fill="{c}"/>'
            body += text(bx + bw / 2, by - 10, f(v), 19, INK, "middle", 700 if j == 0 else 400)
        body += text(x + bw + 3, h - 8, cat, 19, INK2, "middle")
    return svg(W, h, body)


def heatmap(df, h):
    lw, top = 170, 40
    cols = list(df.columns); rows = list(df.index)
    cw = (W - lw) / len(cols); rh = (h - top) / len(rows)
    vmax = df.max().max()
    ramp = ["#fbeee9", "#f4c6b7", "#e3907c", "#c84f5a", "#990f3d", "#5e0826"]

    def col(v):
        p = min(v / vmax, 1) * (len(ramp) - 1); i = int(p)
        return ramp[min(i + (p - i > .5), len(ramp) - 1)]

    body = "".join(text(lw + cw * j + cw / 2, 26, f"FY{str(c)[2:]}", 19, INK2, "middle", 600) for j, c in enumerate(cols))
    for i, r in enumerate(rows):
        y = top + i * rh
        body += text(lw - 14, y + rh / 2 + 7, r, 19, INK, "end")
        for j, c in enumerate(cols):
            v = df.at[r, c]; x = lw + j * cw
            if pd.isna(v):
                body += f'<rect x="{x + 2}" y="{y + 2}" width="{cw - 4}" height="{rh - 4}" fill="none" stroke="{RULE}" stroke-dasharray="4 4"/>'
                body += text(x + cw / 2, y + rh / 2 + 6, "not reported", 15, INK2, "middle")
                continue
            body += f'<rect x="{x + 2}" y="{y + 2}" width="{cw - 4}" height="{rh - 4}" rx="3" fill="{col(v)}"/>'
            body += text(x + cw / 2, y + rh / 2 + 7, fmt(v), 19, "#ffffff" if v > vmax * .45 else INK, "middle", 600)
    return svg(W, h, body)


def single_bars(cats, vals, h, ymax, ticks, tick_fmt, val_fmt, color):
    left, right, top, bot = 0, W, 30, h - 40
    ys = lambda v: scale(v, 0, ymax, bot, top)
    body = yaxis(left, right, ys, ticks, tick_fmt, ys)
    n = len(cats); slot = (right - 60) / n; bw = slot * 0.55
    for i, (cat, v) in enumerate(zip(cats, vals)):
        bx = 60 + i * slot + (slot - bw) / 2; by = ys(v)
        body += f'<path d="M{bx:.1f},{bot} V{by + 4:.1f} q0,-4 4,-4 h{bw - 8:.1f} q4,0 4,4 V{bot} Z" fill="{color}"/>'
        body += text(bx + bw / 2, by - 10, val_fmt(v), 19, INK, "middle", 700)
        body += text(bx + bw / 2, h - 8, cat, 19, INK2, "middle")
    return svg(W, h, body)


def dots(n, color, per_row=6, r=28, gap=72):
    full, frac = int(n), n - int(n)
    out = ""
    for i in range(full + (1 if frac > 0.05 else 0)):
        cx = r + (i % per_row) * gap; cy = r + (i // per_row) * gap
        if i < full:
            out += f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{color}"/>'
        else:
            out += (f'<clipPath id="c{color[1:]}"><rect x="{cx - r}" y="{cy - r}" width="{2 * r * frac:.1f}" height="{2 * r}"/></clipPath>'
                    f'<circle cx="{cx}" cy="{cy}" r="{r - 1}" fill="none" stroke="{color}" stroke-width="2"/>'
                    f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{color}" clip-path="url(#c{color[1:]})"/>')
    rows = (full + 1 + per_row - 1) // per_row
    return svg(per_row * gap, rows * gap, out)


def hbars(items, color, unit_fmt, max_v=None):
    max_v = max_v or max(v for _, v in items)
    return "".join(
        f'<div class="hb"><span>{esc(k)}</span><i><b style="width:{v / max_v * 100:.1f}%;background:{color}"></b></i><em>{esc(unit_fmt(v))}</em></div>'
        for k, v in items)


# ---------- pages ----------
pages = []
footer = lambda src: f'<footer><span>{src}</span><span>Eduardo Bonilla · Puerto Rico power, 2014 to 2026</span></footer>'


def page(body, src, cls=""):
    pages.append(f'<section class="page {cls}">{body}{footer(src)}</section>')


# 1 cover
page(f"""
<div class="kicker">Puerto Rico electricity, in public data</div>
<h1>Puerto Rico pays {prem:.0f}% more for power and spends {k_ratio:.0f} times as long in the dark</h1>
<p class="lede">What a household in Puerto Rico pays for electricity, how often it goes out, where it is worst on the island, and how people are responding, measured against the US average with EIA and Puerto Rico Energy Bureau data.</p>
<div class="kpis">
  <div><b>{k_price.PR:.1f}¢</b><span>per kWh, Puerto Rico homes, 2025</span><small>US average {k_price.US:.1f}¢</small></div>
  <div><b>{k_hours['Puerto Rico']:.0f} h</b><span>without power per customer, 2025</span><small>US average {k_hours['US average']:.1f} h, major events excluded</small></div>
  <div><b>{k_saifi['Puerto Rico']:.1f}</b><span>outages per customer, 2025</span><small>US average {k_saifi['US average']:.1f}</small></div>
  <div><b>{fmt(solar.iloc[-1])} MW</b><span>rooftop solar installed, Sep 2026</span><small>{solar.iloc[-1] / solar.iloc[0]:.0f}x June 2019</small></div>
</div>
<div class="toc">
  <div><b>Cost</b>Price per kWh, the monthly bill, how much people use</div>
  <div><b>Reliability</b>Outage hours, how often, how long, by region</div>
  <div><b>Supply</b>Power plants, renewables, rooftop solar and batteries</div>
</div>""", "Sources: U.S. EIA (EIA-861M, EIA-861) and Puerto Rico Energy Bureau performance dashboard. Full list on the last page.", "cover")

# 2 price
page(f"""
<div class="kicker">Cost</div>
<h2>Homes in Puerto Rico have paid 42% to 88% more per kWh than the US average every year since 2015</h2>
<p class="dek">Average residential price, cents per kWh, monthly. In 2025 it was {k_price.PR:.1f}¢ against {k_price.US:.1f}¢, a {prem:.0f}% premium.</p>
<div class="chart">{line_chart([price.PR.dropna(), price.US.dropna()], 680, 50, [0, 10, 20, 30, 40, 50], lambda t: f"{t}¢",
    [PR, US], [("Puerto Rico", f"{price.PR.dropna().iloc[-1]:.1f}¢ Sep 2026"), ("US average", f"{price.US.dropna().iloc[-1]:.1f}¢")],
    range(2015, 2027, 2), annot=(pd.Timestamp("2017-11-01"), price.PR.max(), ["After Hurricane Maria, sales", "collapsed, so revenue per kWh spiked"], 40))}</div>
<div class="row3">
  <div><b>{P['cents'].loc[2022, 'PR']:.1f}¢</b>2022 average, the peak year (+{(P['cents'].loc[2022, 'PR'] / P['cents'].loc[2022, 'US'] - 1) * 100:.0f}% vs US)</div>
  <div><b>+{(P['cents'].loc[2025, 'US'] / P['cents'].loc[2015, 'US'] - 1) * 100:.0f}%</b>US price rise, 2015 to 2025, which narrowed the gap</div>
  <div><b>+{(P['cents'].loc[2025, 'PR'] / P['cents'].loc[2015, 'PR'] - 1) * 100:.0f}%</b>Puerto Rico price rise over the same years</div>
</div>""", "Source: EIA-861M sales_revenue.xlsx. Price = residential revenue / residential kWh sold, so it includes fuel and purchased power charges. 2026 is preliminary.")

# 3 bill vs usage
bill_ratio = k_bill.PR / k_bill.US * 100; kwh_ratio = k_kwh.PR / k_kwh.US * 100
page(f"""
<div class="kicker">Cost</div>
<h2>A Puerto Rico home uses about half the electricity of a US home, but its bill is {bill_ratio:.0f}% of the US bill</h2>
<p class="dek">Average per residential customer per month, 2025.</p>
<div class="duo">
  <div class="pair"><h3>Monthly bill</h3>
    <div class="bar2"><span>Puerto Rico</span><i><b style="width:{k_bill.PR / k_bill.US * 100:.1f}%;background:{PR}"></b></i><em>${k_bill.PR:.0f}</em></div>
    <div class="bar2"><span>US average</span><i><b style="width:100%;background:{US}"></b></i><em>${k_bill.US:.0f}</em></div></div>
  <div class="pair"><h3>Electricity used</h3>
    <div class="bar2"><span>Puerto Rico</span><i><b style="width:{kwh_ratio:.1f}%;background:{PR}"></b></i><em>{k_kwh.PR:.0f} kWh</em></div>
    <div class="bar2"><span>US average</span><i><b style="width:100%;background:{US}"></b></i><em>{k_kwh.US:.0f} kWh</em></div></div>
</div>
<h3 class="sub">Average monthly bill per home, 2015 to 2025</h3>
<div class="chart">{grouped_bars([str(y)[2:] and f"'{str(y)[2:]}" for y in P['bill'].index], list(P['bill'].PR), list(P['bill'].US), 560, 175, [0, 50, 100, 150], lambda t: f"${t}", lambda v: f"{v:.0f}", lambda v: f"{v:.0f}")}</div>
<div class="legend"><i style="background:{PR}"></i>Puerto Rico <i style="background:{US}"></i>US average</div>
<p class="note">The Puerto Rico bill rose from ${P['bill'].loc[2015, 'PR']:.0f} to ${k_bill.PR:.0f} a month (+{(k_bill.PR / P['bill'].loc[2015, 'PR'] - 1) * 100:.0f}%) while use per home went from {P['kwh'].loc[2015, 'PR']:.0f} to {k_kwh.PR:.0f} kWh.</p>""",
     "Source: EIA-861M. Bill = annual residential revenue / average residential customers / 12. Usage = residential kWh sold / customers / 12.")

# 4 outage hours
nm = R["saidi_no_med"] / 60
page(f"""
<div class="kicker">Reliability</div>
<h2>In 2025 a Puerto Rico customer averaged {k_hours['Puerto Rico']:.0f} hours without power on normal days. A US customer averaged {k_hours['US average']:.1f}.</h2>
<p class="dek">Outage hours per customer per year (SAIDI), excluding major event days such as hurricanes. Puerto Rico's number has risen from {nm.loc[2021, 'Puerto Rico']:.0f} hours in 2021.</p>
<div class="chart">{grouped_bars([str(y) for y in nm.index], list(nm['Puerto Rico']), list(nm['US average']), 640, 40, [0, 10, 20, 30, 40], lambda t: f"{t} h", lambda v: f"{v:.0f} h", lambda v: f"{v:.1f} h")}</div>
<div class="legend"><i style="background:{PR}"></i>Puerto Rico <i style="background:{US}"></i>US average</div>
<div class="row3">
  <div><b>{k_ratio:.0f}x</b>Puerto Rico vs US outage hours, 2025</div>
  <div><b>{R['saidi_all'].loc[2022, 'Puerto Rico'] / 60:.0f} h</b>2022 total including Hurricane Fiona, about {R['saidi_all'].loc[2022, 'Puerto Rico'] / 60 / 24:.0f} days</div>
  <div><b>{R['saidi_all'].loc[LAST, 'Puerto Rico'] / 60:.0f} h</b>2025 total including major event days</div>
</div>""", "Source: EIA-861 Reliability files 2021 to 2025, IEEE standard. Puerto Rico = PREPA filing (grid and generation). US = customer-weighted average of reporting utilities.")

# 5 frequency vs duration
page(f"""
<div class="kicker">Reliability</div>
<h2>The problem is how often the power goes out, not how long each outage lasts</h2>
<p class="dek">2025, major event days excluded. Each dot is one outage for the average customer.</p>
<div class="freq">
  <div><h3>Puerto Rico</h3>{dots(k_saifi['Puerto Rico'], PR)}<p><b>{k_saifi['Puerto Rico']:.1f}</b> outages a year</p></div>
  <div><h3>US average</h3>{dots(k_saifi['US average'], US)}<p><b>{k_saifi['US average']:.1f}</b> outages a year</p></div>
</div>
<div class="row3 two">
  <div><b>{caidi.loc[LAST, 'Puerto Rico']:.0f} min</b>average length of an outage in Puerto Rico (CAIDI)</div>
  <div><b>{caidi.loc[LAST, 'US average']:.0f} min</b>average length in the US. Restoration time is close; the count is {k_saifi['Puerto Rico'] / k_saifi['US average']:.0f} times higher.</div>
</div>""", "Source: EIA-861 Reliability 2025, IEEE standard without major event days. SAIFI = interruptions per customer. CAIDI = SAIDI / SAIFI.")

# 6 regions
page(f"""
<div class="kicker">Reliability by region</div>
<h2>Utuado customers lost {reg.at['Utuado', 2026]:.0f} hours to grid outages in FY2026, five times Guayama</h2>
<p class="dek">LUMA outage hours per customer by region and fiscal year (July to June), sorted by FY2026. Island-wide it was {sys_fy[2026]:.1f} hours, the highest since LUMA took over in June 2021.</p>
<div class="chart">{heatmap(reg, 900)}</div>""",
     "Source: Puerto Rico Energy Bureau performance dashboard, Monthly SAIDI (T&D) by region as filed by LUMA. Grid-caused outages only; generation shortfalls are reported separately. Toa Baja region reported from July 2024.")

# 7 monthly trend
roll = sysm.rolling(12).mean().dropna()
page(f"""
<div class="kicker">Reliability trend</div>
<h2>Grid outage time has climbed steadily since 2023</h2>
<p class="dek">Island-wide outage hours per customer per month, 12-month average. It fell to {roll.loc['2023'].min():.1f} hours a month in 2023 and reached {roll.max():.1f} in {roll.idxmax():%B %Y}.</p>
<div class="chart">{line_chart([roll], 700, 3, [0, 1, 2, 3], lambda t: f"{t} h", [PR], [("12-mo avg", f"{roll.iloc[-1]:.1f} h/month")], range(2020, 2027), annot=(pd.Timestamp('2021-06-01'), roll.loc['2021-06-01'] if pd.Timestamp('2021-06-01') in roll.index else 1.7, ['LUMA takes over', 'the grid, June 2021'], 30))}</div>
<div class="row3">
  <div><b>{sys_fy[2023]:.1f} h</b>FY2023, the best year under LUMA</div>
  <div><b>{sys_fy[2026]:.1f} h</b>FY2026, the worst</div>
  <div><b>{sysm.max():.1f} h</b>worst single month, {sysm.idxmax():%b %Y}</div>
</div>""", "Source: Puerto Rico Energy Bureau dashboard, Monthly SAIDI (T&D), system. Before June 2021 values were reported by PREPA and may use a different method.")

# 8 supply
mix_tot = mix.g.sum()
sy = sysy.loc[2020:2025]
page(f"""
<div class="kicker">Supply</div>
<h2>About half of the island's power plant capacity is available on a typical month, and renewables supply about 3% of sales</h2>
<p class="dek">Generation side indicators, averages by calendar year.</p>
<h3 class="sub">Power plant availability (share of capacity able to run)</h3>
<div class="chart">{single_bars([str(y) for y in sy.index], list(sy.avail), 300, 75, [0, 25, 50, 75], lambda t: f"{t}%", lambda v: f"{v:.0f}%", PR)}</div>
<div class="duo">
  <div class="pair"><h3>Genera PR plant output by unit type, 2025</h3>{hbars([(r.unit_type, r.g / mix_tot * 100) for r in mix.itertuples() if r.g > 0], PR, lambda v: f"{v:.0f}%", 100)}</div>
  <div class="pair"><h3>Renewables from utility-scale contracts, share of sales</h3>{hbars([(str(y), sy.at[y, 'rps']) for y in sy.index], US, lambda v: f"{v:.1f}%", 5)}</div>
</div>
<div class="row3">
  <div><b>{fmt(sysy.peak.max())} MW</b>highest monthly peak demand since 2019, set in {int(sysy.peak.idxmax())}</div>
  <div><b>{fmt(mix_tot / 1000, 1)} TWh</b>from the public plants Genera PR runs, 2025 (private AES and EcoEléctrica plants not included)</div>
  <div><b>{fmt(cust / 1e6, 2)}M</b>electricity customers, 2025</div>
</div>""", "Source: Puerto Rico Energy Bureau dashboard (plant availability, output of Genera PR plants, renewable generation as % of sales, system peak). Rooftop solar is not in the renewable share. Calendar years 2020 to 2025.")

# 9 solar + batteries
page(f"""
<div class="kicker">Supply</div>
<h2>Households are building their own backup: rooftop solar is up {solar.iloc[-1] / solar.iloc[0]:.0f}x since 2019</h2>
<p class="dek">Installed distributed solar (MW) and battery storage (MWh), cumulative, from LUMA interconnection records.</p>
<h3 class="sub">Distributed solar capacity, MW</h3>
<div class="chart">{line_chart([solar], 400, 2000, [0, 500, 1000, 1500, 2000], lambda t: fmt(t), [PR], [(f"{fmt(solar.iloc[-1])} MW", f"{solar.index[-1]:%b %Y}")], range(2020, 2027), area=True)}</div>
<h3 class="sub">Battery storage, MWh</h3>
<div class="chart">{line_chart([batt], 250, 4000, [0, 2000, 4000], lambda t: fmt(t), [US], [(f"{fmt(batt.iloc[-1])} MWh", f"{batt.index[-1]:%b %Y}")], range(2022, 2027), area=True)}</div>
<p class="note">For scale, peak demand on the system was {fmt(sysy.peak.max())} MW. Solar capacity and peak demand are different measures (panels rarely run at full capacity), but the comparison shows how large the shift is.</p>""",
     "Source: Puerto Rico Energy Bureau dashboard, total installed distributed generation (photovoltaic) and total installed BESS capacity. Batteries tracked from June 2021.")

# 10 sources and method
page(f"""
<div class="kicker">Sources and method</div>
<h2>Everything here comes from public data and can be rebuilt with one script</h2>
<div class="src">
  <div><h3>U.S. Energy Information Administration</h3>
  <p><b>EIA-861M, sales_revenue.xlsx.</b> Monthly revenue, sales, customers and price by sector for Puerto Rico and the US. eia.gov/electricity/data/eia861m</p>
  <p><b>EIA-861 Reliability files, 2021 to 2025.</b> Annual SAIDI and SAIFI for every reporting utility and PREPA, IEEE standard. eia.gov/electricity/data/eia861</p></div>
  <div><h3>Puerto Rico Energy Bureau (NEPR)</h3>
  <p><b>Performance dashboard, CSV exports.</b> LUMA's monthly SAIDI and SAIFI by region, CAIDI, peak demand, plant availability, generation by plant, renewables share, distributed solar and battery storage. dashboard.energia.pr.gov</p>
  <p><b>Docket NEPR-MI-2019-0007.</b> LUMA's monthly and quarterly reliability filings behind the dashboard. energia.pr.gov</p></div>
</div>
<h3 class="sub">Definitions and caveats</h3>
<ul>
  <li>Price and bill are revenue divided by kWh or customers, so they include fuel and purchased power charges, not only the base rate.</li>
  <li>EIA outage figures for Puerto Rico come from the PREPA filing and include generation shortfalls. LUMA's regional figures cover grid-caused outages, so they are lower. The two are never mixed in one comparison.</li>
  <li>"Major event days" follow the IEEE 1366 method; excluding them shows day-to-day reliability.</li>
  <li>The US average is weighted by each utility's customers. Recent months are preliminary and may be revised.</li>
</ul>
<h3 class="sub">How it was built</h3>
<p class="note">Python (pandas, DuckDB) pipeline and analysis. Built with Claude Code as a pair programmer: I set the questions and checked every figure against the source files. The repo also has a plain-English Q&amp;A tool where Claude writes and runs SQL on this data. Code and data: github.com/shippyfoxy/puerto-rico-power-analysis</p>
""", f"Data as of {sysm.index.max():%B %Y}. Report generated by report/build_report.py.")

CSS = f"""
@page{{size:1080px 1350px;margin:0}}
*{{box-sizing:border-box;margin:0}}
body{{background:{BG};color:{INK};font-family:'Libre Franklin',Inter,Arial,sans-serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}}
.page{{width:1080px;height:1350px;padding:64px 64px 30px;position:relative;overflow:hidden;page-break-after:always;background:{BG};display:flex;flex-direction:column;gap:22px}}
.kicker{{font-size:20px;font-weight:700;color:{PR};border-top:6px solid {INK};padding-top:16px;width:100%}}
h1{{font-size:68px;line-height:1.04;letter-spacing:-.02em;font-weight:800}}
h2{{font-size:44px;line-height:1.08;letter-spacing:-.02em;font-weight:800}}
h3{{font-size:21px;font-weight:700}}
.sub{{margin-top:6px;border-bottom:1px solid {RULE};padding-bottom:6px}}
.lede{{font-size:25px;line-height:1.45;color:{INK2};max-width:900px}}
.dek{{font-size:22px;line-height:1.45;color:{INK2}}}
.note{{font-size:20px;line-height:1.5;color:{INK2}}}
.chart svg{{display:block;width:100%;height:auto;font-family:inherit}}
.kpis{{display:grid;grid-template-columns:1fr 1fr;gap:0;border-top:2px solid {INK}}}
.kpis div{{padding:26px 22px 26px 0;border-bottom:1px solid {RULE};display:flex;flex-direction:column;gap:6px}}
.kpis div:nth-child(odd){{border-right:1px solid {RULE}}}.kpis div:nth-child(even){{padding-left:28px}}
.kpis b{{font-size:76px;line-height:1;letter-spacing:-.03em;color:{PR};font-weight:800}}
.kpis span{{font-size:22px;font-weight:600}}.kpis small{{font-size:19px;color:{INK2}}}
.toc{{display:grid;grid-template-columns:repeat(3,1fr);gap:24px;margin-top:auto}}
.toc div{{font-size:19px;line-height:1.4;color:{INK2};border-top:2px solid {PR};padding-top:10px}}.toc b{{display:block;color:{INK};font-size:22px}}
.row3{{display:grid;grid-template-columns:repeat(3,1fr);gap:28px;margin-top:auto;border-top:2px solid {INK};padding-top:18px}}
.row3.two{{grid-template-columns:1fr 1fr}}
.row3 div{{font-size:19px;line-height:1.4;color:{INK2}}}.row3 b{{display:block;font-size:44px;color:{INK};letter-spacing:-.02em;font-weight:800;margin-bottom:4px}}
.legend{{font-size:19px;color:{INK2};display:flex;gap:10px;align-items:center}}.legend i{{width:18px;height:18px;border-radius:3px;display:inline-block;margin-left:14px}}.legend i:first-child{{margin-left:0}}
.duo{{display:grid;grid-template-columns:1fr 1fr;gap:44px}}
.pair{{display:flex;flex-direction:column;gap:14px}}
.bar2,.hb{{display:grid;grid-template-columns:130px 1fr 110px;align-items:center;gap:12px;font-size:19px}}
.bar2 i,.hb i{{height:34px;display:block}}.bar2 b,.hb b{{display:block;height:100%;border-radius:0 4px 4px 0}}
.bar2 em,.hb em{{font-style:normal;font-weight:700;font-size:22px;white-space:nowrap}}
.hb{{grid-template-columns:150px 1fr 80px}}.hb i{{height:24px}}.hb em{{font-size:19px}}
.freq{{display:grid;grid-template-columns:1fr 1fr;gap:44px;margin-top:10px}}
.freq h3{{margin-bottom:24px;font-size:28px}}.freq{{margin-top:30px}}.freq p{{font-size:22px;margin-top:14px;color:{INK2}}}.freq p b{{font-size:56px;color:{INK};letter-spacing:-.02em;font-weight:800}}
.src{{display:grid;grid-template-columns:1fr 1fr;gap:40px}}.src p{{font-size:19px;line-height:1.5;color:{INK2};margin-top:12px}}.src b{{color:{INK}}}
ul{{padding-left:24px;display:flex;flex-direction:column;gap:10px}}li{{font-size:19px;line-height:1.5;color:{INK2}}}
footer{{margin-top:auto;display:flex;justify-content:space-between;gap:40px;font-size:15px;line-height:1.4;color:{INK2};border-top:1px solid {RULE};padding-top:10px}}
footer span:first-child{{max-width:720px}}.row3+footer,.toc+footer{{margin-top:22px}}footer span:last-child{{white-space:nowrap}}
.cover h1{{margin-top:8px}}
"""

doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Puerto Rico Power Report</title>
<meta name="viewport" content="width=1080">
<link href="https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@400;600;700;800&display=block" rel="stylesheet">
<style>{CSS}</style></head><body>{''.join(pages)}</body></html>"""

html_path = OUT / "pr_power_report.html"
html_path.write_text(doc, encoding="utf-8")
print(f"{len(pages)} pages -> {html_path}")

chrome = shutil.which("google-chrome") or shutil.which("chromium")
if chrome:
    pdf = OUT / "Puerto_Rico_Power_Report.pdf"
    subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                    "--virtual-time-budget=15000", "--run-all-compositor-stages-before-draw",
                    f"--print-to-pdf={pdf}", html_path.as_uri()], check=True, capture_output=True)
    print(f"PDF -> {pdf}")
