# 12. Exchange with other software

IrisFlow reads the gates of analyses made elsewhere and writes its own gates and data in formats other
programs read. This chapter lists what goes in and out, and how exact each route is.

## 12.1 Overview

| Direction | Format | What is carried |
|---|---|---|
| In | FlowJo 10 workspace (`.wsp`), FlowJo 11 workspace (`.flowjo`), ACS container (`.acs`) | Gates, axis settings and compensation of every sample |
| In | FlowJo template (`.wspt`) | Gates, onto the sample on display |
| In | FACSDiva experiment (`.xml`) | Gates, axis settings and compensation of every tube |
| In | Gates recorded by FACSChorus inside its FCS files | Gates |
| In | Gating-ML 2.0 (`.xml`) | Gates, onto the sample on display |
| Out | FlowJo workspace (`.wsp`), template (`.wspt`), ACS (`.acs`) | Gates, axis settings, compensation, keywords, groups, statistics |
| Out | Gating-ML 2.0 (`.xml`) | The gates of one sample |
| Out | FCS, CSV | Events of a sample or a population |
| Out | AnnData (`.h5ad`) | Events with transformed values, clusters, maps and gates, for single-cell tools |

## 12.2 Opening a workspace of other software

Open the file with **File ▸ Open / Add…** or drop it on the window, like a data file.

1. IrisFlow first opens the data files the workspace points at, when they are found on this computer at the
   recorded place or next to the workspace file. Files that are already open are used as they are.
2. Each sample of the workspace is matched to an open sample **by file name**.
3. The gates, the axis settings and the compensation matrix are taken over. The message says how many gates
   went into how many samples; samples of the workspace that are not open are skipped and counted.

If the data are somewhere else, open the FCS files first and the workspace afterwards.

A **template** (`.wspt`) has no samples: its gates are copied onto the sample on display.

### How the gates arrive

| In the workspace | In IrisFlow |
|---|---|
| Rectangle, range | The same |
| Polygon | Polygon |
| Ellipse | A polygon that follows the outline |
| Quadrants, curly quadrants, quadrants with tilted arms | Quad, Curly quad and Spider gates (in a template, tilted quadrants stay four polygons) |
| Boolean gates (and, or, not) | Boolean gates |

The axes are set to those of the workspace, so the straight edges of a polygon lie where they were drawn.
IrisFlow has one axis setting per parameter for all samples. A gate on a parameter that the other program
computes with a spectral matrix of its own cannot be reproduced and is listed as left out.

### Checking the counts

A FlowJo 11 file and a FACSDiva experiment keep the number of events of every gate. IrisFlow compares each
imported gate with that number and reports the result: how many gates match and, when some do not, the largest
difference, with a window that lists them all.

- **FlowJo 11** counts polygons, ellipses and tilted quadrants after rounding the events to the cells of the
  plot. IrisFlow tests the exact position of an event. Small differences near the edge of such gates are
  therefore expected; rectangles and ranges agree exactly.
- **FACSDiva** does not publish the format of its XML. It is read the way the R package CytoML reads it, and
  small differences can occur. Where the experiment has a global worksheet, its gates are used for the tubes
  without gates of their own.
- A FlowJo 10 `.wsp` stores no counts, so there is nothing to compare with.

### Gates of FACSChorus

FCS files written by BD FACSChorus (FACSDiscover S8 / A8, FACSMelody) carry the gates of the recording. When
such files are open, the File menu shows **Import FACSChorus gates**.

- Rectangles are exact.
- Polygons on linear and log axes keep their outline. Polygons on a biexponential axis are **approximate**:
  FACSChorus does not record the width of that axis, so events near the edges can fall differently.
- The automatic gates *Saturated* and *Unsaturated* and populations combined from others are not imported.
- The files hold no counts to compare with.

## 12.3 Saving for FlowJo

**File ▸ Save…** and **File ▸ Download workspace…** offer the formats in one list:

| Format | |
|---|---|
| **FlowJo workspace (.wsp)** | All samples with their gates. The FCS files are not included; keep them where the receiver can find them. |
| **FlowJo template (.wspt)** | The gates of the sample on display, without data. |
| **FlowJo ACS (.acs)** | The workspace and the FCS files in one file. |

What is written:

- Rectangles, ranges, polygons, ellipses and Boolean gates as the corresponding gates. Quadrants become four
  rectangles with open sides, Curly quads are written as such, Spider gates as four polygons.
- The axis settings (linear, log, Biex, logicle, arcsinh), the compensation matrix, keywords and groups.
- The statistics added to a population (chapter 7), with the value IrisFlow computed. The receiving program
  computes its own values when it opens the file. The mode, and statistics on parameters that exist only in
  IrisFlow (values unmixed here), are left out; the message after saving says so.

Tables, layouts, derived parameters, maps and clusters stay in the IrisFlow workspace (`.cwb`): save that as
well.

The exported files are read back by the library FlowKit with the same counts; this is tested automatically.
They have **not been opened in FlowJo itself** during development. After the first transfer, compare the counts
of a few gates in both programs, keeping in mind the rounding described in 12.2.

## 12.4 Gating-ML 2.0

Gating-ML is the standard of ISAC for describing gates. It is read by FlowKit, by the flowCore family in R and
by other tools. Choose **Gating-ML 2.0 (.xml)** in **File ▸ Save…** or **Download workspace…**. One file holds
the gating tree of **one sample**, the one on display; a Gating-ML file names no data file.

| Gate | Written as |
|---|---|
| Rectangle, range, quadrants | RectangleGate in raw values. Exact. |
| Polygon, ellipse, Spider on a linear, log, logicle or arcsinh axis | PolygonGate or EllipsoidGate on the transformation of that axis. |
| The same on a **Biex** axis | Gating-ML has no Biex transformation. The outline is written as a polygon in raw values whose edges are cut into many short pieces. This is an approximation. |
| Boolean gates | BooleanGate |
| Curly quads; gates on parameters that exist only in IrisFlow | Left out and listed in the message |

The compensation matrix in use is written into the file, and the gates refer to it.

After writing, IrisFlow tests the events of the sample against the gates as written and reports every gate
whose count differs from its own. Names are a second point: an id in Gating-ML cannot hold spaces or `+`, so
such characters become `_`; the original name is kept inside the gate (`custom_info`).

### Reading a Gating-ML file

Display the sample that is to receive the gates, then choose the `.xml` file in **File ▸ Open / Add…** (or drop
it on the window). A Gating-ML file names no data file, so its gates are added to the sample on display, like a
template; use **Apply to group** to give them to the other samples. **Undo** takes the import back.

A gate of the sample that has the same name under the same parent is replaced by the gate of the file. The
gates under it, the boolean gates that use it, its statistics and its colour are kept. The replaced gate becomes
this sample's own gate, as when a gate is edited on one sample.

| In the file | Becomes |
|---|---|
| RectangleGate of 1 or 2 dimensions | Range or rectangle gate in raw values. |
| QuadrantGate | One range or rectangle gate for each quadrant. Two dividers with one value each become a quadrant gate. |
| PolygonGate, EllipsoidGate (2 dimensions) on a logicle, arcsinh, log or linear scale | Polygon or ellipse gate. The axis of the parameter is set to the transformation of the file when it is not that already, as for a workspace. |
| The same on a scale that cannot be matched: hyperlog, raw values on a parameter shown on a Biex or other non-linear axis, or a second transformation for one parameter | A polygon whose edges are cut into many short pieces. This is an approximation. The axis is left as it is. |
| BooleanGate (and, or, not) of gates with the same parent | Boolean gate |
| Boolean gates that use a complement or combine gates of different parents; gates on a ratio of two parameters; rectangles and ellipsoids of 3 or more dimensions | Left out and listed in the message, together with the gates under them |

Compensation: when the gates refer to a matrix of the file, or to the matrix of the data file ("FCS"), the
matrix of the sample is set to it and switched on, and the message says so. This also changes what the gates
already on that sample count. A sample has one matrix, so when a file refers to several, the first is used and
the gates on the others are left out. A gate the file defines on uncompensated values of a compensated
detector reads the uncompensated values.

For every gate taken as an approximation, IrisFlow tests the events of the sample against the gate as the
file has it and reports the gates whose events differ. On a Biex axis the events beyond the top of the axis
are shown at its end; a polygon of the file that reaches past the end does not count them.

Names: the id of a gate is its name. Files written by IrisFlow keep the original names, and those are used.

The import was tested with the compliance tests of the standard (47 files with the expected result for every
event). The gates that are imported select exactly those events, with two exceptions: an ellipse written in
raw values on a parameter shown on a log axis (taken as a polygon, 1 event of 13,367), and one quadrant with
15 events whose value equals the divider once rounded to single precision, in which IrisFlow holds the events.

## 12.5 Events: FCS, CSV, h5ad

### One sample or one population

Right-click a sample ▸ **Export (all events)**, or a population in the tree ▸ **Export (this population)**:

| | |
|---|---|
| **FCS** | The values of the original file (uncompensated), with the compensation matrix carried over in the file. |
| **CSV (all parameters)** | Linear values, compensated when compensation is applied. |
| **CSV (all parameters + population columns)** | The same, with one column per population: 1 for the events inside, 0 for the others. For samples only. |
| **CSV (for SCALA)** | Scatter, fluorescence and imaging features only. |
| **h5ad** | An AnnData file: `X` = transformed values (arcsinh with the cofactors chosen in step 2 of the advanced analysis, or the defaults), `raw` = linear values, `obs` = clusters, sample, one column per gate and the keywords, `obsm` = UMAP / t-SNE coordinates. |

### Many samples at once

**File ▸ Export / Concatenate…** works on the samples of the group shown:

- **Export FCS** / **Export CSV** writes the chosen population of every ticked sample. The file names are
  built from a prefix and items you add: the sample name, the population name, keywords. A preview shows the
  names, and a warning appears when two files would get the same name.
- **Concatenate** joins samples into a new sample: all into one, every *n* samples in the order of the list, or
  per value of a keyword. A number of events per sample can be set (taken at random), and numeric keywords can
  be added as parameters; `SampleID` is always added, so the origin of every event stays known. The new samples
  appear in the group **Concatenated**. Samples with different parameters or different compensation matrices
  cannot be joined.

### Tables and pictures

The table of statistics is saved as CSV, Excel or HTML ([chapter 7](07-table-of-statistics.md)); plots, layouts
and reports as PNG, PDF, PowerPoint or HTML ([chapter 9](09-layouts-and-figures.md)).

## 12.6 Moving an IrisFlow analysis

| To | Use |
|---|---|
| Another computer with IrisFlow, data included | **File ▸ Save everything (ZIP)** — the workspace and every data file it uses; opening the ZIP continues the work |
| The same data in another place | The workspace (`.cwb`) alone; see [chapter 2](02-data-and-workspaces.md) for how missing data are found |
| The same panel in the next experiment | A template (`.cwt`) |

## 12.7 Things to know

- **Compare counts after every transfer.** Programs differ in how they treat events exactly on an edge, how
  they round, and how they draw a biexponential axis. A few events of difference at the edge of a polygon are
  normal; a large difference means that a gate or an axis did not transfer.
- **Names matter.** Samples are matched by file name, so renamed FCS files are not found.
- **Biexponential axes** are specific to each program. Gates drawn on them transfer exactly between IrisFlow
  and FlowJo workspaces, which share the definition, and only approximately to other formats.
