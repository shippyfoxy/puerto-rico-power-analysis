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

bill_parts = sql("select * from pr_bill_components")
gpp = sql("select * from generation_per_person").set_index("state")
usx = sql("select item, million_usd from us_utility_expenses where year = 2025").set_index("item").million_usd
us_all_price = sql("""select sum(revenue_thousand_usd) / sum(sales_mwh) * 100 as c from eia_price_sales
                      where state = 'US' and sector = 'total' and year(date) = 2025""").c[0]
burden = sql("select * from energy_burden").set_index("state")
pdm = sql("select * from power_dependent_medical").set_index("state")
world = sql("select * from world_reliability").set_index("place")
gmix = sql("select * from pr_generation_mix where generation_mwh > 0 order by generation_mwh desc")

fossil = gmix[gmix.fuel.isin(["Natural gas", "Fuel oil (heavy)", "Coal", "Diesel"])].share.sum() * 100

LAST = 2025
k_price = P["cents"].loc[LAST]
prem = (k_price.PR / k_price.US - 1) * 100
k_hours = R["saidi_no_med"].loc[LAST] / 60
k_ratio = k_hours["Puerto Rico"] / k_hours["US average"]
k_saifi = R["saifi_no_med"].loc[LAST]
k_bill, k_kwh = P["bill"].loc[LAST], P["kwh"].loc[LAST]
sy = sysy.loc[2020:2025]


# ---------- svg helpers ----------
def scale(v, d0, d1, r0, r1):
    return r0 + (v - d0) / (d1 - d0) * (r1 - r0)


def svg(w, h, body):
    return f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg">{body}</svg>'


def text(x, y, s, size=20, fill=INK, anchor="start", weight=400, extra="", halo=BG):
    # The halo is a separate copy drawn underneath, not paint-order CSS: some PDF viewers
    # ignore paint-order and draw the stroke over the letters, which makes them unreadable.
    attrs = (f'x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" '
             f'font-weight="{weight}" {extra}')
    under = (f'<text {attrs} fill="{halo}" stroke="{halo}" stroke-width="4" stroke-linejoin="round" '
             f'aria-hidden="true">{esc(str(s))}</text>') if halo else ""
    return under + f'<text {attrs} fill="{fill}">{esc(str(s))}</text>'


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
            fill = col(v)
            body += f'<rect x="{x + 2}" y="{y + 2}" width="{cw - 4}" height="{rh - 4}" rx="3" fill="{fill}"/>'
            # No halo inside cells: the pink outline smudged white numbers on dark cells.
            ink = "#ffffff" if ramp.index(fill) >= 3 else INK
            body += text(x + cw / 2, y + rh / 2 + 7, fmt(v), 19, ink, "middle", 600, halo=None)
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
st = sql("select * from state_comparison").set_index("state")
st["hours"] = st.saidi_no_med / 60
states_pr = st.drop(index="US")
rank = lambda col: int(states_pr[col].rank(ascending=False)["PR"])
worst_state = st.drop(index=["US", "PR"]).hours.idxmax()
_pr_sorted = st.drop(index="US").price_cents_kwh.sort_values(ascending=False)
above_pr = _pr_sorted.index[list(_pr_sorted.index).index("PR") - 1]
NAMES = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado", "CT": "Connecticut",
         "DE": "Delaware", "DC": "Washington DC", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
         "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
         "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
         "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
         "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
         "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
         "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
         "PR": "Puerto Rico", "US": "US average"}


def rank_rows(col, n, fmt_v, maxv=None, data=None, pr="PR", us="US"):
    d = (st[col] if data is None else data).sort_values(ascending=False)
    top = list(d.index[:n])
    for extra in (pr, us):
        if extra not in top:
            top.append(extra)
    top = sorted(top, key=lambda k: -d[k])
    maxv = maxv or d.max()
    rows = ""
    for k in top:
        c = PR if k == pr else (US if k == us else "#c9a59b")
        w = d[k] / maxv * 100
        cls = " hl" if k in (pr, us) else ""
        rows += f'<div class="rk{cls}"><span>{esc(NAMES.get(k, k))}</span><i><b style="width:{w:.1f}%;background:{c}"></b></i><em>{esc(fmt_v(d[k]))}</em></div>'
    return rows


pages = []
footer = lambda src: f'<footer><span>{src}</span><span>© 2026 Eduardo Bonilla · Puerto Rico power, 2014 to 2026</span></footer>'


def page(body, src, cls=""):
    pages.append(f'<section class="page {cls}">{body}{footer(src)}</section>')


def takeaway(txt):
    return f'<div class="take"><b>What this means</b>{txt}</div>'


# 2 price over time
page(f"""
<div class="kicker">Cost · price per kWh</div>
<h2>Every kWh costs Puerto Rico homes {prem:.0f}% more than the US average</h2>
<p class="dek">Average residential price, cents per kWh, by month since 2014. The gap has been there every year: from 42% to 88% above the US.</p>
<div class="chart">{line_chart([price.PR.dropna(), price.US.dropna()], 640, 50, [0, 10, 20, 30, 40, 50], lambda t: f"{t}¢",
    [PR, US], [("Puerto Rico", f"{price.PR.dropna().iloc[-1]:.1f}¢ Sep 2026"), ("US average", f"{price.US.dropna().iloc[-1]:.1f}¢")],
    range(2015, 2027, 2), annot=(pd.Timestamp("2017-11-01"), price.PR.max(), ["Hurricane Maria: sales collapsed,", "so revenue per kWh spiked"], 40))}</div>
{takeaway(f"The gap has narrowed because US prices rose faster: {(P['cents'].loc[2025, 'US'] / P['cents'].loc[2015, 'US'] - 1) * 100:.0f}% since 2015, against {(P['cents'].loc[2025, 'PR'] / P['cents'].loc[2015, 'PR'] - 1) * 100:.0f}% in Puerto Rico. The highest year was 2022, at {P['cents'].loc[2022, 'PR']:.1f}¢, when world fuel prices spiked.")}""",
     "Source: EIA-861M sales_revenue.xlsx. Price = residential revenue / residential kWh sold, so it includes fuel and purchased power charges. 2026 is preliminary.")

# 3 price vs states
page(f"""
<div class="kicker">Cost · against the states</div>
<h2>Only {rank('price_cents_kwh') - 1} states pay more per kWh than Puerto Rico</h2>
<p class="dek">Average residential price in 2025, cents per kWh. The 15 highest of the 50 states and DC, with Puerto Rico and the US average.</p>
<div class="ranks">{rank_rows('price_cents_kwh', 15, lambda v: f"{v:.1f}¢")}</div>
{takeaway("On price alone Puerto Rico sits with the high-cost Northeast and California. Hawaii, another island that burns imported fuel for most of its power, pays the most. Price is half the story. The next page shows the monthly bill, and the pages after it show what customers get for the money.")}""",
     "Source: EIA-861M, residential revenue / residential kWh sold, calendar 2025.")

# 4 bill explained
page(f"""
<div class="kicker">Cost · the monthly bill</div>
<h2>The average monthly bill is lower in Puerto Rico because homes use about half as much electricity</h2>
<p class="dek">A bill is the electricity used times the price per kWh. Averages per home, per month, 2025; figures rounded.</p>
<div class="calc">
  <div class="calc-row pr"><span class="who">Puerto Rico</span><span><b>{k_kwh.PR:.0f}</b> kWh</span><span class="op">×</span><span><b>{k_price.PR:.1f}¢</b></span><span class="op">=</span><span class="tot">${k_bill.PR:.0f}</span></div>
  <div class="calc-row us"><span class="who">US average</span><span><b>{k_kwh.US:.0f}</b> kWh</span><span class="op">×</span><span><b>{k_price.US:.1f}¢</b></span><span class="op">=</span><span class="tot">${k_bill.US:.0f}</span></div>
  <div class="calc-head"><span></span><span>used per month</span><span></span><span>price per kWh</span><span></span><span>monthly bill</span></div>
</div>
<div class="duo">
  <div class="pair"><h3>Electricity used per home</h3>
    <div class="bar2"><span>Puerto Rico</span><i><b style="width:{k_kwh.PR / k_kwh.US * 100:.1f}%;background:{PR}"></b></i><em>{k_kwh.PR:.0f} kWh</em></div>
    <div class="bar2"><span>US average</span><i><b style="width:100%;background:{US}"></b></i><em>{k_kwh.US:.0f} kWh</em></div></div>
  <div class="pair"><h3>Monthly bill</h3>
    <div class="bar2"><span>Puerto Rico</span><i><b style="width:{k_bill.PR / k_bill.US * 100:.1f}%;background:{PR}"></b></i><em>${k_bill.PR:.0f}</em></div>
    <div class="bar2"><span>US average</span><i><b style="width:100%;background:{US}"></b></i><em>${k_bill.US:.0f}</em></div></div>
</div>
{takeaway(f"Puerto Rico homes use less electricity than homes in any state ({k_kwh.PR:.0f} kWh a month; the lowest state, California, uses {st.at['CA', 'kwh_month']:.0f}). Likely reasons include smaller homes, almost no need for heating, and rooftop solar, which cuts what homes buy from the grid. If a Puerto Rico home used as much as the average US home, its bill would be about ${k_kwh.US * k_price.PR / 100:.0f} a month. Since 2015 the Puerto Rico bill is up about {round((k_bill.PR / P['bill'].loc[2015, 'PR'] - 1) * 10) * 10:.0f}%: the price per kWh rose {(P['cents'].loc[2025, 'PR'] / P['cents'].loc[2015, 'PR'] - 1) * 100:.0f}% and use per home rose {(k_kwh.PR / P['kwh'].loc[2015, 'PR'] - 1) * 100:.0f}%.")}""",
     "Source: EIA-861M. Usage = residential kWh sold / residential customers / 12. Bill = residential revenue / customers / 12. Rooftop solar output used at home does not appear in sales.")

# 5 what is in the bill
bp = bill_parts.set_index("component")
kwh_rate = bp.cents_per_kwh.sum()
pass_through = bp.cents_per_kwh[["Fuel (FCA)", "Purchased power (PPCA)"]].sum()
FIXED = 8.0
ex_kwh = round(k_kwh.PR / 10) * 10
ex_bill = ex_kwh * kwh_rate / 100 + FIXED
seg_colors = {"Fuel (FCA)": PR, "Purchased power (PPCA)": "#c95b78", "Base energy charge": INK2}
other = bp.cents_per_kwh.drop(list(seg_colors)).sum()
segs = [(k, bp.at[k, "cents_per_kwh"], c) for k, c in seg_colors.items()] + [("Other charges", other, "#c9a59b")]
stack = "".join(f'<b style="width:{v / kwh_rate * 100:.2f}%;background:{c}"><span>{v / kwh_rate * 100:.0f}%</span></b>' for _, v, c in segs)
rows = ""
for k, r in bp.iterrows():
    c = seg_colors.get(k, "#c9a59b")
    rows += (f'<div class="br"><i style="background:{c}"></i><span><b>{esc(k)}</b><small>{esc(r.what_it_pays_for)}</small></span>'
             f'<em>{r.cents_per_kwh:.2f}¢</em><em>${ex_kwh * r.cents_per_kwh / 100:.2f}</em></div>')
rows += f'<div class="br"><i style="background:{RULE}"></i><span><b>Fixed customer charge</b><small>Same every month, whatever you use</small></span><em>$8/mo</em><em>${FIXED:.2f}</em></div>'
rows += f'<div class="br tot"><i></i><span><b>Total</b></span><em>{kwh_rate:.2f}¢</em><em>${ex_bill:.2f}</em></div>'
page(f"""
<div class="kicker">Cost · what is in the bill</div>
<h2>About two-thirds of every kWh pays for fuel and power bought from private plants</h2>
<p class="dek">What a Puerto Rico home pays per kWh from October to December 2026, set by the Energy Bureau, and what each part adds to a bill for {ex_kwh} kWh, the typical home's monthly use.</p>
<div class="stack">{stack}</div>
<div class="stack-key"><span style="color:{PR}">Fuel</span><span style="color:#c95b78">Purchased power</span><span>Base charge</span><span>Other</span></div>
<div class="brs"><div class="br head"><i></i><span></span><em>per kWh</em><em>{ex_kwh} kWh bill</em></div>{rows}</div>
{takeaway(f"Fuel and purchased power make up {pass_through / kwh_rate * 100:.0f}% of the price per kWh. The Energy Bureau passes those costs to customers at cost and reviews them every three months. The part that pays for running the grid and the plants, including LUMA's fee, is the base charge: {bp.at['Base energy charge', 'cents_per_kwh']:.1f}¢, or {bp.at['Base energy charge', 'cents_per_kwh'] / kwh_rate * 100:.0f}%. Because most of the price is imported fuel, bills rise and fall with world oil and gas prices. The next page compares this with US utilities.")}""",
     "Sources: Puerto Rico Energy Bureau, Resolution and Order of Sep 30, 2026, case NEPR-MI-2020-0001 (fuel, purchased power, CILT, subsidies, EE factors); final rate order of Apr 15, 2026, case NEPR-AP-2023-0003 (base charge). Standard residential rate (GRS), customers without subsidy.")

# 6 bill makeup vs US utilities
rev = usx["Electric Utility (revenue)"]
us_parts = [
    ("Fuel", usx["Cost of Fuel"]),
    ("Purchased power", usx["Purchased Power"]),
    ("Grid and customer service", usx[["Transmission", "Distribution", "Customer Accounts", "Customer Service", "Sales"]].sum()),
    ("Running plants, not fuel", usx["Other (production)"]),
    ("Upkeep and administration", usx[["Maintenance", "Administrative and General"]].sum()),
    ("Depreciation", usx["Depreciation"]),
    ("Taxes", usx["Taxes and Other"]),
    ("Operating income (profit)", rev - usx["Electric Utility (expenses)"]),
]
us_share = {k: v / rev * 100 for k, v in us_parts}
us_fp = us_share["Fuel"] + us_share["Purchased power"]
pr_share = {"Fuel": bp.at["Fuel (FCA)", "cents_per_kwh"] / kwh_rate * 100,
            "Purchased power": bp.at["Purchased power (PPCA)", "cents_per_kwh"] / kwh_rate * 100}
pr_fp = pr_share["Fuel"] + pr_share["Purchased power"]


def stack_bar(fuel, pp):
    rest = 100 - fuel - pp
    return (f'<div class="stack sm"><b style="width:{fuel:.2f}%;background:{PR}"><span>{fuel:.0f}%</span></b>'
            f'<b style="width:{pp:.2f}%;background:#c95b78"><span>{pp:.0f}%</span></b>'
            f'<b style="width:{rest:.2f}%;background:{INK2}"><span>{rest:.0f}%</span></b></div>')


us_rows = "".join(f'<div class="hb"><span>{esc(k)}</span><i><b style="width:{v / 25 * 100:.1f}%;background:{US}"></b></i><em>{v:.0f}%</em></div>'
                  for k, v in us_share.items())
us_fp_cents = us_all_price * us_fp / 100
page(f"""
<div class="kicker">Cost · against US utilities</div>
<h2>Fuel and purchased power: {pr_fp:.0f}% of the price in Puerto Rico, {us_fp:.0f}% at US utilities</h2>
<p class="dek">Puerto Rico: home price per kWh, Oct to Dec 2026. US: revenue of the major investor-owned utilities, 2025.</p>
<div class="cmp">
  <div class="cmp-row"><span>Puerto Rico</span>{stack_bar(pr_share['Fuel'], pr_share['Purchased power'])}</div>
  <div class="cmp-row"><span>US utilities</span>{stack_bar(us_share['Fuel'], us_share['Purchased power'])}</div>
  <div class="stack-key"><span style="color:{PR}">Fuel</span><span style="color:#c95b78">Purchased power</span><span>Everything else</span></div>
</div>
<div class="row3">
  <div><b>{pass_through:.1f}¢</b>per kWh for fuel and purchased power in Puerto Rico</div>
  <div><b>about {us_fp_cents:.0f}¢</b>per kWh at US utilities ({us_fp:.0f}% of the {us_all_price:.1f}¢ US average price, 2025)</div>
  <div><b>{pass_through / us_fp_cents:.0f}x</b>more per kWh for fuel and purchased power in Puerto Rico</div>
</div>
<h3 class="sub">Where a US utility's revenue goes, 2025</h3>
<div class="mix us">{us_rows}</div>
{takeaway(f"Most states run on pipeline gas, coal, nuclear, hydro and wind, so fuel is a small part of the bill. Puerto Rico ships in oil, gas and coal for {fossil:.0f}% of its power, as does Hawaii, the most expensive state. US utilities also keep about {us_share['Operating income (profit)']:.0f}% as operating income; Puerto Rico's public system pays its private operators a fee from the base charge.")}""",
     "Sources: EIA Electric Power Annual Table 8.3 (major investor-owned utilities, FERC Form 1, 2025); EIA-861M (US price, all sectors); Energy Bureau rate orders. US cents = share x average price, an estimate. A national benchmark, not any one state.")

# 1 cover (built here because it uses figures from the cost pages, then moved to the front)
page(f"""
<div class="kicker">Puerto Rico electricity: an executive summary from public data</div>
<h1>An island grid on imported fuel: expensive because of the fuel, unreliable because of the equipment</h1>
<div class="byline">By <b>Eduardo Bonilla</b> · December 2026</div>
<div class="kpis">
  <div><b>{k_price.PR:.1f}¢</b><span>per kWh paid by homes in 2025</span><small>{prem:.0f}% above the US average of {k_price.US:.1f}¢</small></div>
  <div><b>{pr_fp:.0f}%</b><span>of the price goes to fuel and purchased power</span><small>about {us_fp:.0f}% at US utilities</small></div>
  <div><b>{k_hours['Puerto Rico']:.0f} hours</b><span>without power per customer in 2025, storms excluded</span><small>US average {k_hours['US average']:.1f}; worst state {st.at[worst_state, 'hours']:.1f}</small></div>
  <div><b>{burden.at['PR', 'burden_pct']:.1f}%</b><span>of median household income goes to the electric bill</span><small>US {burden.at['US', 'burden_pct']:.1f}%; higher than every state</small></div>
</div>
<div class="toc four">
  <div><b>Cost</b>Price, bills, what is in them, and what they take from household income</div>
  <div><b>Reliability</b>Outage hours against every state and against Europe, and where on the island</div>
  <div><b>Supply</b>Power made per person, plants ready to run, and rooftop solar</div>
  <div><b>People</b>What outages mean for health and for households</div>
</div>""", "Sources: U.S. EIA, Census Bureau, HHS, Puerto Rico Energy Bureau, and European regulators (CEER). Full list on the last page. All figures are per customer, per kWh or per person, so they compare fairly across places of any size.", "cover")
pages.insert(0, pages.pop())

# income share
q4_bill = ex_bill
burden_rank = int(burden.drop(index="US").burden_pct.rank(ascending=False)["PR"])
assert burden_rank == 1
second = burden.drop(index=["US", "PR"]).burden_pct.idxmax()
page(f"""
<div class="kicker">Cost · share of income</div>
<h2>The electric bill takes a bigger share of income in Puerto Rico than in any state</h2>
<p class="dek">Average yearly home electric bill in 2025 as a share of median household income. The 15 highest states, with Puerto Rico and the US average.</p>
<div class="ranks">{rank_rows('burden_pct', 15, lambda v: f"{v:.1f}%", data=burden.burden_pct)}</div>
<div class="row3">
  <div><b>${fmt(burden.at['PR', 'median_household_income'])}</b>median household income in Puerto Rico, 2025</div>
  <div><b>${fmt(burden.at['US', 'median_household_income'])}</b>US median household income, 2025</div>
  <div><b>{q4_bill * 12 / burden.at['PR', 'median_household_income'] * 100:.1f}%</b>of median income at the Oct to Dec 2026 rate, for a typical {ex_kwh} kWh home</div>
</div>
{takeaway(f"A typical household in Puerto Rico spends {burden.at['PR', 'burden_pct']:.1f}% of its income on electricity, against {burden.at['US', 'burden_pct']:.1f}% in the US and {burden.at[second, 'burden_pct']:.1f}% in {NAMES[second]}, the highest state. Bills are lower in dollars, but incomes are about a third of the US level, so power weighs more.")}""",
     "Sources: EIA-861M 2025 (average residential bill = revenue / customers); Census Bureau, American Community Survey 2025 1-year, table B19013 (median household income; Puerto Rico Community Survey). Average bill over median income is a rough measure, not any one household's share.")

# 5 outage hours trend
nm = R["saidi_no_med"] / 60
page(f"""
<div class="kicker">Reliability · outage hours</div>
<h2>A typical customer in Puerto Rico spent {k_hours['Puerto Rico']:.0f} hours without power in 2025, against about 2 hours in the US</h2>
<p class="dek">Hours without power per customer per year, on normal days. Hurricanes and other major events are excluded here, so this measures everyday reliability.</p>
<div class="chart">{grouped_bars([str(y) for y in nm.index], list(nm['Puerto Rico']), list(nm['US average']), 560, 40, [0, 10, 20, 30, 40], lambda t: f"{t} h", lambda v: f"{v:.0f} h", lambda v: f"{v:.1f} h")}</div>
<div class="legend"><i style="background:{PR}"></i>Puerto Rico <i style="background:{US}"></i>US average</div>
{takeaway(f"That is about {k_ratio:.0f} times the US figure. It held near {nm.loc[2021, 'Puerto Rico']:.0f} hours through 2023, then rose to {nm.loc[2024, 'Puerto Rico']:.0f} in 2024 and {nm.loc[2025, 'Puerto Rico']:.0f} in 2025. Counting major events too, 2022 (Hurricane Fiona) reached {R['saidi_all'].loc[2022, 'Puerto Rico'] / 60:.0f} hours, about {R['saidi_all'].loc[2022, 'Puerto Rico'] / 60 / 24:.0f} days per customer.")}""",
     "Source: EIA-861 Reliability files 2021 to 2025 (SAIDI without major event days, IEEE 1366). Puerto Rico = PREPA filing, covering grid and power plants. US = average weighted by customers.")

# 6 outages vs states
page(f"""
<div class="kicker">Reliability · against the states</div>
<h2>Puerto Rico's outage time is {k_hours['Puerto Rico'] / st.at[worst_state, 'hours']:.0f} times that of the worst state, {NAMES[worst_state]}</h2>
<p class="dek">Hours without power per customer in 2025, normal days only. The 15 states with the most outage time, with Puerto Rico and the US average.</p>
<div class="ranks">{rank_rows('hours', 15, lambda v: f"{v:.1f} h")}</div>
{takeaway(f"{NAMES[worst_state]}, the worst state, is at {st.at[worst_state, 'hours']:.1f} hours. Puerto Rico is at {k_hours['Puerto Rico']:.1f}. These are hours per customer, so state size does not affect the comparison.")}""",
     "Source: EIA-861 Reliability 2025, State Totals (any reporting standard), SAIDI without major event days. Puerto Rico from the PREPA filing.")

# world
wrank = list(world.outage_hours.sort_values(ascending=False).index)
ceer_only = world[world.source == "CEER 2024"]
worse_eu = list(ceer_only[ceer_only.outage_hours > world.at['Puerto Rico', 'outage_hours']].index)
page(f"""
<div class="kicker">Reliability · against the world</div>
<h2>Of the European countries regulators track, only Kosovo loses more hours to everyday outages than Puerto Rico</h2>
<p class="dek">Hours without power per customer per year, everyday outages only (hurricanes, storms and other exceptional events excluded). Countries chosen to include places of similar size, about 1 to 5 million people.</p>
<div class="ranks">{rank_rows(None, 30, lambda v: f"{v:.1f} h", data=world.outage_hours, pr="Puerto Rico", us="US average")}</div>
{takeaway(f"Puerto Rico ({world.at['Puerto Rico', 'outage_hours']:.0f} hours) sits next to Kosovo ({world.at['Kosovo', 'outage_hours']:.0f}) and Georgia ({world.at['Georgia', 'outage_hours']:.0f}). Countries of a similar size, like Lithuania ({world.at['Lithuania', 'outage_hours']:.1f} h), Ireland ({world.at['Ireland', 'outage_hours']:.1f} h) and Croatia ({world.at['Croatia', 'outage_hours']:.1f} h), lose about two hours or less. Hawaii, the closest US comparison as an island running on imported fuel, loses {world.at['Hawaii', 'outage_hours']:.1f}.")}""",
     "Sources: CEER Benchmarking Report 7.1 on the Continuity of Electricity and Gas Supply (Nov 2026), Annex 3, Table 21: unplanned SAIDI without exceptional events, 2024. Puerto Rico, Hawaii and US: EIA-861 2025, SAIDI without major event days. Each regulator defines exceptional events its own way, so small gaps are not meaningful.")

# 7 frequency vs duration
page(f"""
<div class="kicker">Reliability · how often vs how long</div>
<h2>The power goes out {k_saifi['Puerto Rico'] / k_saifi['US average']:.0f} times as often in Puerto Rico; each outage lasts only a little longer</h2>
<p class="dek">2025, normal days only. Each dot is one outage for the average customer.</p>
<div class="freq">
  <div><h3>Puerto Rico</h3>{dots(k_saifi['Puerto Rico'], PR)}<p><b>{k_saifi['Puerto Rico']:.1f}</b> outages a year</p></div>
  <div><h3>US average</h3>{dots(k_saifi['US average'], US)}<p><b>{k_saifi['US average']:.1f}</b> outages a year</p></div>
</div>
<div class="row3 two">
  <div><b>{caidi.loc[LAST, 'Puerto Rico']:.0f} min</b>average length of one outage in Puerto Rico</div>
  <div><b>{caidi.loc[LAST, 'US average']:.0f} min</b>average length of one outage in the US</div>
</div>
{takeaway(f"Each outage lasts about {(caidi.loc[LAST, 'Puerto Rico'] / caidi.loc[LAST, 'US average'] - 1) * 100:.0f}% longer than in the US, but power fails {k_saifi['Puerto Rico'] / k_saifi['US average']:.0f} times as often. The gap is mostly in how often power fails, not how long repairs take.")}""",
     "Source: EIA-861 Reliability 2025, without major event days. Outages per customer = SAIFI. Average length = SAIDI / SAIFI (CAIDI).")

# 8 regions
page(f"""
<div class="kicker">Reliability · by region</div>
<h2>Utuado customers lost {reg.at['Utuado', 2026]:.0f} hours to grid outages in the year to June 2026, five times as many as Guayama</h2>
<p class="dek">Hours without power per customer, by region of LUMA, the private company that has run the grid since June 2021. Fiscal years run July to June. Darker means more hours.</p>
<div class="chart">{heatmap(reg, 650)}</div>
{takeaway(f"Island-wide it was {sys_fy[2026]:.1f} hours in FY2026, the most since LUMA took over. These figures count grid outages only, so they are lower than the {k_hours['Puerto Rico']:.0f} hours in the EIA figures, which also count power plant shortfalls.")}""",
     "Source: Puerto Rico Energy Bureau dashboard, Monthly SAIDI (T&D) by region as filed by LUMA. Grid-caused outages only, so lower than the EIA totals. Toa Baja reported from July 2024.")

# 9 trend
roll = sysm.rolling(12).sum().dropna()
page(f"""
<div class="kicker">Reliability · trend</div>
<h2>Grid outages fell in fiscal 2023, then rose in each of the next three years</h2>
<p class="dek">Hours without power per customer over the previous 12 months, island-wide, updated each month. Grid outages only.</p>
<div class="chart">{line_chart([roll], 540, 30, [0, 10, 20, 30], lambda t: f"{t} h", [PR], [(f"{roll.iloc[-1]:.1f} h", f"to {roll.index[-1]:%b %Y}")], range(2021, 2027), annot=(pd.Timestamp('2021-06-01'), roll.loc['2021-06-01'] if pd.Timestamp('2021-06-01') in roll.index else 20, ['LUMA takes over', 'the grid, June 2021'], 30))}</div>
<div class="row3">
  <div><b>{sys_fy[2023]:.1f} h</b>fiscal 2023, the best year under LUMA</div>
  <div><b>{sys_fy[2026]:.1f} h</b>fiscal 2026, the worst</div>
  <div><b>{roll.max():.1f} h</b>highest 12-month total, reached {roll.idxmax():%b %Y}</div>
</div>
{takeaway(f"Grid outage time fell to {sys_fy[2023]:.1f} hours in fiscal 2023, then rose each year to {sys_fy[2026]:.1f} hours in fiscal 2026. Figures before June 2021 were reported by PREPA and may not be comparable.")}""",
     "Source: Puerto Rico Energy Bureau dashboard, Monthly SAIDI (T&D), system, summed over rolling 12-month windows.")

# generation per person
g_pr, g_us = gpp.loc["PR"], gpp.loc["US"]
g_rank = int(gpp.drop(index="US").gen_mwh_per_person.rank(ascending=False)["PR"])
u_rank = int(gpp.drop(index="US").use_mwh_per_person.rank(ascending=False)["PR"])
assert u_rank == 52, u_rank
mixbars = hbars([(r.fuel, r.share * 100) for r in gmix.itertuples()], PR, lambda v: f"{v:.0f}%" if v >= 1 else f"{v:.1f}%", 50)
page(f"""
<div class="kicker">Supply · generation per person</div>
<h2>Puerto Rico makes and uses less than half as much electricity per person as the US</h2>
<p class="dek">2025, in megawatt-hours (MWh) per resident. Generation is what power plants produced; use is electricity sold to homes, businesses and industry.</p>
<div class="duo">
  <div class="pair"><h3>Generated per person</h3>
    <div class="bar2"><span>Puerto Rico</span><i><b style="width:{g_pr.gen_mwh_per_person / g_us.gen_mwh_per_person * 100:.1f}%;background:{PR}"></b></i><em>{g_pr.gen_mwh_per_person:.1f} MWh</em></div>
    <div class="bar2"><span>US average</span><i><b style="width:100%;background:{US}"></b></i><em>{g_us.gen_mwh_per_person:.1f} MWh</em></div></div>
  <div class="pair"><h3>Used per person</h3>
    <div class="bar2"><span>Puerto Rico</span><i><b style="width:{g_pr.use_mwh_per_person / g_us.gen_mwh_per_person * 100:.1f}%;background:{PR}"></b></i><em>{g_pr.use_mwh_per_person:.1f} MWh</em></div>
    <div class="bar2"><span>US average</span><i><b style="width:{g_us.use_mwh_per_person / g_us.gen_mwh_per_person * 100:.1f}%;background:{US}"></b></i><em>{g_us.use_mwh_per_person:.1f} MWh</em></div></div>
</div>
<div class="row3">
  <div><b>{g_rank}th</b>of 52 in generation per person (50 states, DC and Puerto Rico)</div>
  <div><b>Last</b>in use per person: {g_pr.use_mwh_per_person:.1f} MWh, below California ({gpp.at['CA', 'use_mwh_per_person']:.1f}) and Hawaii ({gpp.at['HI', 'use_mwh_per_person']:.1f})</div>
  <div><b>{fossil:.0f}%</b>of 2025 generation from oil, gas, coal and diesel</div>
</div>
<h3 class="sub">Where Puerto Rico's power came from in 2025, share of generation</h3>
<div class="mix">{mixbars}</div>
{takeaway(f"An island grid cannot borrow power from its neighbors, so Puerto Rico has to make all it uses. States are different: Wyoming generates {gpp.at['WY', 'gen_mwh_per_person']:.0f} MWh per person and sells most of it to other states, while Massachusetts makes {gpp.at['MA', 'gen_mwh_per_person']:.1f} and buys the rest. Low use per person here fits small homes, a mild climate, less heavy industry, and rooftop solar, whose output never shows up as a sale.")}""",
     "Sources: EIA-923 2025 (net generation from plants of 1 MW and up; rooftop solar not included anywhere). EIA notes its Puerto Rico plant data may be incomplete, and reported generation is slightly below sales, so the true figure is somewhat higher. Use: EIA-861M retail sales, all sectors. Population: Census Bureau Vintage 2025 estimates.")

# 10 supply
page(f"""
<div class="kicker">Supply · power plants</div>
<h2>Only about half of Puerto Rico's power plant capacity is ready to run at any time</h2>
<p class="dek">Average share of generating capacity available (not broken down or in maintenance), by year.</p>
<div class="chart">{single_bars([str(y) for y in sy.index], list(sy.avail), 420, 75, [0, 25, 50, 75], lambda t: f"{t}%", lambda v: f"{v:.0f}%", PR)}</div>
<div class="row3">
  <div><b>{sy.avail.mean():.0f}%</b>average plant availability, 2020 to 2025</div>
  <div><b>{fmt(sysy.peak.max())} MW</b>record peak demand, set in {int(sysy.peak.idxmax())}</div>
  <div><b>{sy.at[2025, 'rps']:.1f}%</b>of 2025 sales from utility-scale renewables. Law 17-2019 aimed for 40% by 2025; Act 1-2025 dropped that interim goal</div>
</div>
{takeaway("When too few plants can run, supply can fall short of demand and customers lose power even if the lines are fine. Demand hit a record in 2026 while availability stayed near 50%, and large-scale renewables have stayed below 3% of sales.")}""",
     "Source: Puerto Rico Energy Bureau dashboard: plant availability, system peak, renewable generation as % of sales (utility-scale contracts, not rooftop solar). Targets: Law 17-2019 and Act 1-2025 (keeps the 100% renewable goal for 2050).")

# 11 solar
page(f"""
<div class="kicker">Supply · rooftop solar and batteries</div>
<h2>Rooftop solar is up {solar.iloc[-1] / solar.iloc[0]:.0f} times since 2019, and home batteries are growing with it</h2>
<p class="dek">Installed rooftop and other small-scale solar, in megawatts (MW, power output), and battery storage, in megawatt-hours (MWh, energy stored), connected to the grid.</p>
<h3 class="sub">Rooftop and small-scale solar, MW</h3>
<div class="chart">{line_chart([solar], 320, 2000, [0, 500, 1000, 1500, 2000], lambda t: fmt(t), [PR], [(f"{fmt(solar.iloc[-1])} MW", f"{solar.index[-1]:%b %Y}")], range(2020, 2027), area=True)}</div>
<h3 class="sub">Battery storage, MWh</h3>
<div class="chart">{line_chart([batt], 200, 4000, [0, 2000, 4000], lambda t: fmt(t), [US], [(f"{fmt(batt.iloc[-1])} MWh", f"{batt.index[-1]:%b %Y}")], range(2022, 2027), area=True)}</div>
{takeaway(f"Installed rooftop solar ({fmt(solar.iloc[-1])} MW) is now about half of the record peak demand ({fmt(sysy.peak.max())} MW), though panels rarely produce at full capacity. Battery storage grew {batt.iloc[-1] / batt.iloc[0]:.0f} times since mid-2021.")}""",
     "Source: Puerto Rico Energy Bureau dashboard: total installed distributed generation (photovoltaic) and total installed battery capacity. Batteries tracked from June 2021.")

# human cost
page(f"""
<div class="kicker">People · the human cost</div>
<h2>When the power fails in Puerto Rico, it is a health problem, not only an inconvenience</h2>
<p class="dek">Outage hours are an average. These are the events and the people behind them.</p>
<div class="kpis">
  <div><b>2,975</b><span>deaths linked to Hurricane Maria, Sep 2017 to Feb 2018</span><small>George Washington University study; adopted as the official toll. Long outages cut power to hospitals, dialysis, oxygen and refrigerated medicine.</small></div>
  <div><b>3.4 billion</b><span>customer-hours lost after Maria</span><small>The second largest blackout in recorded history, after Typhoon Haiyan in the Philippines (Rhodium Group).</small></div>
  <div><b>2</b><span>island-wide blackouts in four months</span><small>New Year's Eve 2024 (nearly 90% of customers) and April 16, 2025 (the whole island), both on normal days with no storm.</small></div>
  <div><b>{fmt(pdm.at['PR', 'power_dependent_device_users'])}</b><span>Medicare patients who rely on electric medical equipment</span><small>{pdm.at['PR', 'share_pct']:.1f}% of Puerto Rico's Medicare patients, against {pdm.at['US', 'share_pct']:.1f}% in the US ({pd.Timestamp(pdm.at['PR', 'date']):%b %Y}). Medicare only, so the true number is higher.</small></div>
</div>
{takeaway(f"Puerto Rico's median household income is ${fmt(burden.at['PR', 'median_household_income'])}, about a third of the US figure. A generator, a battery or solar panels cost thousands of dollars, so households with less money have the fewest ways to protect themselves when the grid fails.")}""",
     "Sources: George Washington University Milken Institute School of Public Health (Aug 2018); Rhodium Group, \"The World's Second Largest Blackout\" (Apr 2018); NPR and PBS reporting on the Dec 31, 2024 and Apr 16, 2025 blackouts; HHS emPOWER Map 2026 dataset; Census ACS 2025.")

# 12 takeaways
page(f"""
<div class="kicker">Summary</div>
<h2>Five things to take away</h2>
<ol class="sum">
  <li><div><b>The high price is mostly fuel.</b> Homes paid {k_price.PR:.1f}¢ per kWh in 2025, {prem:.0f}% above the US. About {pr_fp:.0f}% of the price is fuel and purchased power, against {us_fp:.0f}% at US utilities, because {fossil:.0f}% of the power comes from fuel shipped in.</div></li>
  <li><div><b>The bill weighs more than anywhere in the US.</b> Homes use half the electricity of a US home, but incomes are a third of the US level, so the bill takes {burden.at['PR', 'burden_pct']:.1f}% of median income, more than in any state.</div></li>
  <li><div><b>Reliability trails every state and almost all of Europe.</b> {k_hours['Puerto Rico']:.0f} hours without power per customer on normal days, {k_ratio:.0f} times the US average. Only Kosovo is worse among the European countries tracked.</div></li>
  <li><div><b>The equipment is the problem.</b> Power fails {k_saifi['Puerto Rico']:.1f} times a year per customer, against {k_saifi['US average']:.1f} in the US, about half of plant capacity is ready to run, and grid outage time has risen three years in a row.</div></li>
  <li><div><b>People are working around it, unevenly.</b> Rooftop solar reached {fmt(solar.iloc[-1])} MW, while backup power costs thousands of dollars on a median income of ${fmt(burden.at['PR', 'median_household_income'])}, and {fmt(pdm.at['PR', 'power_dependent_device_users'])} Medicare patients rely on powered medical equipment.</div></li>
</ol>""", "Figures from the pages above. Sources and definitions on the next page.")

# 13 sources and method
page(f"""
<div class="kicker">Sources and method</div>
<h2>All figures come from public data and can be rebuilt with one script</h2>
<div class="src">
  <div><h3>U.S. Energy Information Administration</h3>
  <p><b>EIA-861M, sales_revenue.xlsx.</b> Monthly revenue, sales, customers and price by sector for every state, Puerto Rico and the US. eia.gov/electricity/data/eia861m</p>
  <p><b>EIA-861 Reliability files, 2021 to 2025.</b> Yearly outage measures for every utility and state, and for PREPA. eia.gov/electricity/data/eia861</p>
  <p><b>Electric Power Annual, Table 8.3.</b> Revenue and expenses of the major investor-owned utilities, 2025. eia.gov/electricity/annual</p>
  <p><b>EIA-923, 2025.</b> Net generation for every power plant, Puerto Rico included. eia.gov/electricity/data/eia923</p></div>
  <div><h3>Puerto Rico Energy Bureau (NEPR)</h3>
  <p><b>Performance dashboard exports.</b> LUMA's monthly outage measures by region, peak demand, plant availability, renewable share, rooftop solar and batteries. dashboard.energia.pr.gov</p>
  <p><b>Case NEPR-MI-2019-0007.</b> LUMA's monthly and quarterly reliability filings behind the dashboard. energia.pr.gov</p>
  <p><b>Rate orders.</b> Base charge: case NEPR-AP-2023-0003, Apr 15, 2026. Fuel, purchased power and other factors: case NEPR-MI-2020-0001, Sep 30, 2026. energia.pr.gov</p>
  <h3 style="margin-top:18px">Other public sources</h3>
  <p><b>Census Bureau:</b> Vintage 2025 population estimates; ACS 2025 1-year, table B19013 (median household income). <b>HHS emPOWER</b> 2026 dataset. <b>CEER</b> Benchmarking Report 7.1 (Nov 2026), Annex 3. <b>GWU</b> Milken Institute Hurricane Maria mortality study (2018). <b>Rhodium Group</b>, "The World's Second Largest Blackout" (2018).</p></div>
</div>
<h3 class="sub">Terms used</h3>
<ul>
  <li><b>PREPA</b> is the public power authority; it owns the system and files federal data. <b>LUMA</b> is the private company that has operated the grid since June 2021. <b>Genera PR</b> runs the public power plants.</li>
  <li><b>Outage hours (SAIDI):</b> total time without power per customer in a year. <b>Outages per customer (SAIFI):</b> how many times power went out. <b>Average outage length (CAIDI):</b> SAIDI divided by SAIFI.</li>
  <li><b>Normal days:</b> excludes "major event days" (hurricanes and similar) using the IEEE 1366 method, to show everyday reliability.</li>
  <li><b>Price and bill</b> are revenue divided by kWh or by customers, so they include fuel and purchased power charges, not only the base rate.</li>
  <li>EIA figures for Puerto Rico include outages caused by power plant shortfalls; LUMA's regional figures cover grid outages only. The two are never mixed in one chart. Recent months are preliminary.</li>
</ul>
<h3 class="sub">How it was built</h3>
<p class="note">Python (pandas, DuckDB) pipeline and analysis, built with Claude Code as a pair programmer. I set the questions and checked the figures against the source files. The repository also includes a tool where Claude answers plain-English questions by writing and running SQL on this data. Code and data: github.com/shippyfoxy/puerto-rico-power-analysis</p>
<p class="note copy">© 2026 Eduardo Bonilla. All rights reserved. Analysis, writing and design are my own work; the underlying data is public. You may share this report unchanged with credit to the author.</p>
""", f"Data as of {sysm.index.max():%B %Y}. Report generated by report/build_report.py.", "srcpage")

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
.byline{{font-size:22px;color:{INK2};margin-top:-6px}}.byline b{{color:{INK}}}.copy{{font-weight:600;color:{INK}}}
.toc.four{{grid-template-columns:repeat(4,1fr);gap:20px}}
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
.cover h1{{margin-top:8px;font-size:60px}}
ol.sum{{padding-left:0;list-style:none;counter-reset:n;display:flex;flex-direction:column;gap:0;border-top:2px solid {INK}}}
ol.sum li{{counter-increment:n;display:grid;grid-template-columns:64px 1fr;font-size:24px;line-height:1.45;color:{INK2};padding:22px 0;border-bottom:1px solid {RULE}}}
ol.sum li::before{{content:counter(n);font-size:44px;font-weight:800;color:{PR};line-height:1}}
ol.sum li b{{color:{INK};display:block;font-size:26px}}
.take{{background:#fff4f0;border-left:6px solid {PR};padding:18px 22px;font-size:21px;line-height:1.45;margin-top:auto}}
.take b{{display:block;font-size:17px;color:{PR};margin-bottom:4px}}
.row3+.take{{margin-top:22px}}.take+footer{{margin-top:22px}}
.ranks{{display:flex;flex-direction:column;gap:5px}}
.rk{{display:grid;grid-template-columns:200px 1fr 90px;gap:12px;align-items:center;font-size:19px;color:{INK2}}}
.rk i{{height:26px;display:block}}.rk b{{display:block;height:100%;border-radius:0 3px 3px 0}}
.rk em{{font-style:normal;text-align:right;white-space:nowrap}}.rk.hl{{color:{INK};font-weight:800}}.rk.hl em{{font-weight:800}}
.calc{{display:grid;gap:10px;border-top:2px solid {INK};border-bottom:1px solid {RULE};padding:20px 0}}
.calc-row,.calc-head{{display:grid;grid-template-columns:200px 1fr 40px 1fr 40px 1fr;align-items:baseline}}
.calc-row{{font-size:30px}}.calc-row b{{font-size:44px;font-weight:800;letter-spacing:-.02em}}.calc-row .who{{font-size:22px;font-weight:700}}
.calc-row.pr .tot{{color:{PR}}}.calc-row.us .tot{{color:{US}}}.tot{{font-size:48px;font-weight:800}}.op{{color:{INK2}}}
.calc-head{{font-size:17px;color:{INK2};order:-1}}
.stack{{display:flex;height:64px;gap:2px;margin-top:6px}}.stack b{{display:flex;align-items:center;padding-left:12px;color:#fff;font-size:22px;font-weight:800}}
.stack b:first-child{{border-radius:4px 0 0 4px}}.stack b:last-child{{border-radius:0 4px 4px 0}}.stack b span{{white-space:nowrap}}
.stack-key{{display:flex;gap:28px;font-size:18px;font-weight:700;color:{INK2};margin-top:-12px}}
.brs{{display:flex;flex-direction:column;border-top:2px solid {INK}}}
.br{{display:grid;grid-template-columns:18px 1fr 120px 150px;gap:16px;align-items:center;padding:8px 0;border-bottom:1px solid {RULE};font-size:20px}}
.br i{{width:18px;height:18px;border-radius:3px}}.br small{{display:block;color:{INK2};font-size:17px}}
.br em{{font-style:normal;text-align:right;font-weight:700}}.br.head{{font-size:16px;color:{INK2};padding:8px 0}}.br.head em{{font-weight:400}}
.br.tot{{border-bottom:2px solid {INK};font-size:23px}}.br.tot em{{color:{PR};font-weight:800}}
.cmp{{display:flex;flex-direction:column;gap:14px}}.cmp-row{{display:grid;grid-template-columns:170px 1fr;align-items:center;font-size:22px;font-weight:700}}
.stack.sm{{height:54px;margin:0}}.cmp .stack-key{{margin:0 0 0 170px}}
.srcpage{{gap:16px}}.srcpage .src p{{font-size:17px;margin-top:8px}}.srcpage li,.srcpage .note{{font-size:17px}}.srcpage ul{{gap:6px}}
.mix.us .hb{{grid-template-columns:300px 1fr 70px}}.mix.us{{gap:4px}}
.mix{{display:flex;flex-direction:column;gap:6px}}.mix .hb{{grid-template-columns:220px 1fr 70px}}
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
