# gaussNorm (Hahne et al. 2010, Cytometry A 77:121; flowStats) with the package defaults: per-channel landmark
# registration, at most 2 landmarks per channel (max.lms = 2), base landmarks = medians over the samples.
# args: dir  files.txt (one FCS per line)  channels (tab-separated)  outdir  [max.lms, default 2]
# The files hold the values the normalisation works on (already arcsinh-transformed). Each channel is run on
# its own, so that a channel the method cannot handle (no sample shows max.lms peaks) is left as it is and
# reported instead of stopping the others.
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages({ library(flowCore); library(flowStats) })
setwd(args[1])
files <- readLines(args[2])
channels <- strsplit(args[3], "\t", fixed = TRUE)[[1]]
max.lms <- if (length(args) >= 5) as.integer(args[5]) else 2L
fs <- read.flowSet(files, transformation = FALSE, truncate_max_range = FALSE)
conf <- matrix(NA_real_, nrow = length(files), ncol = length(channels), dimnames = list(files, channels))
failed <- character(0)
for (ch in channels) {
  res <- tryCatch(gaussNorm(fs, ch, max.lms = max.lms), error = function(e) conditionMessage(e))
  if (is.character(res)) { failed <- c(failed, paste0(ch, "\t", gsub("[\t\n]", " ", res))); next }
  fs <- res$flowset
  conf[, ch] <- res$confidence
}
dir.create(args[4], showWarnings = FALSE)
for (i in seq_along(files)) write.FCS(fs[[i]], file.path(args[4], files[i]))
write.csv(conf, file.path(args[4], "confidence.csv"))
writeLines(failed, file.path(args[4], "failed.txt"))
writeLines(paste0("version\t", as.character(packageVersion("flowStats"))), file.path(args[4], "summary.txt"))
