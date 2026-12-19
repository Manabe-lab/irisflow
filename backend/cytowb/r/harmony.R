# Harmony (Korsunsky et al. 2019, Nat Methods; package harmony 2.x) on a PCA embedding, package defaults.
# args: pcs.csv (cells x PCs, no header)  batch.txt (one label per cell)  out.csv  seed
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages(library(harmony))
pcs <- as.matrix(data.table::fread(args[1], header = FALSE))
colnames(pcs) <- paste0("PC_", seq_len(ncol(pcs)))
meta <- data.frame(batch = readLines(args[2]), stringsAsFactors = FALSE)
stopifnot(nrow(meta) == nrow(pcs))
set.seed(as.integer(args[4]))
out <- RunHarmony(data_mat = pcs, meta_data = meta, vars_use = "batch", verbose = FALSE)
stopifnot(all(dim(out) == dim(pcs)))
data.table::fwrite(as.data.frame(out), args[3], col.names = FALSE)
writeLines(paste0("version\t", as.character(packageVersion("harmony"))), paste0(args[3], ".summary"))
