# SPADE (Qiu et al. 2011, Nat Biotechnol 29:886): density-dependent downsampling, agglomerative clustering of the
# downsampled events into about k clusters, and assignment of every event to the cluster of its nearest
# downsampled neighbour. The steps and their settings are those of the package's own SPADE.driver(); the values
# arrive already transformed (the scale the app clusters on), so no transformation or compensation is applied here.
# args: values.csv (one event per row, header)  output.txt  k  downsampling_target_percent  seed
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages({library(flowCore); library(spade)})
x <- as.matrix(read.csv(args[1], header = TRUE, check.names = FALSE))
k <- as.integer(args[3]); pct <- as.numeric(args[4])
set.seed(as.integer(args[5]))
dir <- tempfile("spade_"); dir.create(dir)
f <- file.path(dir, "in.fcs"); f_density <- file.path(dir, "density.fcs"); f_down <- file.path(dir, "down.fcs")
write.FCS(flowFrame(x), f)
cols <- colnames(x)
same <- flowCore::linearTransform(a = 1, b = 0)
SPADE.addDensityToFCS(f, f_density, cols = cols, comp = FALSE, transforms = same)
SPADE.downsampleFCS(f_density, f_down, exclude_pctile = 0.01, target_pctile = NULL, target_number = NULL, target_percent = pct)
# from here the package's SPADE.FCSToTree() and SPADE.addClusterToFCS() are followed step by step with its own
# functions, without their file output: writing the tree as GML fails with the current igraph
data <- exprs(read.FCS(f_down, transformation = FALSE, truncate_max_range = FALSE))[, cols, drop = FALSE]
if (nrow(data) > 50000) data <- data[sample(1:nrow(data), 50000), ]
if (nrow(data) == 0) stop("no events left after downsampling")
clust <- spade:::SPADE.cluster(data, k)
keep <- !is.na(clust$assign)  # clusters of a single event are dropped, as SPADE does
assign <- spade:::SPADE.assignToCluster(x[, cols, drop = FALSE], data[keep, , drop = FALSE], clust$assign[keep])
tree <- spade:::SPADE.clustersToMST(clust$centers)
mst <- igraph::as_edgelist(tree, names = FALSE)
lay <- igraph::layout_with_kk(tree)  # SPADE.driver draws the tree with igraph's Kamada-Kawai layout
writeLines(c(paste0("version\t", as.character(packageVersion("spade"))),
             paste0("edges\t", paste(apply(mst, 1, paste, collapse = "-"), collapse = ",")),
             paste0("layout\t", paste(sprintf("%.5g:%.5g", lay[, 1], lay[, 2]), collapse = ",")),
             as.character(as.integer(assign))), args[2])
