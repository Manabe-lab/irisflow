# PeacoQC (Emmaneel et al. 2022, Cytometry A) on a prepared FCS: compensated, transformed values plus Time.
# args: input.fcs  output.txt  channel1,channel2,...   -> one line per event (1 = kept, 0 = removed), then a summary file
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages({ library(flowCore); library(PeacoQC) })
ff <- read.FCS(args[1], transformation = FALSE, truncate_max_range = FALSE)
channels <- strsplit(args[3], "\t", fixed = TRUE)[[1]]
res <- PeacoQC(ff, channels = channels, determine_good_cells = "all", plot = FALSE, save_fcs = FALSE,
               report = FALSE, output_directory = NULL)
writeLines(as.character(as.integer(res$GoodCells)), args[2])
num <- function(x) if (is.null(x)) NA else as.numeric(x)
writeLines(c(paste0("version\t", as.character(packageVersion("PeacoQC"))),
             paste0("removed_pct\t", num(res$PercentageRemoved)),
             paste0("it_pct\t", num(res$ITPercentage)),
             paste0("mad_pct\t", num(res$MADPercentage)),
             paste0("consecutive_pct\t", num(res$ConsecutiveCellsPercentage)),
             paste0("events_per_bin\t", num(res$EventsPerBin))), paste0(args[2], ".summary"))
