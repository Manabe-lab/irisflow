# flowAI (Monaco et al. 2016, Bioinformatics) with its defaults on a prepared FCS: uncompensated values plus Time in seconds.
# args: input.fcs  output.txt   -> one line per event (1 = kept, 0 = removed), then a summary file
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages({ library(flowCore); library(flowAI) })
ff <- read.FCS(args[1], transformation = FALSE, truncate_max_range = FALSE)
res <- flow_auto_qc(ff, output = 3, html_report = FALSE, mini_report = FALSE, fcs_QC = FALSE, folder_results = FALSE)
bad <- unlist(res)
good <- rep(1L, nrow(ff))
if (length(bad)) good[bad] <- 0L
writeLines(as.character(good), args[2])
writeLines(paste0("version\t", as.character(packageVersion("flowAI"))), paste0(args[2], ".summary"))
