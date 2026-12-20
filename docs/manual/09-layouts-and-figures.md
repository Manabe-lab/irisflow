# 9. Layouts and figures

How to arrange plots, text and tables on a page, repeat the page for every sample, overlay samples, and write
the result as a picture, a PDF, slides or a web page.

## 9.1 What a layout is

A layout is a page on which plots are placed. A plot on the page is not a picture of one sample: it is a
*recipe* (population, axes, display). The page shows one sample at a time, and stepping to the next sample
redraws every plot for that sample. One layout therefore serves all samples that carry the same gates.

Open the layout screen with **Layout** in the bar at the top. **Back to graphs** returns to the plots. A
workspace can hold several layouts: **＋ New**, **Duplicate** and **Delete** are next to the tabs, and a
double-click on a tab renames the layout.

![A layout with two plots](images/en/ch9-1-layout.png)

## 9.2 Putting plots on the page

- In the graph view, press **To layout** on a plot. The plot goes to the page as it is shown, with its axes,
  display and gates, and the layout screen opens.
- Or drag a population (or a sample) from **Samples and populations** onto the page.

On the page:

- **Drag** a plot to move it, and drag its corner to resize it. Shift+click selects several; the arrow keys
  nudge; Delete removes; hold Alt to move without snapping.
- **Arrange** puts all plots in rows of the number given in the box next to it.
- With several plots selected: **Align left**, **Align top**, **Same size**, **Distribute horizontally**,
  **Distribute vertically**.

The row of controls under these buttons belongs to the **selected plot**: a **Caption**, its population, its X
and Y parameters, the display, **MFI** in the gate labels, the display options (gear), and **Properties…** for
the grid, **marginal histograms**, the size and colour of the axis text and, for overlays, the colours, lines
and order of the layers.

### Showing how a population was gated

Select a plot and press **Ancestry**: the gates that lead to its population are added as small plots to its
right. **Backgate** overlays the population in colour on each of them, which shows where the final population
lies in the earlier gates.

![A plot with its ancestry](images/en/ch9-2-ancestry.png)

## 9.3 Text, shapes and tables

**Text**, **Line**, **Arrow** and **Box** add annotations. Double-click an annotation for its properties.

A text can contain placeholders that are filled in for the sample of the page:

| Placeholder | Becomes |
|---|---|
| `{sample}` | The name of the sample. |
| `{group}` | The name of the group. |
| `{keyword name}` | The value of that keyword, for example `{Condition}`. |
| `{population \| count}` | The number of events of the population. |
| `{population \| %}` | Its percentage of the parent. |
| `{population \| %total}` | Its percentage of all events. |
| `{population \| Σ1}` | The first statistic added to the population ([chapter 7](07-table-of-statistics.md)); the label of the statistic as shown in the tree works too. |

Click outside the box or press Ctrl+Enter to finish; Esc cancels.

**Table** puts a table of statistics on the page. Choose which table, whether it shows all samples or only the
sample of the page, and the text size. The columns and summary rows are those defined in the Table Editor, and
the numbers follow when gates change.

## 9.4 Overlays

An overlay draws several populations or samples in one plot. Histograms are drawn as lines, two-parameter plots
as dots.

- Tick **Overlay** on the selected plot to overlay **all samples of the group**.
- Or **drag** another population or sample from **Samples and populations** onto a plot to add it as a layer.

A layer dragged from another sample stays tied to that sample when the page moves on to the next one. This is
what you want for a fixed reference, such as an unstained control under every sample. IrisFlow tells you when
you do this, because it is easy to do by accident.

In **Properties…** of an overlaid histogram:

| Setting | |
|---|---|
| **Y axis** | **Auto** — counts on a common scale. **Modal** — every sample scaled to the same peak height. **Unit Area** — every sample scaled to an area of 1, the share within each sample. Use Modal or Unit Area when the samples differ much in size. |
| **Offset** | Stacks the histograms one above the other instead of drawing them on a common baseline. |
| **Coloring** | **None** or **Tinted** (filled lightly under the line). |
| **Line** | Colour, weight and style of every layer; the order of the layers. |
| **Smooth**, **Cumulative (CDF)** | A smoothed line; the cumulative distribution instead of the histogram. |

**Legend beside** puts the legend next to the plot instead of under it.

## 9.5 The same page for every sample

The row under the title decides which samples the layout runs over.

- **Group** — the samples the layout is applied to.
- **Sample** with **▲ ▼** — steps through them. The line at the bottom of the screen says which sample is
  shown.
- **Page unit** — what one page stands for: one **Sample**, **Every n samples**, or the samples that share a
  **keyword value**. With several samples on a page, plots with **Overlay** show them all, the others the first.

**Create batch report** makes a copy of the layout in which all samples of the group are laid out on one sheet,
one after the other. The original layout is left as it is.

![A batch report](images/en/ch9-3-batch.png)

In a batch report, a change to the arrangement applies to every sample alike. **Columns** / **Rows** with a
number, and **Across** / **Down**, set how the samples follow each other. **Show one sample** turns the batch
report back into an ordinary layout.

## 9.6 Writing the layout to a file

| Button | |
|---|---|
| **PNG** | A picture. Several pages are placed side by side in one picture. |
| **PDF** | The pages as one PDF file. Each page is placed in it as an image. |
| **PPTX** | PowerPoint slides, one page per slide, each as an image. |
| **HTML** | One self-contained web page. |

**Zoom** changes the page on the screen only, not the size of what is written. **Page breaks** draws dashed
lines where an A4 sheet ends; they are a guide and do not split the exported files.

**New tab** and **New window** move the layout out of the main window, so that it can be used side by side
with the plots, for example on a second screen. Closing the tab or window brings it back.

## 9.7 Pictures without a layout

- Every plot in the graph view has **PNG**, **PDF** and **Copy** at its lower left
  ([chapter 3](03-plots-and-axes.md)).
- **File ▸ Save pictures / report…** writes the plots on the screen in one step, or a **workspace report**: for
  a sample or a group, the plots of all gates and the gating tree as a table, as PDF or PowerPoint. It is a
  quick record of an analysis that needs no arranging.
