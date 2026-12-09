import pandas as pd
import io
import matplotlib.pyplot as plt
import seaborn as sns

# Data as a string
data = """Period,Residential,Commercial,Industrial,Transportation,All Sectors
Annual Totals,,,,
2013,"1,340,989","131,034",694,--,"1,472,717"
2014,"1,328,546","129,122",662,--,"1,458,330"
2015,"1,326,631","127,365",647,--,"1,454,643"
2016,"1,332,152","127,179",633,--,"1,459,964"
2017,"1,337,756","127,065",618,--,"1,465,439"
2018,"1,346,102","126,527",602,--,"1,473,231"
2019,"1,341,424","124,912",588,--,"1,466,924"
2020,"1,351,190","125,391",587,--,"1,477,168"
2021,"1,358,513","126,159",591,--,"1,485,263"
2022,"1,370,811","127,741",589,--,"1,499,141"
2023,"1,379,341","127,792",582,--,"1,507,715"
Year 2021,,,,
January,"1,351,470","125,338",588,--,"1,477,396"
February,"1,352,011","125,416",588,--,"1,478,015"
March,"1,353,210","125,563",590,--,"1,479,363"
April,"1,354,747","125,718",590,--,"1,481,055"
May,"1,356,556","125,951",590,--,"1,483,097"
June,"1,357,962","126,093",590,--,"1,484,645"
July,"1,358,817","126,125",591,--,"1,485,533"
August,"1,360,699","126,312",592,--,"1,487,603"
September,"1,361,984","126,528",593,--,"1,489,105"
October,"1,363,578","126,710",595,--,"1,490,883"
November,"1,365,047","127,017",593,--,"1,492,657"
December,"1,366,080","127,134",593,--,"1,493,807"
Year 2022,,,,
January,"1,366,102","127,193",590,--,"1,493,885"
February,"1,365,877","127,084",590,--,"1,493,551"
March,"1,366,362","127,176",589,--,"1,494,127"
April,"1,368,406","127,392",587,--,"1,496,385"
May,"1,369,833","127,589",585,--,"1,498,007"
June,"1,372,587","127,921",588,--,"1,501,096"
July,"1,372,079","127,976",588,--,"1,500,643"
August,"1,372,668","127,954",589,--,"1,501,211"
September,"1,373,141","128,077",590,--,"1,501,808"
October,"1,374,149","128,107",590,--,"1,502,846"
November,"1,374,192","128,189",589,--,"1,502,970"
December,"1,374,331","128,237",590,--,"1,503,158"
Year 2023,,,,
January,"1,374,717","128,302",589,--,"1,503,608"
February,"1,375,176","128,312",588,--,"1,504,076"
March,"1,376,298","128,040",580,--,"1,504,918"
April,"1,377,070","127,611",580,--,"1,505,261"
May,"1,378,115","127,668",579,--,"1,506,362"
June,"1,379,369","127,598",580,--,"1,507,547"
July,"1,380,020","127,637",581,--,"1,508,238"
August,"1,380,809","127,612",580,--,"1,509,001"
September,"1,381,572","127,766",581,--,"1,509,919"
October,"1,382,416","127,596",582,--,"1,510,594"
November,"1,383,057","127,673",583,--,"1,511,313"
December,"1,383,477","127,690",585,--,"1,511,752"
"""

# Load and clean data
df = pd.read_csv(io.StringIO(data))
numeric_cols = ['Residential', 'Commercial', 'Industrial', 'Transportation', 'All Sectors']
for col in numeric_cols:
    df[col] = df[col].replace(',', '', regex=True).replace('--', '0').astype(float)

# Separate annual and monthly data
annual_df = df[df['Period'].str.match(r'^\d{4}$')].copy()

# Filter monthly data more strictly: only rows with month names
months = r'(January|February|March|April|May|June|July|August|September|October|November|December)'
monthly_df = df[df['Period'].str.match(months)].copy()

# Process monthly data
monthly_df['Year'] = df['Period'].str.extract(r'Year (\d{4})').ffill().astype(float)  # Keep as float initially
monthly_df['Month'] = monthly_df['Period'].str.extract(months)
monthly_df = monthly_df.dropna(subset=['Year'])  # Drop rows where Year is still NaN
monthly_df['Year'] = monthly_df['Year'].astype(int)  # Convert to int after ensuring no NaN
monthly_df['Date'] = pd.to_datetime(monthly_df['Year'].astype(str) + '-' + monthly_df['Month'], format='%Y-%B')
monthly_df = monthly_df.drop(columns=['Period', 'Month', 'Year']).set_index('Date')

# Visualization 1: Annual Trends
plt.figure(figsize=(10, 6))
for col in ['Residential', 'Commercial', 'Industrial', 'All Sectors']:
    plt.plot(annual_df['Period'], annual_df[col], marker='o', label=col)
plt.title('Annual Energy Consumption by Sector (2013–2023)')
plt.xlabel('Year')
plt.ylabel('Consumption (Millions)')
plt.legend()
plt.grid(True)
plt.show()

# Visualization 2: Monthly Trends (Residential)
plt.figure(figsize=(12, 6))
sns.lineplot(data=monthly_df['Residential'], marker='o')
plt.title('Monthly Residential Energy Consumption (2021–2023)')
plt.xlabel('Date')
plt.ylabel('Consumption (Thousands)')
plt.xticks(rotation=45)
plt.grid(True)
plt.show()

# Visualization 3: Stacked Bar Chart
annual_df.set_index('Period')[['Residential', 'Commercial', 'Industrial']].plot(kind='bar', stacked=True, figsize=(10, 6))
plt.title('Annual Energy Consumption by Sector (Stacked)')
plt.xlabel('Year')
plt.ylabel('Consumption (Thousands)')
plt.legend(title='Sector')
plt.show()

# Visualization 4: Heatmap (Residential)
pivot_df = monthly_df.pivot_table(values='Residential', index=monthly_df.index.month_name(), columns=monthly_df.index.year)
plt.figure(figsize=(10, 6))
sns.heatmap(pivot_df, annot=True, fmt='.0f', cmap='YlGnBu')
plt.title('Residential Consumption Heatmap (2021–2023)')
plt.xlabel('Year')
plt.ylabel('Month')
plt.show()