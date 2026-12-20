# 11. Features that use R

Some methods exist only as R packages. IrisFlow can call them when R is installed next to it. This chapter says
which features these are, how to make R available, and what to expect.

## 11.1 How R is used

- **R is optional.** Gating, compensation, unmixing, statistics, layouts, UMAP, t-SNE, FlowSOM, Leiden and
  PhenoGraph are computed in Python and need nothing else.
- A feature that needs R is **offered only when R and its package are found**. Otherwise its button or menu
  entry is missing or greyed, with a note that says which package it needs.
- The **downloadable Windows and macOS versions contain no R**. The features of this chapter are for an
  IrisFlow that you install from source, on your own computer or on a server for the laboratory.
- IrisFlow starts R as a separate program for one calculation at a time, hands it the data and reads the result
  back. The methods are run with the settings of their authors unless a window offers a setting.

## 11.2 Making R available

1. Install R (4.x) so that the command `Rscript` works in a terminal.
2. Install the packages you want from CRAN, Bioconductor or the authors' repositories, as their own
   instructions say. Only the packages of the features you use are needed.
3. Start IrisFlow again. It asks R once, at the first use, which packages are there.

Two settings of the environment change where R is looked for:

| Variable | |
|---|---|
| `CYTOWB_RSCRIPT` | The `Rscript` to use, when it is not the one found on the `PATH`. Set it to `none` to switch all R features off. |
| `CYTOWB_R_LIBS` | A folder with R packages that is searched first, for example a library kept only for IrisFlow. |

```
CYTOWB_RSCRIPT=/opt/R/4.5.3/bin/Rscript CYTOWB_R_LIBS=$HOME/irisflow-rlib \
    ../.venv/bin/python -m cytowb.app --browser
```

**To see what was found**, open `/api/capabilities` on the address of your IrisFlow in the browser (for
example `http://127.0.0.1:8765/api/capabilities`). Under `r` it lists the version of R and, for every package,
its version or `null` when it is missing.

## 11.3 The features

### Quality of the acquisition

| Feature | Where | Package |
|---|---|---|
| **Check quality** — looks for stretches of the run in which the signal was unstable (a clog, air, a pressure change) | The button above the list of samples, **Tools ▸ Check quality**, or a double-click on the round mark of a sample | PeacoQC (Emmaneel et al., *Cytometry A* 2022) |
| The same check, or flowAI, with the result added to the sample: a parameter that is 1 for the events to keep and 0 for the flagged ones, and a population **good**. No events are deleted. | **Advanced analysis ▸ Other ▸ Compute on display values**, in the list of methods | PeacoQC; flowAI (Monaco et al., *Bioinformatics* 2016) |

**Check quality** removes nothing. It colours the round mark in the sample row by the share of events that
PeacoQC would remove, checked on all fluorescence parameters of every sample of the group shown: **Good** (below 5 %), **Mostly good** (below 15 %), **Note** (below 30 %) and **Bad**. These
limits are IrisFlow's own rule of thumb. Point at the mark to read the percentage. PeacoQC works on the compensated
values, flowAI on the uncompensated ones (flow rate, signal stability and dynamic range). Use both on original
samples, in which the events are in the order of acquisition, not on concatenated files.

### Compensation and unmixing

| Feature | Where | Package |
|---|---|---|
| **Compute with AutoSpill**, **Make scatter gates automatically** | The compensation wizard ([chapter 5](05-compensation.md)) | autospill (Roca et al., *Nat Commun* 2021) |
| **Compensation check** | **Tools ▸ Compensation check (CompensAID)** ([chapter 5](05-compensation.md)) | CompensAID (Olsman et al., *Cytometry A* 2026); also needs PeacoQC |
| **WLS**, **Poisson**, **Per-cell autofluorescence** | **Tools ▸ Spectra ▸ Other methods** ([chapter 6](06-spectral-unmixing.md)) | AutoSpectral, AutoSpectralRcpp (Burton et al., bioRxiv 2025; not peer reviewed) |

### High-dimensional analysis

| Feature | Where | Package |
|---|---|---|
| **Estimate cofactors with flowVS** — cofactors for arcsinh, estimated from the data (about a minute per parameter) | Advanced analysis, step 2 | flowVS (Azad et al., *BMC Bioinformatics* 2016) |
| **Choose the number of clusters automatically (R)** for FlowSOM. It tends to give few clusters; use it as a guide. | The FlowSOM window and step 6 | FlowSOM |
| A map made from a FlowSOM result, quick even for very many events | Right-click the FlowSOM row in the tree ▸ **Make an EmbedSOM map (R)** | EmbedSOM (Kratochvíl et al. 2019) |
| Clustering with **flowMeans** and **SPADE** | Advanced analysis, step 6 | flowMeans (Aghaeepour et al., *Cytometry A* 2011); spade (Qiu et al., *Nat Biotechnol* 2011) |
| **Compute MEM** — **MEM labels**, a short description of every cluster by the markers that set it apart | Advanced analysis, **7. Results** | MEM (Diggins et al., *Nat Methods* 2017) |
| **T-REX** — the regions of a map in which two conditions differ most | Advanced analysis, **7. Results** | Barone et al., *eLife* 2021 (uses FNN and fancycut) |
| Aligning batches on the principal components | Advanced analysis, step 5 | harmony (Korsunsky et al., *Nat Methods* 2019) |

### Batch correction

**Advanced analysis ▸ Other ▸ Batch correction** corrects the marker values themselves.

| Method | | Package |
|---|---|---|
| **cyCombine (no reference samples needed)** | Corrects within clusters without a reference sample; the condition can be given so that differences between conditions are kept. | cyCombine (Pedersen et al., *Nat Commun* 2022); also needs data.table |
| **CytoNorm (same reference sample in every batch)** | Learns the shift per cluster from a reference sample that was measured in every batch. | CytoNorm (Van Gassen et al., *Cytometry A* 2020) |
| **CytoNorm 2.0 (without reference samples)** | The same model, learned from the samples themselves. | CytoNorm |
| **gaussNorm (shifts between samples; no batches needed)** | Aligns the peaks of each marker between samples. | flowStats |

The tab is shown only when at least one of these packages is found. All methods run with the default settings
of their package, on arcsinh-transformed values; the corrected values are transformed back and added as new
samples to the group **Normalized**. The original samples stay as they are.

After a correction, **Evaluation of the correction** shows how much the differences between batches were
reduced and how much of the spread of the data was lost (`evaluate_emd` and `evaluate_mad` of cyCombine,
for any of the methods; for CytoNorm also the CV of the clusters over the training files). IrisFlow computes
none of these numbers itself. A correction that removes
batch differences can remove biology as well: look at the evaluation and at the plots before you use the
corrected samples.

## 11.4 Things to know

- **Time.** The first calculation after a start is slower, because R and its packages have to load. Several
  of the methods take minutes on large samples; the window says so where it is known.
- **Versions.** The version of the package is shown with the result. For maps, clusterings and the other
  unmixing methods it is also kept in the workspace and written into the methods text
  ([chapter 13](13-methods-and-reproducibility.md)); for the other features, note it yourself. Results can change between versions of a package.
- **Errors.** When R stops with an error, IrisFlow shows the message of R. A missing package and too few events
  for the method are the usual causes.
- **Citing.** A result computed with one of these packages is the work of its authors. Cite the paper of the
  method, not only IrisFlow.
