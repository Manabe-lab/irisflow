# AutoSpill (Roca et al. 2021, Nat Commun 12:2890): spillover from single-stain controls by robust linear regression
# and iterative refinement, with the package's own scatter gate.
#
# The steps are those of the package's "final step" example (batch/calculate_compensation_final_step.r), which is the
# procedure of the paper: first estimate on the linear scale, refinement on the linear scale and then on the
# bi-exponential scale. The numeric parameters are the package defaults, which are the values given in the paper's
# Methods (scatter trimmed at 1 % / 99 %, density threshold 33 %, switch to the bi-exponential scale below a
# compensation error of 1e-2, stop below 1e-4); the four parameter sets of the package ("minimal", "final.step",
# "website", "paper") differ only in the figures and tables they write.
#
# args: control.dir  control.csv (filename,dye,antigen,wavelength; dye = detector name)  output.csv
# The scatter parameters are read by the package from fcs_scatter_parameter.csv in the working directory, if present
# (written by the caller for instruments whose scatter is not named FSC-A / SSC-A).
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages(library(autospill))
asp <- get.autospill.param()
fc <- read.flow.control(args[1], args[2], asp)
fg <- gate.flow.data(fc, asp)
su <- get.marker.spillover(TRUE, fg, fc, asp)
st <- get.marker.spillover(FALSE, fg, fc, asp)
res <- refine.spillover(su, st, fg, fc, asp)
m <- res$spillover
dimnames(m) <- list(fc$marker.original, fc$marker.original)  # the package replaces spaces in names
write.csv(m, args[3])
# what the caller reports: events kept by the scatter gate in every control, and how the refinement ended
cv <- res$convergence
lines <- c(paste0("version\t", as.character(packageVersion("autospill"))),
           paste0("scatter\t", paste(fc$scatter.parameter, collapse = ",")),
           sprintf("gate\t%s\t%d\t%d", fc$marker.original, as.integer(table(fc$event.sample)[fc$sample]), sapply(fc$sample, function(s) length(fg[[s]]))),
           sprintf("iterations\t%d", nrow(cv)),
           sprintf("linear_iterations\t%d", sum(cv$scale == "linear")),
           sprintf("error_first\t%.6g", cv$delta.max[1]),
           sprintf("error_last\t%.6g", cv$delta.max[nrow(cv)]))
writeLines(lines, paste0(args[3], ".summary"))
