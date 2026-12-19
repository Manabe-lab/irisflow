# flowMeans (Aghaeepour et al. 2011, Cytometry A 79:6): k-means with many clusters, merged while the merging distance
# keeps a steady slope; the number of clusters is where the slope changes (the package's change-point detection).
# The package's own defaults are used throughout (Mahalanobis distance, standardised values).
# args: values.csv (one event per row, header)  output.txt  n_clusters (0 = chosen by flowMeans)  seed
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages(library(flowMeans))
x <- as.matrix(read.csv(args[1], header = TRUE, check.names = FALSE))
k <- as.integer(args[3])
set.seed(as.integer(args[4]))
res <- flowMeans(x, varNames = colnames(x), NumC = if (k > 0) k else NA)
writeLines(c(paste0("version\t", as.character(packageVersion("flowMeans"))), as.character(res@Label)), args[2])
