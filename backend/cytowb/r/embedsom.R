# EmbedSOM (Kratochvil, Koladiya, Vondrasek 2019, F1000Research 8:2120): every cell is placed on a 2-D map from
# its nearest nodes of a trained self-organising map. The SOM is the one FlowSOM trained (its codes are passed in);
# the embedding uses the package's defaults (smooth 0, k = 1 + sqrt(number of nodes), adjust 1) on the SOM's grid.
# args: values.csv (one cell per row, header)  codes.csv (one node per row, no header)  xdim  ydim  output.csv
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages(library(EmbedSOM))
x <- as.matrix(read.csv(args[1], header = TRUE, check.names = FALSE))
codes <- as.matrix(read.csv(args[2], header = FALSE))
xdim <- as.integer(args[3]); ydim <- as.integer(args[4])
stopifnot(nrow(codes) == xdim * ydim, ncol(codes) == ncol(x))
# node k (0-based) sits at (k %/% ydim, k %% ydim): the grid of the Python flowsom package that trained the map
k <- seq_len(nrow(codes)) - 1
grid <- cbind((k %/% ydim) + 1, (k %% ydim) + 1)
colnames(codes) <- colnames(x)
emb <- EmbedSOM(data = x, map = list(codes = codes, grid = grid, xdim = xdim, ydim = ydim))
con <- file(args[5], "w")
writeLines(paste0("# version\t", as.character(packageVersion("EmbedSOM"))), con)
write.table(emb, con, sep = ",", row.names = FALSE, col.names = FALSE)
close(con)
