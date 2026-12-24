<p align="center"><img src="docs/assets/irisflow-logo.png" alt="IrisFlow" width="420"></p>

# IrisFlow

IrisFlow is an open-source application for analysing flow cytometry data: gating, compensation, spectral
unmixing, statistics, figures and high-dimensional analysis. It runs on your own computer in a web browser, or on a
server for a whole laboratory. The interface is available in English and Japanese.

<p align="center"><img src="docs/assets/screenshot.png" alt="IrisFlow: a quadrant gate on a population (synthetic data)" width="900"></p>

IrisFlow is under active development (version 0.1.1). It is a research tool and is not intended for clinical or
diagnostic use.

## Features

**Data**
- FCS files from conventional and spectral cytometers (including BD FACSDiscover A8 / S8 and Sony spectral
  analysers), and event tables in CSV
- Workspaces are small JSON files (`.cwb`) that refer to the data files; the measured files are never modified

**Gating and display**
- Rectangle, polygon, ellipse, range, quadrant and Boolean gates; gates shared within a group of samples
- Pseudocolour, contour, density, dot and histogram plots; linear, log, biexponential and arcsinh axes
- Overlays, back-gating by colour, N × N plots, index-sort plate view

**Compensation and unmixing**
- Compensation matrix editor, and a wizard that computes the matrix from single-stain controls
- Spectral unmixing (ordinary least squares) from single-stain controls, with a catalogue of reference spectra
- Optional, through R: AutoSpill, AutoSpectral, CompensAID

**Statistics and output**
- Statistics table (counts, frequencies, medians, means, CV, percentiles, stain index and others) with export
  to CSV / Excel, and graphs of the table (titration, dose response)
- Layout editor for figures; export to PNG, PDF and PowerPoint; a report of the whole workspace
- Bead calibration (MESF / ABC), absolute counts with counting beads, kinetics, derived parameters

**High-dimensional analysis**
- Dimensionality reduction: UMAP, t-SNE, opt-SNE, PaCMAP, EmbedSOM
- Clustering: FlowSOM, PhenoGraph, Leiden, flowMeans, SPADE
- Optional, through R: quality control (PeacoQC, flowAI), batch normalisation (CytoNorm, gaussNorm, cyCombine,
  Harmony), MEM, T-REX
- Export of a sample or population as AnnData (`.h5ad`)

**Exchange with other software**
- Import: FlowJo workspace files (`.wsp`, `.flowjo`), BD FACSDiva experiments (XML), Gating-ML 2.0
- Export: workspace, template and ACS files (`.wsp`, `.wspt`, `.acs`), Gating-ML 2.0

The algorithms are the published implementations (see [Acknowledgements](#acknowledgements)); IrisFlow does not
reimplement them.

A step-by-step manual is in [docs/manual](docs/manual/README.md) (日本語: [docs/manual/ja](docs/manual/ja/README.md)).

## Install and run

Ready-made packages for Windows and macOS (Apple silicon) are on the
[Releases page](https://github.com/Manabe-lab/irisflow/releases/latest). They include Python and need nothing else;
the features that use R are not part of them. To install from source:

Requirements: Python 3.12, Node.js 18 or later (only to build the interface), Linux, macOS or Windows.

```bash
git clone https://github.com/Manabe-lab/irisflow.git
cd irisflow
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
.venv/bin/pip install -r backend/requirements-advanced.txt   # optional: dimensionality reduction and clustering

cd frontend && npm install && npm run build && cd ..          # writes backend/cytowb/static/

cd backend
../.venv/bin/python -m cytowb.app --browser                   # opens IrisFlow in the default browser
```

To run it as a server without opening a window:

```bash
../.venv/bin/python -m cytowb.app --serve --host 127.0.0.1 --port 8765
```

### Where files go

| What | Default | Setting |
|---|---|---|
| Analysis results (concatenated samples, samples with UMAP / cluster parameters, normalised samples) | `~/Irisflow/derived/<name of the data folder>/` | `CYTOWB_DERIVED_DIR` |
| Files dropped onto the window | `~/Irisflow/uploads/` | `CYTOWB_UPLOAD_DIR` |
| Cache of the event data | `~/.cache/cytowb/` | `CYTOWB_CACHE` |
| Compensation presets, spectra catalogue | `~/.config/cytowb/` | `CYTOWB_CONFIG` |

Nothing is written to the folder of the measured data.

### Optional: features that use R

Features marked "through R" appear only when `Rscript` and the R package are found. Set `CYTOWB_RSCRIPT` to choose
the `Rscript` to use and `CYTOWB_R_LIBS` to add a library folder. Everything else works without R.

### Server for several users

With `CYTOWB_MULTIUSER=1` every user registers a name and a password and gets a separate workspace and folder
below `CYTOWB_USER_ROOT` (default `~/irisflow_data`). `CYTOWB_SHARED_DIRS` lists folders that every user may read.
The settings are described at the top of [`backend/cytowb/session.py`](backend/cytowb/session.py). Put the server
behind HTTPS if it is reachable from outside your network.

### Standalone packages (Windows / macOS)

The packages on the Releases page are built on Linux:

```bash
cd frontend && npm run build && cd ..
tools/windows/build_windows.sh     # dist/IrisFlow-<version>-setup.exe and -portable.zip (needs makensis)
tools/macos/build_macos.sh         # dist/IrisFlow-<version>-macos-arm64.zip (Apple silicon, not signed)
```

## Tests

```bash
cd backend
../.venv/bin/python -m pytest -q -m "not r" tests    # without the tests that need R
```

The tests use synthetic FCS files (`backend/tests/synth.py`). Tests that compare with public data sets or with
files that cannot be redistributed are skipped when those files are absent.

## About the name

In Greek mythology, Iris is the personification of the rainbow and a messenger of the gods. Both sides of the
name fit spectral flow cytometry: the rainbow stands for analysis that uses the full spectrum of light, and the
messenger for carrying biological information out of many fluorescence signals.

The logo shows Iris with a rainbow and a kingfisher, drawn in the style of an ancient mosaic. The flowing rainbow
stands for the full spectrum of fluorescence captured by spectral flow cytometry. In Ovid's *Metamorphoses*
(Book 11), Iris carries Juno's message in the story of Ceyx and Alcyone, who are turned into halcyons, birds
traditionally identified with the kingfisher; the blue of a kingfisher's feathers is itself a structural colour,
made by how the feather scatters light.

## Acknowledgements

IrisFlow builds on the work of many authors. Please cite the methods you use.

- FCS reading, gating XML, transforms: [FlowKit / FlowIO / FlowUtils](https://github.com/whitews/FlowKit) (White et al. 2021)
- UMAP: umap-learn (McInnes, Healy, Melville 2018) · t-SNE: openTSNE (Poličar et al. 2024) ·
  opt-SNE: Multicore-opt-SNE (Belkina et al. 2019) · PaCMAP: pacmap (Wang et al. 2021) · EmbedSOM (Kratochvíl et al. 2020)
- FlowSOM (Van Gassen et al. 2015; Python port: Couckuyt et al. 2024) · PhenoGraph (Levine et al. 2015) ·
  Leiden: scanpy / leidenalg (Traag et al. 2019) · flowMeans (Aghaeepour et al. 2011) · SPADE (Qiu et al. 2011)
- PeacoQC (Emmaneel et al. 2022) · flowAI (Monaco et al. 2016) · CytoNorm (Van Gassen et al. 2020) ·
  cyCombine (Pedersen et al. 2022) · Harmony (Korsunsky et al. 2019) · AutoSpill (Roca et al. 2021) ·
  MEM (Diggins et al. 2017) · T-REX (Barone et al. 2021)

`backend/cytowb/r/trex/` holds unmodified files of [T-REX](https://github.com/cytolab/T-REX) under their MIT
licence (see the `LICENSE` file in that folder).

## Trademarks

All product and company names are trademarks of their respective owners. They are named here only to describe
which files IrisFlow can read and write. IrisFlow is an independent project and is not affiliated with, endorsed
by or supported by any of these companies.

## Licence

Copyright (C) 2026 Ichiro Manabe.

IrisFlow is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any
later version. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the
implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See [LICENSE](LICENSE).
