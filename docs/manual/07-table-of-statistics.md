# 7. The table of statistics

How to get numbers out of the gates: statistics kept under a population, the table with one row per sample,
its colouring, summary rows, formulas and graph, and the files it writes.

All statistics are computed on the compensated values, on the linear scale, from all events of the population.
The transform chosen for an axis changes how a plot looks, never a number in a table.

## 7.1 Statistics of one population

The panel **Statistics: …** under the plot shows the median, mean, geometric mean and the other statistics of
the population on display, for every parameter ([chapter 1](01-getting-started.md)).

To keep a statistic, add it to the tree: **Analysis ▸ Add Statistic…**

![Adding a statistic to a population](images/en/ch7-4-add-statistic.png)

Choose the **Statistic**, the **Population** and, where the statistic needs one, the **Parameter**, and press
**Add**. The window stays open for the next one. The statistic appears as a line with **Σ** under its
population, and its value is shown in the **Statistic** column of the list.

| Statistic | |
|---|---|
| **Count** | Number of events. |
| **Freq. of Parent**, **Freq. of Grandparent**, **Freq. of Total** | Count ÷ count of the parent, the grandparent, or all events of the sample, × 100. |
| **Freq. of …** | Count ÷ count of any population further up the tree. |
| **Median**, **Mean**, **Geometric Mean**, **Mode** | Of the chosen parameter. |
| **CV**, **Robust CV**, **SD**, **MAD**, **rSD**, **rCV** | Spread of the chosen parameter. |
| **Percentile** | Any percentile of the chosen parameter. |
| **Absolute count (counting beads)** | See [chapter 8](08-quantitative-tools.md). |

A statistic added this way belongs to one sample and is written in black. Right-click it and choose **Copy this
statistic to group …** to give it to the other samples of the group; it then takes the colour of the group.

## 7.2 The table

**Table Editor** in the bar at the top (or **Analysis ▸ Table Editor**) opens the table. It has one row per
sample. The upper half defines the columns; the lower half shows the result, which is recomputed whenever a gate
moves.

![The automatic table with a heat map and summary rows](images/en/ch7-1-automatic.png)

A workspace can hold several tables. **+ New**, **Duplicate** and **Delete** are next to the tabs; double-click
a tab to rename the table.

### Automatic

With **Automatic (all populations × chosen statistics)** the table has, for every population, the count and the
percentage of the parent, and then:

- **Statistics** — the statistics to add;
- **Channels** — the parameters to compute them for. Each ticked channel adds a column per ticked statistic and
  population;
- **Populations** — untick the ones to leave out.

This is the quickest way to a complete table.

### Choose columns

With **Choose columns** you build the table column by column.

![A table built column by column](images/en/ch7-3-columns.png)

- The list on the left is the tree of one sample (choose which at its top). **Drag** a population or a statistic
  (**Σ**) to the right, or **double-click** it.
- A population becomes a **Freq. of Parent** column. Change the statistic and the parameter in the boxes of its
  row.
- **▲ ▼** change the order (top to bottom is left to right in the table); **×** removes the column.
- **Column name** replaces the automatic heading.
- The last box of the row sets the colouring of that column (7.3).

A table of this kind is the one to use for a figure or a report, because it holds exactly the columns you want,
in your order.

### Options for both kinds

| Option | |
|---|---|
| **Group** | Only the samples of one group. |
| **Split the table** | One part per value of a keyword, for example one per condition. In Excel each part is a sheet. |
| **Keyword columns** | Adds keywords as columns. Keywords whose value differs between the samples are offered. |
| **Summary rows** | **Mean**, **SD**, **CV(%)**, **Median**, **Minimum**, **Maximum** of every column over the samples, under the table. SD is the sample standard deviation (n − 1). A split table gets the rows for every part. |
| **Cluster columns** | The share or count of every cluster of a clustering result ([chapter 10](10-high-dimensional-analysis.md)). |
| **Calibration (MESF / ABC)…** | Converts intensities to molecules per cell ([chapter 8](08-quantitative-tools.md)). |

## 7.3 Colouring

- **Heat map** shades each column from its minimum to its maximum.
- **Colour by SD** marks values that lie more than 1 SD (light) or 2 SD (strong, bold) from the mean of the
  column, orange above and blue below. It takes precedence over the heat map.
- **Expected Ranges** (in **Choose columns**): enter a name, a minimum and a maximum and press **Add**; then
  choose the range in the colouring box of a column. Values outside the range are shown in bold red. This is a
  quick way to see which samples fail a criterion, for example a viability below 80 %.

The colours are also written to the HTML file.

## 7.4 Formula columns

A formula column computes a value from other columns. The columns are numbered in their headings (**c1**,
**c2**, …):

- type a **Column name** and a formula such as `c6 / c4 * 100`, and press **Add**.

With a **Control sample** chosen, the values of that sample can be used as **k1**, **k2**, …, numbered like the
columns. `c6 / k6` is then the ratio to the control, and `c6 - k6` the difference from it.

## 7.5 The graph

**Graph…** draws columns of the table against a keyword that holds a number, such as a concentration, a
dilution or a time. It is meant for titrations and dose–response series.

![Columns of the table against a keyword](images/en/ch7-2-graph.png)

- **X axis (keyword)** — the keyword with the numbers. Give it to the samples first
  ([chapter 2](02-data-and-workspaces.md)). A value such as `10 µg/mL` is read as 10, and a dilution such as `1:200` as 0.005.
- **X scale**, **Y scale** — linear or log.
- **Split the lines by** — one line per value of a second keyword.
- **Y axis** — tick the columns; each gets its own panel.

Every dot is one sample. The line joins the arithmetic means of the samples at the same X value. **No curve is
fitted**, and no EC50 is computed. For that, save the values with **Save CSV** and use a statistics program.
**Save SVG** and **Save PNG** write the picture.

## 7.6 Saving the table

| Button | |
|---|---|
| **Save CSV** | Comma-separated text, with the summary rows. |
| **Save text** | Tab-separated text. |
| **Save Excel** | An `.xlsx` file; a split table gets one sheet per part. |
| **Save HTML** | A page that keeps the heat map, SD and range colours. |

The definition of every table is saved in the workspace, and a table can be placed on a layout
([chapter 9](09-layouts-and-figures.md)).
