# Marker Enrichment Modeling (Diggins et al. 2017, Nat Methods) with the package defaults on an already
# transformed table. args: input.csv (markers ..., last column "cluster")  output prefix
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages(library(MEM))
x <- read.csv(args[1], check.names = FALSE)
r <- MEM(x, transform = FALSE, choose.markers = FALSE, markers = "all", choose.ref = FALSE, zero.ref = FALSE,
         rename.markers = FALSE, file.is.clust = FALSE, add.fileID = FALSE, IQR.thresh = NULL)
for (k in c("MEM_matrix", "MAGpop", "MAGref", "IQRpop", "IQRref")) write.csv(r[[k]][[1]], paste0(args[2], k, ".csv"))
writeLines(paste0("version\t", as.character(packageVersion("MEM"))), paste0(args[2], "summary"))
