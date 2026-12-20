# 5. Compensation

How IrisFlow uses the compensation matrix that comes with a file, how to look at and change a matrix, how to
compute one from single-stain controls, and how to check the result.

This chapter is about conventional (one detector per dye) data. For spectral data see
[chapter 6](06-spectral-unmixing.md).

## 5.1 What happens when a file is opened

An FCS file usually carries the matrix that was set on the instrument (the keyword `$SPILLOVER`). IrisFlow reads
it and **applies it when the file is opened**. Nothing has to be done for data that were compensated at
acquisition.

The small square in each sample row shows the state:

| Mark | Meaning |
|---|---|
| Square with a grid | A matrix is applied. |
| Empty square | There is a matrix, but it is switched off; or the sample has no matrix. The tool tip says which. |

Double-click the square to open the matrix of that sample.

**Tools ▸ Apply compensation (sample shown)** switches the matrix on and off for the sample in the plot. A tick
in front of the menu entry means it is on.

On the axes, a compensated parameter is written with `Comp-` in front (`Comp-CD4 : PE-A`). The values as they
are in the file stay available under **Uncompensated** at the end of each axis list, so both can be put side by
side.

Gates, statistics and exported CSV values all use the compensated values. Files written as FCS keep the values
of the original file and carry the matrix with them.

## 5.2 Looking at and changing the matrix

**Tools ▸ Compensation matrix** opens the matrix of the sample shown.

![The compensation matrix with its check plots](images/en/ch5-3-editor.png)

- Each cell is the share (%) of the **row's** dye that is seen in the **column's** detector. The diagonal is
  fixed at 100.
- Type a new value into a cell and press **Apply**. Cells that differ from the values in the file are coloured.
- **Apply to** decides how far the change goes: **All samples**, **Same group** or **This sample only**. Only
  samples with the same set of detectors are changed.
- **Reset to the acquisition values** brings back the matrix of the file.

### The check plots

Under the matrix there is one small plot for every other detector, with the dye chosen in **Check plot: dye on
the X axis** across. When the compensation is right, the cells that are bright in that dye sit at the same
height as the negative cells.

- **Drag a plot up or down** to set the coefficient by eye: the centre of the bright population (the top 10 % on
  the X axis) is moved to the height where you let go, and the matrix is applied at once. Ctrl+Z takes it back.
- **Double-click** a plot to put the bright population at the height of the negatives automatically. Use this on
  **single-stain controls only**. In a sample stained with several colours, bright cells really do carry the
  other colours too, and the result would be overcompensated.

### Saving and reusing a matrix

- **Save as CSV** writes the applied matrix to a file; **Load CSV** reads one and applies it. Detectors are
  matched by name, and the values may be fractions or percentages.
- **Presets of this instrument** keeps matrices under a name on this computer. A preset is offered again for
  every file from the same instrument with the same detectors. With **Apply automatically when a file from the
  same instrument is opened**, the preset replaces the matrix of the file on opening. Do not use this for data
  acquired with other voltages.

## 5.3 A matrix from single-stain controls

When the files carry no matrix, or the one from the instrument is not good enough, compute one from the
controls: **Tools ▸ Compensation from single-stain controls**.

Open the controls together with the samples first. It helps to draw a scatter gate around the cells or beads on
one control and to give it to all of them with **Apply to group** ([chapter 4](04-gates.md)): debris and
aggregates make spillover values come out too high.

![The controls and the lines between negative and positive](images/en/ch5-1-wizard.png)

**1. Choose the controls.** Each sample has a role: **Single stain**, **Unstained** or **Not used**, and each
single-stain control has a **primary detector**. IrisFlow fills these in from the file names
(`comp`, `single`, `unstained`, or a file named after a dye such as `APC.fcs`), and, where the name says nothing,
from the brightest detector. The last column says which. Check every row and correct it where needed.

The settings under the list:

| Setting | |
|---|---|
| **Parent population** | The gate, by name, within which the controls are read. Choose your scatter gate here. |
| **Negative** | **Unstained control** — the negative population is the unstained control. **Below the line of each control** — it is the unstained part of every control itself. |
| **Positive** | **Everything right of the line**, or a **band** between a lower and an upper line around the positive peak. |
| **Apply to** | **All samples**, or only the samples in the **same group as the controls**. |

**2. Check the positive lines.** One histogram per control shows the primary detector, with the control in blue
and the unstained control in grey. Events to the right of the orange line are taken as positive. Drag a line to
move it; **Back to the automatic position** undoes that. Under each histogram are the number of positive events
and the rule that placed the line.

A warning appears when a control has too few positive events (as a guide, more than 100 events and at least 2 %
of the parent), and when the unstained control is brighter than the negative cells of a control. In the second
case set **Negative** to **Below the line of each control**.

**3. The matrix.** It is recomputed whenever something above changes. Spillover from a dye into a detector is

> (median of the positives − median of the negatives) in that detector, divided by the same difference in the
> primary detector.

Detectors that have no control are named under the heading and left uncompensated.

![The matrix and the spillover spreading matrix](images/en/ch5-2-matrix.png)

**4. The spillover spreading matrix (SSM).** Compensation removes the average spillover, but the negative
population in the receiving detector stays wider than it was. **Compute the spillover spreading matrix** shows
how large this is for every pair (Nguyen et al., *Cytometry A* 2013). The larger the value, the harder it is to
see dim positive cells in the column's detector on cells that are bright for the row's dye. The table is useful
when a panel is designed; it does not change the data.

**Apply the computed matrix** makes the matrix the compensation of the samples chosen in **Apply to**. The
message at the bottom of the window says how many samples were changed, and **Edit ▸ Undo** takes it back.

![A stained sample after the matrix was applied](images/en/ch5-4-plot.png)

### Where the first line is drawn

The positions proposed for the lines are IrisFlow's own choice:

- with an unstained control, the 99th percentile of the unstained control in that detector;
- without one, Otsu's threshold on the values as displayed;
- for a band, the median ± 2 robust SD of the events above the first line.

Always look at the histograms before you apply the matrix.

### AutoSpill

Where R and the package AutoSpill are installed ([chapter 11](11-features-that-use-r.md)), the window has two
more buttons:

- **Make scatter gates automatically** draws AutoSpill's scatter gate on every control as an ordinary polygon
  gate and makes it the parent population.
- **Compute with AutoSpill** computes the matrix by the method of Roca et al. (*Nat Commun* 2021): a robust
  regression for every pair of detectors, refined until no slope is left. It does not use the lines, the parent
  population or the unstained control.

**Matrix shown** then switches between the two matrices and their difference, and the button at the bottom
applies the one that is shown.

## 5.4 Checking the compensation

- **By eye.** Put two fluorescence parameters on a plot. A population that is positive for one dye only should
  lie level with the negative population, neither rising (undercompensated) nor falling below it
  (overcompensated). **N × N plots** ([chapter 3](03-plots-and-axes.md)) shows all pairs at once.
- **Against the uncompensated values.** Choose the same parameter under **Uncompensated** on a second plot.
- **Compensation check (CompensAID).** With R and the package CompensAID installed, **Tools ▸ Compensation
  check (CompensAID)** looks through all pairs of markers for the pattern of overcompensation and lists the
  pairs it suspects (Olsman et al., *Cytometry A* 2026). Open it with a gate of single cells selected. Pairs
  can be listed wrongly, so look at each of them with **Show in plot**. The values are not changed.

## 5.5 Things to know

- Changing a matrix does not move the gates. They stay at the same positions on the axes, and the counts are
  recomputed.
- Derived parameters ([chapter 8](08-quantitative-tools.md)) hold the values from the moment they were
  computed. After changing the compensation, recompute them.
- The matrix in use is saved in the workspace and named in the methods text
  ([chapter 13](13-methods-and-reproducibility.md)).
