# CytoNorm (Van Gassen et al. 2020, Cytometry A; package 2.x, Quintelier et al. 2025) with the package defaults.
# args: dir  train.csv (file,batch)  norm.csv (file,batch)  channels.csv (channel,cofactor)  outdir  [mode]  [nClus]  [cv]
# mode "reference" (default): the model is trained on the control samples in train.csv.
# mode "aggregate": no controls. train.csv lists the study samples; one aggregate per batch stands in for the
#   control of that batch, built as in the package vignette "CytoNorm without controls":
#   set.seed(1); AggregateFlowFrames(files, cTotal = length(files) * 10000).
# Files hold compensated linear values; each channel is transformed with arcsinh(x / cofactor) for the model
# and transformed back afterwards (flowCore::arcsinhTransform and its inverse).
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages({ library(flowCore); library(CytoNorm) })
setwd(args[1])
train <- read.csv(args[2], stringsAsFactors = FALSE, colClasses = "character")
norm <- read.csv(args[3], stringsAsFactors = FALSE, colClasses = "character")
ch <- read.csv(args[4], stringsAsFactors = FALSE)
mode <- if (length(args) >= 6) args[6] else "reference"
fwd <- lapply(ch$cofactor, function(k) arcsinhTransform(a = 0, b = 1 / k, c = 0))
rev <- lapply(ch$cofactor, function(k) { force(k); function(x) sinh(x) * k })
tl <- transformList(ch$channel, fwd)
tl.rev <- transformList(ch$channel, rev)
files <- train$file
labels <- train$batch
if (mode == "aggregate") {
  labels <- unique(train$batch)
  set.seed(1)
  files <- character(0)
  for (i in seq_along(labels)) {
    f <- train$file[train$batch == labels[i]]
    agg <- FlowSOM::AggregateFlowFrames(fileNames = f, cTotal = length(f) * 10000, silent = TRUE)
    files[i] <- sprintf("agg_%04d.fcs", i)
    write.FCS(agg, files[i])
  }
}
# nClus (args[7], default 10 = the package default): the number of FlowSOM metaclusters the model is trained in.
#   0 = no clustering: the package's quantile normalisation on all cells (QuantileNorm.train / QuantileNorm.normalize,
#   nQ = 99 as in CytoNorm.train), the README's alternative for when the clusters are affected by the batch
#   ("you can use the quantile normalization without clustering instead. In this case, cell type specific
#   artefacts might be missed").
# args[8] "cv": only the test of the clustering below; nothing is normalised.
nclus <- if (length(args) >= 7) as.integer(args[7]) else 10L
cv.only <- length(args) >= 8 && args[8] == "cv"
# Is the clustering itself free of batch effects? (package README, "Testing whether clustering is appropriate":
# prepareFlowSOM + testCV(cluster_values = c(5, 10, 15)); CV values above 1.5 or 2 mean the clusters are affected.)
# The FlowSOM settings are those CytoNorm.train uses below (its defaults: nCells 1e6, 15 x 15, seed 1); the chosen
# nClus is tested as well. The CV is sd / mean of a cluster's percentage over the training files (needs >= 2).
tested <- sort(unique(c(5L, 10L, 15L, if (nclus > 0) nclus)))
cv <- if (nclus == 0 && !cv.only) NULL else tryCatch({
  fsom <- prepareFlowSOM(files, ch$channel, nCells = 1e6,
                         FlowSOM.params = list(xdim = 15, ydim = 15, nClus = max(nclus, 3L), scale = FALSE),
                         transformList = tl, seed = 1)
  cvs <- testCV(fsom, cluster_values = tested, plot = FALSE)
  do.call(rbind, lapply(as.character(tested), function(k)
    data.frame(nClus = as.integer(k), cluster = seq_along(cvs$cvs[[k]]), cv = as.numeric(cvs$cvs[[k]]))))
}, error = function(e) { message("testCV: ", conditionMessage(e)); NULL })
dir.create(args[5], showWarnings = FALSE)
if (cv.only) {
  if (is.null(cv)) stop("testCV failed")
} else if (nclus == 0) {
  model <- QuantileNorm.train(files = files, labels = labels, channels = ch$channel, transformList = tl, nQ = 99)
  QuantileNorm.normalize(model = model, files = norm$file, labels = norm$batch, transformList = tl,
                         transformList.reverse = tl.rev, outputDir = args[5], prefix = "Norm_")
} else {
  model <- CytoNorm.train(files = files, labels = labels, channels = ch$channel, transformList = tl,
                          FlowSOM.params = list(nCells = 1e6, xdim = 15, ydim = 15, nClus = nclus, scale = FALSE),
                          outputDir = file.path(args[1], "tmp_train"), seed = 1, clean = TRUE, plot = FALSE, verbose = FALSE)
  CytoNorm.normalize(model = model, files = norm$file, labels = norm$batch, transformList = tl,
                     transformList.reverse = tl.rev, outputDir = args[5], prefix = "Norm_", clean = TRUE, verbose = FALSE)
}
if (!is.null(cv)) write.csv(cv, file.path(args[5], "cv.csv"), row.names = FALSE)
writeLines(paste0("version\t", as.character(packageVersion("CytoNorm"))), file.path(args[5], "summary.txt"))
