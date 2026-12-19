# T-REX (Barone et al. 2021, eLife): per cell, the share of its k nearest neighbours on the embedding that
# come from the second condition. Uses the authors' own functions (trex/R, MIT), unmodified.
# args: vendor dir  input.csv (x, y, file_ID; first half = condition 1, second half = condition 2)  output.txt  k
args <- commandArgs(trailingOnly = TRUE)
setwd(args[1])
suppressPackageStartupMessages(suppressWarnings(source("R/TREX.R")))
emb <- read.csv(args[2], check.names = FALSE)
res <- TREX(emb, kvalue = as.integer(args[4]))
writeLines(as.character(res$percent.change), args[3])
tab <- TREX_results(res)
writeLines(c(paste0("degree_of_change\t", tab$degree_of_change), paste0("direction_of_change\t", tab$direction_of_change)), paste0(args[3], ".summary"))
