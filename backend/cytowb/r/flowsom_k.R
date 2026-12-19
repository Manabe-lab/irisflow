# Number of metaclusters chosen by FlowSOM itself (Van Gassen et al. 2015): what FlowSOM(nClus = NULL, maxMeta = max)
# does after building the SOM. MetaClustering() runs consensus clustering (ConsensusClusterPlus) of the SOM codes
# for 2..max clusters and takes the elbow of the within-cluster sum of squares.
# args: codes.csv (one SOM node per row, no header)  output.txt  max  seed
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages(library(FlowSOM))
codes <- as.matrix(read.csv(args[1], header = FALSE))
setwd(tempdir())
pdf(NULL)
mc <- MetaClustering(codes, "metaClustering_consensus", max = as.integer(args[3]), seed = as.integer(args[4]))
writeLines(c(paste0("k\t", length(unique(mc))), paste0("version\t", as.character(packageVersion("FlowSOM")))), args[2])
