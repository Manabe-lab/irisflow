# The scatter gate of AutoSpill (Roca et al. 2021, Nat Commun 12:2890), alone: for every single-stain control the
# events the package keeps before it estimates spillover. The gate is the package's own (autospill:::do.gate, which
# gate.flow.data() calls for every control):
#   1. bound:  the scatter range is trimmed (gate.data.trim.factor.*: 1 % / 99 % of the range); a 2-D kernel density
#              (MASS::kde2d, bandwidth = gate.bound.density.bw.factor (3) x bandwidth.nrd, grid gate.bound.density.grid.n
#              (100)) is searched for local maxima (neighbourhood gate.bound.density.neigh.size (3) grid cells); maxima in
#              the lower-left corner (gate.bound.density.max.exclusion.corner, 5 % of the range) are skipped; the
#              gate.bound.density.max.target-th (1 = the highest) of the rest is the target population, and the events
#              nearest to it (Voronoi tiles of the maxima) are its events.
#   2. region: median +- gate.bound.density.max.mad.factor (3) x MAD of those events on each axis (region.auto), a
#              second density there (bw factor 2), the events nearest to its highest maximum.
#   3. population: a third density of those events (bw factor 1); the events whose density is above
#              min + density.threshold (0.33) x (max - min) of the densities at the events; their convex hull is the
#              gate, and every event inside it is kept.
# Without settings the package defaults apply (the values of the paper's Methods). An unstained control is no
# "control" for the package (it has no dye); it is gated by the same function with the settings of the first control.
#
# args: control.dir  control.csv (filename,dye,antigen,wavelength)  out.dir  unstained.fcs or "-"  [settings.csv]
# settings.csv (name,value): "scale" = linear (default) or log (the gate is found on log10 of the scatter values;
#   not part of the package: its densities and MAD are then taken on the log scale); "density.threshold",
#   "region.auto", "region.factor.x.low" ... (the per-control gate settings); any other name is a field of the
#   package's parameter list (gate.bound.density.bw.factor, gate.bound.density.max.target, ...).
# out.dir gets gate_<k>.bin for the k-th control of the csv (int32, 1-based numbers of the events kept, in file
# order), gate_unstained.bin, hull_<k>.csv (the corners of the gate, on the scale it was found on) and summary.txt.
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages(library(autospill))
asp <- get.autospill.param()
scale <- "linear"
gate.override <- list()
if (length(args) >= 5) {
  st <- read.csv(args[5], stringsAsFactors = FALSE)
  for (i in seq_len(nrow(st))) {
    name <- st$name[i]; value <- st$value[i]
    if (name == "scale") { scale <- value; next }
    v <- if (name == "region.auto") as.logical(value) else as.numeric(value)
    if (name %in% names(asp$default.gate.param)) gate.override[[name]] <- v
    else if (name %in% names(asp)) asp[[name]] <- v
    else stop(paste0("unknown gate setting: ", name))
  }
}
fc <- read.flow.control(args[1], args[2], asp)
dyes <- read.csv(args[2], stringsAsFactors = FALSE)$dye
lines <- c(paste0("version\t", as.character(packageVersion("autospill"))), paste0("scatter\t", paste(fc$scatter.parameter, collapse = ",")),
           paste0("scale\t", scale))
gate <- function(x, param, name) {
  for (n in names(gate.override)) param[[n]] <- gate.override[[n]]
  keep <- seq_len(nrow(x))
  if (scale == "log") {  # events at or below zero have no place on a log scale: they are outside the gate
    keep <- which(x[, 1] > 0 & x[, 2] > 0)
    x <- log10(x[keep, , drop = FALSE])
  }
  idx <- autospill:::do.gate(x, param, name, fc, asp)
  list(idx = keep[idx], hull = x[idx, , drop = FALSE][chull(x[idx, , drop = FALSE]), , drop = FALSE])
}
for (k in seq_along(fc$sample)) {
  samp <- fc$sample[k]
  marker <- fc$marker.original[match(samp, fc$marker)]
  x <- fc$expr.data.untr[fc$event.sample == samp, fc$scatter.parameter]
  g <- gate(x, fc$gate.parameter[[marker]], samp)
  pos <- match(marker, dyes)
  writeBin(as.integer(g$idx), file.path(args[3], sprintf("gate_%d.bin", pos)), size = 4)
  write.csv(g$hull, file.path(args[3], sprintf("hull_%d.csv", pos)), row.names = FALSE)
  lines <- c(lines, sprintf("gate\t%d\t%d\t%d", pos, nrow(x), length(g$idx)))
}
if (length(args) >= 4 && args[4] != "-") {
  ff <- flowCore::read.FCS(args[4], transformation = NULL, truncate_max_range = FALSE)
  x <- flowCore::exprs(ff)[, fc$scatter.parameter, drop = FALSE]
  g <- gate(x, fc$gate.parameter[[fc$marker.original[1]]], "unstained")
  writeBin(as.integer(g$idx), file.path(args[3], "gate_unstained.bin"), size = 4)
  write.csv(g$hull, file.path(args[3], "hull_unstained.csv"), row.names = FALSE)
  lines <- c(lines, sprintf("gate\tunstained\t%d\t%d", nrow(x), length(g$idx)))
}
writeLines(lines, file.path(args[3], "summary.txt"))
