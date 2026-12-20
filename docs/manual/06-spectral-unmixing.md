# 6. Spectral unmixing

How IrisFlow treats data from spectral cytometers, how to define reference spectra from single-stain controls,
and how to judge the result.

## 6.1 Files that were unmixed by the instrument

Spectral cytometers usually write files in which the unmixing has already been done. Such a file holds two sets
of values: the unmixed fluorescence, one parameter per dye, and the raw detectors.

IrisFlow uses the **values unmixed by the instrument as they are**. They are the parameters offered on the axes
(group **Fluorescence (unmixed by the instrument)**). Gating, statistics and all analyses work on them as on
any other data, and no compensation matrix is involved.

The raw detectors are kept out of the way. Tick **Offer parameters not used for analysis on the axes** above
the plot to see them (group **Raw detectors (spectral)**).

For most work this is all there is to it. The rest of this chapter is for the cases in which you want to unmix
the raw detectors yourself: the file was not unmixed, a dye or the autofluorescence was not in the instrument's
model, or you want to see how good the unmixing is.

## 6.2 The window "Spectra and unmixing"

**Tools ▸ Spectra** opens the window. It always works on **the sample and the population shown in the plot**,
so choose them before you open it.

The window holds one *definition* for the whole workspace: a list of reference spectra, one per dye, and any
number of autofluorescence spectra. From it IrisFlow recomputes the amount of every dye in every event by
ordinary least squares (OLS) and adds the results to the axes as new parameters named `dye (OLS)`. The
instrument's own values stay untouched next to them. Instruments do not use plain OLS, so the two sets of
values do not agree exactly.

There are three ways to get reference spectra:

- **Use the reference spectra in the file** — shown when the file carries the spectra the instrument used.
- **Add a spectrum from a control** — from your single-stain controls (6.3).
- **Catalogue of spectra** — a set saved earlier (6.5).

## 6.3 Reference spectra from single-stain controls

Open the single-stain controls, the unstained control and the samples together. Then, for each dye:

1. Select the single-stain control and gate its positive events. A **Range** gate on a histogram of the
   brightest detector is enough.

   ![The positive events of a single-stain control](images/en/ch6-1-positive.png)

2. Click the gate in the tree, so that the plot shows its population, and open **Tools ▸ Spectra**. The line
   **Positive population** says what will be used.
3. Type the name of the dye, choose the unstained control under **Negative** (and a gate of it, when it has
   one), and press **Add as a dye**.

   ![Adding the spectrum of one dye](images/en/ch6-2-add.png)

The spectrum is, for every detector, the median of the positive events minus the median of the negative ones,
scaled so that the brightest detector is 1. Adding a spectrum under a name that exists replaces it.

**Autofluorescence.** Select the unstained control (or a gate in it), open the window, type a name such as
`AF` and press **Add as autofluorescence**. The median of that population is taken as it is. Cells of
different kinds can have different autofluorescence: gate each kind in the unstained control and add one
spectrum per population, each under its own name.

When all spectra are in, the window shows them as curves, with the peak detector of each:

![The reference spectra and their similarity](images/en/ch6-3-spectra.png)

- The **✕** behind a name removes that spectrum.
- **Similarity of the spectra** is the cosine similarity of every pair. Pairs close to 1 are hard to separate
  and will spread into each other. The **condition number** summarises this for the whole set: the larger it
  is, the more the noise is amplified by the unmixing.
- **Check of the controls** appears when a control looks doubtful: few positive events, a dim control, events
  at the upper limit of a detector, or a spectrum that differs between the dim and the bright positive events.
  It is advice only; no value is changed.

With **Add the recomputed values (OLS) to the axes** ticked (it is by default), the new parameters are on the
axes of every sample that has these detectors:

![A stained sample on two unmixed parameters](images/en/ch6-5-unmixed.png)

**Clear definition** removes the definition and its parameters. Gates drawn on those parameters depend on the
definition, so settle the spectra before you gate.

### Conventional instruments

The same window can be used when there are as many dyes as detectors. **Apply as compensation matrix** then
turns the spectra into an ordinary compensation matrix for all samples ([chapter 5](05-compensation.md)).

## 6.4 Judging the result

Select a fully stained sample and open the window again.

![Residuals and the spreading matrix](images/en/ch6-4-residuals.png)

**Residuals.** **Compute residuals** shows, per detector, the light that the reference spectra do not explain:
raw value minus the sum of dye amount × spectrum, as the median over the population and in % of the signal.
With complete and correct spectra the bars stay near 0 on every detector. Residuals that collect on particular
detectors point to a dye without a reference, a reference that does not fit, or autofluorescence that is not
in the model. The strip under the bars repeats this for the events sorted from dim (top) to bright (bottom).
The residual of each event is also offered on the axes as **Unmixing residual (OLS)** (0–1), so events that
are explained badly can be looked at and gated out.

**Spillover spreading matrix.** **Compute the spreading matrix** shows how far the negative population of the
column's dye spreads on cells that are bright for the row's dye (Nguyen et al., *Cytometry A* 2013), from the
controls you used for the spectra. Large values mark pairs in which dim populations are hard to see. Spectra
taken from the file or from the catalogue, and autofluorescence, have no row.

**All-by-N plots.** At the end of the window one dye is put on the Y axis against each of the others. On a
single-stain control with its own dye on the Y axis, the positive population must run straight; one that leans
or bends shows spillover that is left. Click a plot to put its two axes on the main plot. When there is more
than one set of values, **Value** chooses which is shown.

**Compensation check (CompensAID)** ([chapter 5](05-compensation.md)) can be run on unmixed values as well.

## 6.5 The catalogue of spectra

**Save the current set** stores the definition under a name, outside the workspace (in the settings of this
computer; per account on a server). In another workspace:

- **Use this set** replaces the definition with the saved set.
- **Add to the current definition** adds all its spectra; a click on a single name adds only that one.

A set can be used only for data with the same detectors. Spectra also depend on the detector gains and the
laser settings: use a set only for data acquired with the same settings. Spectra from the catalogue have no
controls behind them, and therefore no row in the spreading matrix.

## 6.6 Other ways to compute

Under **Other methods**, one more set of values can be added next to the OLS values:

| Method | | Needs |
|---|---|---|
| **WLS** | Weighted least squares: detectors with a high signal count less. Adds `dye (WLS)`. | R, AutoSpectral |
| **Poisson** | Treats the spread of a detector as growing with its brightness and re-weights every event. Adds `dye (Poisson)`. | R, AutoSpectral |
| **NNLS** | Does not allow amounts below 0. Negative populations pile up at 0 and change shape. Adds `dye (NNLS)`. About a minute for a million events. | — |
| **Per-cell autofluorescence** | Extracts several autofluorescence spectra from the unstained sample shown and picks, for every event, the one that fits best. Adds `dye (AutoSpectral)`. | R, AutoSpectral, AutoSpectralRcpp |

The methods from AutoSpectral come from a preprint that has not been peer reviewed (Burton et al., bioRxiv
2025). Treat their values as a second opinion next to OLS. For R see
[chapter 11](11-features-that-use-r.md).

## 6.7 Things to know

- Negative values after unmixing are normal. They are measurement noise around 0 and must be kept for correct
  medians. Use a biexponential axis ([chapter 3](03-plots-and-axes.md)) to see them.
- Changing the definition changes the recomputed values in every sample. Gates stay at their positions on the
  axes.
- The definition is saved in the workspace.
