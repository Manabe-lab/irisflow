# CompensAID (Olsman et al. 2026, Cytometry A 109:124, doi:10.1002/cyto.a.70016): looks for compensation / unmixing
# errors in a compensated (or unmixed) sample. For every ordered pair of markers the events negative for the
# secondary marker are split into primary-negative and primary-positive by a density-based cut-off, the positive
# ones are cut into equal segments along the primary marker, and for each segment the Secondary Stain Index
#   SSI = (median of the secondary marker in the segment - median in the primary-negative) / (2 x SD of the primary-negative)
# is computed. A pair is flagged when the SSI of its last segment is below -1 (the package vignette).
#
# The steps are those of the package vignette: margin events removed (conventional instruments only, on the
# values before compensation; here on the fluorescence detectors that are checked, not on scatter and time), logicle transformation with flowCore::estimateLogicle, then CompensAID() with the
# settings given by the caller (package defaults: 4 segments, at least 50 events per segment). Compensation or
# unmixing is done by the app before the values arrive; PeacoQC, the last step of the vignette, is not run here.
#
# args: values.bin (float32, one event per row)  meta.csv (name, range)  out.dir  segments  min.events
#       [raw.bin: the same events before compensation, for the margins]
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages({library(flowCore); library(CompensAID)})
meta <- read.csv(args[2], header = TRUE, stringsAsFactors = FALSE)
d <- nrow(meta)
read_matrix <- function(path) {
  x <- matrix(readBin(path, "numeric", n = file.size(path) / 4, size = 4), ncol = d, byrow = TRUE)
  colnames(x) <- meta$name
  x
}
# a flowFrame as read.FCS() builds it: range and maxRange = $PnR, minRange = min(0, lowest value)
frame <- function(x) {
  par <- data.frame(name = meta$name, desc = meta$name, range = meta$range, minRange = pmin(0, apply(x, 2, min)),
                    maxRange = meta$range, row.names = paste0("$P", seq_len(d)), stringsAsFactors = FALSE)
  flowFrame(x, parameters = Biobase::AnnotatedDataFrame(par))
}
x <- read_matrix(args[1])
n_in <- nrow(x)
if (length(args) >= 6) {
  sel <- PeacoQC::RemoveMargins(ff = frame(read_matrix(args[6])), channels = meta$name, output = "full")$indices_margins
  if (length(sel)) x <- x[-sel, , drop = FALSE]
}
ff <- frame(x)
tl <- estimateLogicle(ff, meta$name)
ff <- transform(ff, tl)
res <- CompensAID(ff = ff, segment.value = as.numeric(args[4]), events.value = as.numeric(args[5]))
# cut-offs and segment limits back on the linear scale, for display next to the app's own plots
inv <- inverseLogicleTransform(tl)
back <- function(channel, v) {
  out <- rep(NA_real_, length(v)); ok <- !is.na(v)
  for (ch in unique(channel[ok])) { i <- ok & channel == ch; out[i] <- inv@transforms[[ch]]@f(as.numeric(v[i])) }
  out
}
info <- as.data.frame(res$matrixInfo)
out <- data.frame(primary = info$primary.channel, secondary = info$secondary.channel, segment = info$segment,
                  events = info$event.count, ssi = info$ssi, message = info$message,
                  primary_neg = back(info$primary.channel, info$primary.cutoff.neg),
                  primary_pos = back(info$primary.channel, info$primary.cutoff.pos),
                  secondary_cut = back(info$secondary.channel, info$secondary.cutoff),
                  segment_min = back(info$primary.channel, info$segment.min),
                  segment_max = back(info$primary.channel, info$segment.max), stringsAsFactors = FALSE)
write.csv(out, file.path(args[3], "info.csv"), row.names = FALSE, na = "")
write.csv(res$matrix, file.path(args[3], "matrix.csv"), na = "")
writeLines(c(paste0("version\t", as.character(packageVersion("CompensAID"))), paste0("events_in\t", n_in),
             paste0("events_used\t", nrow(x))), file.path(args[3], "summary.txt"))
