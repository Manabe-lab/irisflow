# 3. Plots and axes

How to choose what a plot shows: its parameters, the way the events are drawn, the scaling of the axes,
histograms, and several plots at once. Nothing in this chapter changes a gate or a statistic; it only changes
how the data are drawn.

## 3.1 Choosing the parameters

The X parameter is chosen in the box under the plot, the Y parameter in the box at its left. **⇄** swaps the
two. **◀** and **▶** above the plot go to the previous and next sample, keeping the population and the axes.

A fluorescence parameter is listed twice: `Comp-CD4 : BV421-A` is the value after compensation,
`Uncompensated CD4 : BV421-A` the value as measured. Use the compensated one for analysis.

The lists hold the parameters used for analysis. Tick **Offer parameters not used for analysis on the axes**
above the plot to add the others: the raw detectors of a spectral instrument, the height and width of each
pulse, and bookkeeping parameters written by the instrument.

## 3.2 How the events are drawn

The button next to **▶** shows the current display; click it to choose another.

![The list of displays](images/en/ch3-1-display.png)

| Display | |
|---|---|
| **Pseudocolor** | The density of events in colour. The default. |
| **Contour** | Density contours, with dots for the events outside them. |
| **Zebra** | Alternate bands between the contours are filled. |
| **Density** | The density as light and dark shading. |
| **Dot** | Every event as a dot. |
| **Colour by parameter** | Every dot coloured by the intensity of a third parameter. |
| **Colour by population** | Grey dots, with the events of chosen populations in colour (3.3). |

The **gear** next to it has the drawing options: **Smooth** for this plot, and for every plot whether outliers
are shown on smoothed plots, the **Resolution** (the number of pixels along each axis of a two-parameter plot)
and the **Dot size**.

The colour bar under the plot shows the colour map (left = few events, right = many). Click it to choose
another one; one of them is safe for colour-blind readers. The choice applies to all plots, is remembered by the
browser, and is also used in layouts and exported pictures.

## 3.3 Colour by population

Choose **Colour by population** in the list of displays and tick the populations under
**Populations to colour**. Their events are drawn in colour over the grey dots of all events, with a legend
under the plot.

![A population in colour on the plot of its parent](images/en/ch3-2-colour-by-population.png)

This answers "where are the cells of this gate on other axes?" — for example where the gated populations lie on
the scatter plot, or on a UMAP map (chapter 10). **Colour palette** chooses the colours, and **Drawn on**
chooses the display underneath the coloured dots.

## 3.4 Scaling an axis

The **T** button beside each axis box sets the transform of that axis: **Linear**, **Log**, **Biex**
(biexponential), **logicle** or **arcsinh**. **Customize Axis…** opens a window with the details.

![The axis window](images/en/ch3-3-axis.png)

- The histogram at the top shows the population on display with the settings as they are being changed.
- **Scale**: the kind of transform and the range. On a biexponential axis the minimum follows from the settings
  below and cannot be typed.
- **Transforms** (biexponential): **Width Basis** sets how strongly the region around zero is compressed,
  **Extra Neg. Decades** adds room for negative values, **Positive decades** sets the length of the positive
  side. If a negative population is split in two or piles up at the edge, change the width basis first.
- **Apply to Parameters**: the settings go to the ticked parameters. **All of the same kind** ticks every
  fluorescence (or every scatter) parameter, **This axis only** just the one you opened.

**Apply** shows the result and keeps the window open; **Apply and close** finishes.

The transform of a parameter is the same for all samples of the workspace. It is a matter of display:
statistics are computed on the compensated linear values, whatever the scaling of the axes.

## 3.5 Histograms

Choose **Histogram** in the Y box. The gate tools for histograms, **Range** and **Bisector**, become available
(chapter 4), and the box above the plot switches between **Histogram** and **Cumulative (CDF)**.

Tick **Overlay the group** to draw all samples of the group in one plot, one line per sample, with a legend:

![The histograms of all samples of the group in one plot](images/en/ch3-4-histogram-overlay.png)

The overlay shows the same population of every sample, so the gate must exist on all of them
(**Gate ▸ Apply to group**). Overlays for figures, with control over colours, lines and order, are made in
the layout (chapter 9).

## 3.6 Several plots

- **Duplicate** opens another plot of the same population, to look at it on other axes.
- **Place plots freely** (above the plots) lets you put plots at any position and size: drag the header to move
  one, drag the handle at its bottom right to resize it.
- **Graph Gallery** (at the bottom) shows small copies of the selected plot for every sample of the group, with
  the gates and their percentages — or, arranged **By parameter**, the population on every parameter. Click a
  tile to go to that sample.
- **Analysis ▸ N × N plots…** shows every pair of the ticked parameters for the population on display. Click a
  cell to open those two axes in the main plot.

![All pairs of four parameters](images/en/ch3-5-nxn.png)

## 3.7 Numbers on the plot, and saving a plot

- **MFI** shows the fluorescence intensity next to the percentage in the gate labels. The same menu chooses
  whether it is the median, the geometric mean or the mean, for all plots.
- **PNG** and **PDF** at the lower left save the plot as a picture. In the PDF, text, axes and gate lines are
  vector graphics. **Copy** puts the picture on the clipboard.
- **To layout** sends the plot to the layout editor, where figures are arranged (chapter 9).
