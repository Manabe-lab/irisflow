# flowVS (Azad et al. 2016, BMC Bioinformatics): per-channel arcsinh cofactors by variance stabilisation.
# args: dir with FCS files of compensated linear values (one per source sample)  output.txt  ch1<TAB>ch2...
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages({ library(flowCore); library(flowVS) })
files <- sort(list.files(args[1], pattern = "fcs$", full.names = TRUE))
fs <- as(lapply(files, read.FCS, transformation = FALSE, truncate_max_range = FALSE), "flowSet")
channels <- strsplit(args[3], "\t", fixed = TRUE)[[1]]
pdf(NULL)  # the estimator draws its search curve
out <- character(0)
for (ch in channels) {
  cf <- tryCatch(estParamFlowVS(fs, ch), error = function(e) NA)
  out <- c(out, paste0(ch, "\t", as.numeric(cf)[1]))
}
writeLines(out, args[2])
writeLines(paste0("version\t", as.character(packageVersion("flowVS"))), paste0(args[2], ".summary"))
