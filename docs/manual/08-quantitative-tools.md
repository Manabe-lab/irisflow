# 8. Quantitative tools

Tools that turn events and intensities into numbers with a unit or a meaning: absolute counts, Stain Index,
molecules per cell, parameters computed from other parameters, values along time, combination gates, and the
comparison of samples.

None of these tools fits a model or runs a statistical test. Where IrisFlow made a choice of its own, it is
said in the text.

## 8.1 Absolute counts with counting beads

When a known number of counting beads was added to the tube, the number of cells follows from the ratio of
cells to beads.

1. Gate the beads. They can be anywhere in the tree, for example a gate on scatter next to the cells.
2. Open **Analysis ▸ Add Statistic…** and choose **Absolute count (counting beads)** under **Comparison of two
   populations**.
3. Choose the **Population** to count and the **Bead population**, and enter the **Number or concentration of
   beads**.

> Absolute count = events of the population ÷ events of the bead population × the number entered.

Enter the number of beads added to the tube to get the number of cells in the tube. Enter the concentration of
the beads in the sample (per µL) to get the concentration of the cells (per µL).

The statistic appears under the population and can be used as a column of the table
([chapter 7](07-table-of-statistics.md)).

## 8.2 Stain Index

The Stain Index says how well a positive population is separated from the negative one. It is used to compare
antibody titres, dyes and instrument settings.

In **Add Statistic…**, choose **Stain Index**, the **Positive population**, the **Negative population** and the
**Parameter**.

> Stain Index = (median of the positive − median of the negative) ÷ (2 × rSD of the negative)

rSD is the robust standard deviation, 1.4826 × MAD. Several definitions of the Stain Index are in use; this one,
with 2 × rSD in the denominator, is the one IrisFlow computes.

For a titration, add the Stain Index to all samples of the series, put it in the table, and draw it against the
antibody concentration with **Graph…** ([chapter 7](07-table-of-statistics.md)).

## 8.3 Molecules per cell (MESF, ABC)

Calibration beads carry known numbers of fluorochrome molecules (MESF) or of antibody binding sites (ABC). A
line through the bead peaks converts the intensity of cells to the same unit.

**Acquire the beads and the cells with the same instrument settings**, voltages and compensation included.

1. Open the bead file with the samples and gate one population per peak, for example with **Range** gates on a
   histogram. Name them so that you recognise them.

   ![The peaks of the calibration beads](images/en/ch8-3-beads.png)

2. Open **Table Editor ▸ Calibration (MESF / ABC)…** and press **＋ New**.
3. Choose the **Bead sample**, the **Parameter** and the **Statistics** (median by default), and give the
   calibration a **Name** and a **Unit** (`MESF`, `ABC`, `PE molecules`, …).
4. Type the value from the sheet of the beads into **Assigned value** for each peak. Leave the blank bead
   empty: populations without a value are not used.

   ![The calibration line](images/en/ch8-4-calibration.png)

The line is fitted by ordinary least squares to log10(assigned value) against log10(intensity). The window
shows its equation, R², the value the line gives for each bead and the deviation from the assigned value in %.
A deviation of more than a few per cent on one peak usually means a gate on the wrong peak or a mistyped value.

**To convert the cells:** set the table to **Choose columns**, add a column with the same parameter and the
same statistic as the calibration, and choose the calibration in the box of that column that says **(not converted)**. The heading
then carries the unit.

- Values outside the span of the beads are extrapolated; the table shows them in italics.
- An intensity of 0 or below cannot be converted and stays empty.
- IrisFlow does not subtract a blank or a background. To do so, add the unstained cells as a column and
  subtract them in a formula column.

## 8.4 Derived parameters

A derived parameter is a new parameter computed, event by event, from others: a ratio of two dyes, a
difference, a logarithm. **Analysis ▸ Derived parameters…**

![A ratio as a derived parameter](images/en/ch8-1-derived.png)

- Give it a **Name** and write the **Formula**. Parameters are written in square brackets, `[BV421-A]`; click a
  name in the list to insert it.
- Allowed are numbers, `+ − * / **`, parentheses, and `log10`, `log`, `sqrt`, `abs`, `exp`.
- Tick **Add to every sample of group …** to add it to all samples at once.

The new parameter is offered on the axes under **Other** and can be gated and used in statistics like any
other. It is computed on the compensated, linear values. Events that cannot be computed (a division by 0, for
example) get 0, and the message after adding says how many there were.

A derived parameter holds the values of the moment it was computed. When the compensation is changed later,
press **Compute again** in this window.

## 8.5 Kinetics

For measurements along time, such as calcium flux: **Analysis ▸ Kinetics…** shows a parameter of the
population on display against the Time parameter of the file.

![A parameter along time](images/en/ch8-2-kinetics.png)

- **Number of segments** — the time is cut into intervals of equal width, and each shows the median of the
  parameter. Intervals with fewer than 5 events stay empty.
- **Smoothing (moving average)** — smooths the line over neighbouring intervals.
- **Baseline interval (s)** — the part of the run before the stimulus.

With a baseline interval set, the window gives the **baseline** (mean of the medians in the interval), the
**peak** after it and its time, **Peak − baseline**, and the **area under the curve** above the baseline
(trapezoidal rule; parts below the baseline count as negative). With smoothing on, the peak and the area are
taken from the smoothed line. **CSV** writes the values of the line.

## 8.6 Combination gates

For questions such as "which cells make which combination of three cytokines", every combination of several
gates is needed.

1. Draw one gate per marker, all with the same parent.
2. Select 2 to 6 of them in the tree (Ctrl+click), right-click and choose **Make combination gates**. IrisFlow
   makes all inside / outside combinations as Boolean gates: 4 for two markers, 8 for three, 64 for six.
3. **Analysis ▸ Combination gate figures…** shows the result: a bar per combination (the mean of the samples'
   percentages of the parent, with one dot per sample), and the **Breakdown by number of positive markers**.

**Keyword to group the samples by** makes one set of bars per value of a keyword, and **Leave the all-negative
combination out of the figure** removes the usually large bar of cells that are negative for everything.

## 8.7 Comparing samples

**Analysis ▸ Compare samples…** puts the values of the samples of the group side by side, by condition.

- **Value to compare** — the percentage or the count of every population, or a statistic of a parameter.
- **Keyword of the condition** — the keyword that says to which condition a sample belongs. The conditions can
  also be typed straight into the table in this window; they are saved as keywords.

Every point is one sample, and the short line is the median of the condition. Populations are matched between
the samples through the gates of the group, so apply the gates to the group first.

**No test is run here.** The window writes the tables as CSV for a statistics program. When you compare
percentages there, choose populations that add up to a whole, such as the four quadrants of a quad gate, and do
not include a parent together with its children.
