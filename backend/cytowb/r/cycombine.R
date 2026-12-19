# cyCombine (Pedersen et al. 2022, Nat Commun 13:1698) with the package defaults:
# batch_correct(): per-batch normalisation (norm_method "scale"; "rank" for heavy batch effects) -> 8 x 8 SOM
# (kohonen, rlen 10, seed 473) -> ComBat (sva, parametric) within every SOM node, optional covariate.
# args: in.csv (marker columns M1.., batch, sample, optional condition; values already arcsinh-transformed)
#       out.csv  norm_method  xdim  ydim  seed  use_covar(0/1)
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages({ library(cyCombine); library(magrittr) })
df <- tibble::as_tibble(data.table::fread(args[1], data.table = FALSE, colClasses = list(character = c("batch", "sample"))))
markers <- grep("^M[0-9]+$", colnames(df), value = TRUE)
df$id <- seq_len(nrow(df))
covar <- NULL
if (args[7] == "1") { df$condition <- as.character(df$condition); covar <- "condition" }
log <- character(0)
out <- withCallingHandlers(
  batch_correct(df, markers = markers, norm_method = args[3], xdim = as.integer(args[4]), ydim = as.integer(args[5]),
                seed = as.integer(args[6]), covar = covar),
  message = function(m) { log <<- c(log, conditionMessage(m)); invokeRestart("muffleMessage") })
out <- out[order(out$id), ]
stopifnot(nrow(out) == nrow(df), all(out$id == df$id))
data.table::fwrite(as.data.frame(out[, markers]), args[2])
writeLines(c(paste0("version\t", as.character(packageVersion("cyCombine"))),
             paste0("covar_ignored\t", sum(grepl("gnoring covar|covar is ignored", log))),
             paste0("single_batch_nodes\t", sum(grepl("only contains cells from batch", log))),
             paste0("nodes\t", sum(grepl("Correcting Label group|only contains cells from batch", log)))),
           paste0(args[2], ".summary"))
