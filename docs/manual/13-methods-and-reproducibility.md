# 13. Methods text and reproducibility

A flow cytometry result should be reportable — which software and versions, how the data were compensated, on
which axes the gates were drawn, how each number is defined — and repeatable. This chapter shows what IrisFlow
records for that, and what remains for you to record.

## 13.1 The draft of the Methods text

**File ▸ Draft the Methods text…** writes a draft for the Methods section of a paper from what the workspace
records.

![The draft of the Methods text](images/en/ch13-1-methods.png)

Choose the language of the text (**English** or **日本語**) and the **Scope**: the group shown or all samples.
The text can be edited in the window, copied with **Copy**, or written to a file with **Save text**. Edits made
in the window are not kept; the draft is built again from the workspace each time.

| Section | What it says |
|---|---|
| **Software** | The version of IrisFlow and of the libraries that did the work (FlowIO, FlowUtils, FlowKit, numpy, scipy, pandas), and the number of files |
| **Acquisition** | The instrument named in the files (`$CYT`) |
| **Compensation** | For how many samples the matrix of the file was used, a matrix computed here from single-stain controls, an edited or imported matrix, none, or values unmixed by the instrument; a spectral unmixing recomputed here, with the numbers of detectors and reference spectra |
| **Axis transforms** | The transform and its settings for every parameter a gate uses |
| **Gating** | The gating tree of one sample (the sample on display, when it has gates): name, kind of gate and parameters of every population |
| **Statistics** | The definition of every statistic in use, for example how the robust CV or the Stain Index is computed |
| **Calibration to molecules per cell** | For each calibration a table uses: the bead sample, the number of bead populations, the fitted line and R² |
| **Dimension reduction and clustering** | For every result: method, number of events and population, the parameters used, transforms and scaling of the input, settings, random seed and package versions |

A section appears only when the workspace has something to say in it.

**What the draft does not contain**: references, antibodies and fluorochromes, staining and acquisition
conditions, the instrument settings, and the reasons for your gating strategy. It also names no results of
quality checks or batch corrections. Add these, and cite the methods you used: IrisFlow itself, the libraries
it rests on, and the paper of every method behind a result (the on-screen help of each method names it; see
also [chapter 11](11-features-that-use-r.md)).

Treat the text as a draft. It states facts in a fixed order; a Methods section needs your sentences.

## 13.2 What is recorded with a result

- **Maps and clusterings.** Right-click a result row in the tree ▸ **Conditions / keep under a name…** to see
  how it was computed: method, sample, the cells used, the parameters, the input values, the settings, the
  random seed, the package versions and the time of the calculation. Computing a method again replaces its
  result; to compare settings, first keep the result under a name of its own
  ([chapter 10](10-high-dimensional-analysis.md)).
- **Compensation.** The matrix in use is stored in the workspace for every sample, together with the controls
  it was computed from ([chapter 5](05-compensation.md)).
- **Unmixing.** The reference spectra, the detectors and the method are stored
  ([chapter 6](06-spectral-unmixing.md)).
- **Gates.** Every gate is stored with its coordinates in data values, not as a drawing on the screen, and the
  axis settings are stored with them.
- **Tables.** The definition of each table is stored, not its numbers: opening the workspace computes the
  values again from the data.

## 13.3 What makes an analysis repeatable

| | |
|---|---|
| **The measured files are never changed.** | IrisFlow only reads FCS files. Everything it computes goes into the workspace or into new files ([chapter 2](02-data-and-workspaces.md)). |
| **The workspace holds the whole analysis.** | Opening the `.cwb` with the same data files gives the same gates, statistics and layouts. |
| **Gate membership is exact.** | An event is inside a gate by its own position, not by the cell of the plot it is drawn in. Counts do not depend on the size or resolution of the plot. |
| **Statistics use all events.** | They are computed on the compensated linear values of all events of a population, not on what the plot shows. |
| **Random steps use a recorded seed.** | Maps, clusterings and downsampling take a seed, which is shown in the window and recorded. |
| **Computed parameters are files.** | Maps and cluster numbers are written into a new FCS file next to the others of its kind (`…_derived.fcs`); the result does not have to be computed again to be seen again. |

To archive an analysis, or to deposit it with a paper, use **File ▸ Save everything (ZIP)**: the workspace and
every data file it uses, the derived ones included, in one file. For readers without IrisFlow, add the gates
as Gating-ML and the table of statistics as CSV ([chapter 12](12-exchange-with-other-software.md)).

## 13.4 Limits

- **The same seed does not guarantee the same map everywhere.** UMAP, t-SNE and the clustering methods give
  the same result on the same computer with the same versions. On another computer, or after a library was
  updated, the result can differ in detail while showing the same structure. A few methods vary from run to
  run even with a fixed seed; the window says so. Keep the derived files: they *are* the result.
- **Versions change results.** An update of IrisFlow or of a library can change a number, usually in the last
  digits, sometimes more (a different default, a corrected error). Note the versions from the draft at the
  time of the analysis, and keep the installer or the commit of the version you used.
- **What was not recorded cannot be reported.** Results computed before conditions were recorded show a note
  instead of the conditions; compute them again.
- **Other programs count differently.** See [chapter 12](12-exchange-with-other-software.md) before comparing
  counts with another program.
