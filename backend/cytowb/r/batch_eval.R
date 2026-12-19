# Evaluation of a batch correction with cyCombine's two measures (Pedersen et al. 2022, Nat Commun 13:1698):
#   evaluate_emd(): Earth Mover's Distance of every marker between every pair of batches within every cell
#     cluster, before and after; "reduction" = relative change of the total EMD (binSize 0.1, filter_limit 2).
#   evaluate_mad(): median absolute deviation of every marker per cluster and batch, before and after;
#     "score" = median of the absolute differences (loss of biological variation; smaller is better).
# The cell clusters are an 8 x 8 SOM of the corrected data (create_som defaults: kohonen, rlen 10, seed 473),
# used for both sets, as in the package's benchmarking vignette. All arguments are the package defaults.
# args: uncorrected.csv  corrected.csv (marker columns M1.., batch; same rows, arcsinh-transformed)  outdir
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages({ library(cyCombine); library(magrittr) })
read <- function(p) tibble::as_tibble(data.table::fread(p, data.table = FALSE, colClasses = list(character = "batch")))
unc <- read(args[1]); cor <- read(args[2])
stopifnot(nrow(unc) == nrow(cor), all(unc$batch == cor$batch))
markers <- grep("^M[0-9]+$", colnames(unc), value = TRUE)
unc$id <- cor$id <- seq_len(nrow(unc))
quiet <- function(expr) withCallingHandlers(expr, message = function(m) invokeRestart("muffleMessage"))
labels <- quiet(create_som(cor, markers = markers))
unc$label <- cor$label <- labels
emd <- quiet(evaluate_emd(unc, cor, markers = markers, plots = FALSE))
mad <- quiet(evaluate_mad(unc, cor, markers = markers))
dir.create(args[3], showWarnings = FALSE)
data.table::fwrite(as.data.frame(emd$emd), file.path(args[3], "emd.csv"))
data.table::fwrite(as.data.frame(mad$mad), file.path(args[3], "mad.csv"))
writeLines(c(paste0("version\t", as.character(packageVersion("cyCombine"))),
             paste0("emd_reduction\t", emd$reduction), paste0("mad_score\t", mad$score),
             paste0("clusters\t", length(unique(labels)))),
           file.path(args[3], "summary.txt"))
