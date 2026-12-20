# 10. High-dimensional analysis

Maps (UMAP, t-SNE and others) and clustering (FlowSOM, Leiden, PhenoGraph): the quick route from a plot, how to
read and use the results, and the step-by-step screen for larger analyses.

## 10.1 Two routes

| | Use it when |
|---|---|
| **From the plot** — **Analysis ▸ Dimensionality reduction** / **Clustering**, or the right-click menu of a population | You want a map or clusters of one population of one sample, computed on the values as you see them on the plots. |
| **Advanced analysis (step by step)** — at the end of the **Analysis** menu | You want to combine several samples, choose the transform and scaling yourself, compare clusters between conditions, or correct batch effects. |

Both give the same kind of result: **new parameters** of the sample. A map adds two parameters (`UMAP_1`,
`UMAP_2`), a clustering one (`FlowSOM`, holding the cluster number of every event). They are used on the axes,
in gates, in statistics and in layouts like any other parameter.

**Where the result is kept.** The measured file is never changed. IrisFlow writes a copy with the added
parameters (`<name>_derived.fcs`) to `Irisflow/derived/<name of the data folder>/` in your home folder, and
this copy takes the place of the sample in the workspace, with all its gates. A result that has been saved is
not overwritten: computing again makes a further file.

## 10.2 From the plot

Show the population you want to analyse, usually live single cells of the kind you are interested in, and
choose a method from the **Analysis** menu.

![The window of a method](images/en/ch10-1-umap.png)

- **Parameters to use** — tick the markers that should decide the result. Leave out markers you gated on to get
  this population, viability dyes, and anything that is not biology. Scatter is off to start with.
- The settings of the method are at the top; they start at the defaults of the library that is used.
- **Random seed** — the same value gives the same result on the same data.

The input is the compensated value **on the axis transform of each parameter**, that is, what you see on the
plots. Check the axes of the markers first ([chapter 3](03-plots-and-axes.md)): a marker whose negative
population is spread over half the axis will dominate the result. Parameters on a log axis with values of 0 or
below cannot be used; the window names them, and they can be used after changing the axis to Biex.

Raw detectors of spectral data and the choice of other transforms are offered only in the advanced analysis.

### The methods

| Method | | |
|---|---|---|
| **UMAP** | Map | McInnes et al. 2018 (umap-learn). |
| **t-SNE** | Map | openTSNE, with the learning rate of Belkina et al. 2019. |
| **opt-SNE** | Map | Belkina et al. 2019, the authors' program. Where it is installed. |
| **PaCMAP** | Map | Wang et al. 2021; aims to keep both local structure and the overall arrangement. |
| **FlowSOM** | Clusters | Van Gassen et al. 2015 (Python version). Fast; you set the number of clusters. |
| **Leiden** | Clusters | Traag et al. 2019, as run by scanpy. A higher resolution gives finer clusters. |
| **PhenoGraph** | Clusters | Levine et al. 2015. Slow: about a minute for 50,000 events. |

For FlowSOM, **Choose the number of clusters automatically** is offered where R is installed
([chapter 11](11-features-that-use-r.md)). It tends to give too few clusters. Treat it as a guide; for a finer
view set 20 to 30 by hand and merge clusters afterwards.

A map shows which cells are similar. Distances between islands, and the size of an island, do not carry a
simple meaning, and a different seed gives a different picture. Clusters are a proposal: check each one against
its markers before you name it.

## 10.3 Reading the result

After a map is computed, the plot switches to its two axes. After a clustering, the plot is coloured by cluster.

![Clusters on a map](images/en/ch10-2-clusters.png)

- Each result has a row under the sample in the tree (*UMAP*, *FlowSOM · 5 clusters*). Click it to see it again;
  right-click it for what can be done with it.
- The display **Colour by population** shows the clusters in colour on any pair of axes.
- **Click the numbers in the legend** to choose clusters and make a population of them. From there on it is an
  ordinary population: open it, gate inside it, add it to the table.
- Right-click the result row for **Make every cluster a population** and **Make populations from chosen
  clusters…**; the row also lets you keep a result under a name or delete it.

### What the clusters are

**Analysis ▸ Cluster results…** opens the screen that characterises the clusters.

![Cluster results](images/en/ch10-3-results.png)

- **The table** — one row per cluster: number of events, percentage, and the median of every marker as a heat
  map. **Colour** switches between z-score and other scalings; **Order by similarity** sorts markers and
  clusters so that similar ones are next to each other.
- **Name** — type what the cluster is (`CD4 T`, `B`, …). The names appear in legends and in the table of
  statistics.
- **Tick clusters** to make a population of them, for example two clusters that are the same cell type.
- **Map per parameter** — the map coloured by each marker in turn.
- Further down: the distribution of every marker per cluster (violins) and the counts.
- **Open this map in the gating screen** takes you back to the plot, and **Save as h5ad** writes the data for
  Python tools such as scanpy.

The clusters can be used as columns of the table of statistics without making populations
(**Cluster columns**, [chapter 7](07-table-of-statistics.md)) and in layouts
([chapter 9](09-layouts-and-figures.md)).

## 10.4 The advanced analysis

**Analysis ▸ Advanced analysis (step by step)** leads through a complete analysis. The steps are tabs; you can
go back at any time.

![The steps of the advanced analysis](images/en/ch10-4-advanced.png)

| Step | |
|---|---|
| **1. Samples** | Choose the samples and the population. Several samples are merged into a new sample (group *Concatenated*); the parameter `SampleID` says which sample every event came from. The original samples are unchanged. |
| **2. Parameters and transforms** | Choose the markers and the transform of each (arcsinh with a cofactor, Biex, …). Where R is installed, flowVS can estimate the cofactors. |
| **3. Feature selection** | Gives every parameter a score on its transformed values (dip statistic for multimodality, CV, MAD or variance) and can select the top N. Useful when there are many parameters; parameters without variance are named. |
| **4. Scaling** | Puts the markers on a common scale. The default is a robust z-score (median and MAD), with values beyond 5 clipped. |
| **5. PCA / integration (optional)** | Reduce to principal components, and align batches with Harmony. |
| **6. Compute** | Maps and clusterings, with more methods and settings than the menu, among them the fraction of events kept when downsampling. |
| **7. Results** | The cluster results of 10.3. |
| **8. Compare** | For a combined sample: the share of every cluster per sample, side by side by condition. |

Three more tools are under **Other**:

- **Compute on display values** — the quick route of 10.2, inside this screen.
- **Apply a map** — a FlowSOM map computed on one sample can be saved and applied to other samples, so that
  their events fall into the same clusters. Use this, or a combined sample, when clusters are to be compared
  between samples: clusterings computed separately do not correspond.
- **Batch correction** — corrects shifts between acquisition days on the marker values and adds the corrected
  samples to a new group. The methods are R packages ([chapter 11](11-features-that-use-r.md)).

**8. Compare** shows the values and writes tables; it does not run tests. The unit for a comparison between
conditions is the sample, not the cell, and at least three samples per condition are desirable.

## 10.5 Things to know

- **Time.** UMAP on 20,000 events takes well under a minute, and the time grows with the number of events.
  t-SNE and PhenoGraph are the slow ones; the screen warns above 200,000 events. Downsample, or analyse one
  population, when it takes too long.
- **Reproducibility.** The methods, their versions, the parameters used and the settings are recorded with the
  result and written into the methods text ([chapter 13](13-methods-and-reproducibility.md)). Right-click a
  result row to see the conditions it was computed with.
- **Standalone versions.** The downloadable Windows and macOS versions do not contain every method (for
  example no opt-SNE, and nothing that needs R). Methods that cannot be computed are not offered.
