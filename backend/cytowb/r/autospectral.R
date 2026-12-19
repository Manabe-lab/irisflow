# AutoSpectral (Burton et al. 2025, bioRxiv, doi:10.1101/2025.10.27.684855 -- a preprint, not peer reviewed):
# unmixing with the functions of the R package, on the reference spectra the app already holds.
#
# mode "af":     autofluorescence spectra of an unstained population, AutoSpectral::get.af.spectra() with its
#                defaults (10 x 10 self-organizing map of the raw and the unmixed values, spectra that resemble a
#                fluorochrome removed, near-identical spectra merged, second round on the worst-fitting cells).
# mode "wls":    weighted least squares, AutoSpectral::unmix.wls(). The weights are those unmix.fcs() uses:
#                1 / max(|mean of the detector|, 125), the mean taken over the first 100,000 events of the sample.
# mode "percell": per-cell autofluorescence. Every event gets the autofluorescence spectrum that fits it best and
#                is unmixed with it: AutoSpectralRcpp::unmix.autospectral.rcpp() called the way unmix.fcs() calls it
#                with its default settings (pipeline "joint", one pass, no detector weighting). The reference
#                spectra of the fluorochromes are the same for every event (no spectral variants are given).
#
# mode "poisson": Poisson regression with identity link per event (iteratively reweighted least squares), started
#                from the WLS solution with the same weights: AutoSpectralRcpp::unmix.poisson.fast() called the way
#                unmix.fcs(method = "FastPoisson") calls it with its default settings; without AutoSpectralRcpp,
#                AutoSpectral::unmix.poisson() (unmix.fcs(method = "Poisson"); much slower).
#
# args: mode  spectra.csv (header = detectors, one row per fluorochrome)  raw.bin (float32, one event per row)
#       out (af: csv of spectra; wls / percell: float32, one event per row)  [af.csv for percell]
args <- commandArgs(trailingOnly = TRUE)
suppressPackageStartupMessages(library(AutoSpectral))
mode <- args[1]
spectra <- as.matrix(read.csv(args[2], header = TRUE, check.names = FALSE))
rownames(spectra) <- paste0("F", seq_len(nrow(spectra)))  # plain names; the app keeps the real ones
d <- ncol(spectra)
n <- file.size(args[3]) / (4 * d)
con <- file(args[3], "rb")
read_rows <- function(k) {
  m <- matrix(readBin(con, "numeric", n = k * d, size = 4), ncol = d, byrow = TRUE)
  colnames(m) <- colnames(spectra)
  m
}
asp <- get.autospectral.param.minimal()  # only the seed, the number of threads and folder names are read from it here
version <- paste0("version\t", as.character(packageVersion("AutoSpectral")))

if (mode == "af") {
  af <- get.af.spectra("unstained", asp, spectra, unstained.exprs = read_rows(n), figures = FALSE, save = FALSE)
  write.csv(af, args[4], row.names = FALSE)
  writeLines(c(version, paste0("events\t", n)), paste0(args[4], ".summary"))
} else {
  CHUNK <- 200000
  out <- file(args[4], "wb")
  af <- if (mode == "percell") as.matrix(read.csv(args[5], header = TRUE, check.names = FALSE)) else NULL
  if (!is.null(af)) rownames(af) <- paste0("AF", seq_len(nrow(af)))
  weights <- NULL
  done <- 0
  while (done < n) {
    x <- read_rows(min(CHUNK, n - done))
    if (mode %in% c("wls", "poisson") && is.null(weights)) {  # unmix.fcs(): the first 100,000 events (the first chunk holds them)
      weights <- 1 / pmax(abs(colMeans(x[seq_len(min(1e5, nrow(x))), , drop = FALSE])), 125)
    }
    if (mode == "wls") {
      u <- unmix.wls(x, spectra, weights)
    } else if (mode == "poisson") {
      fast <- requireNamespace("AutoSpectralRcpp", quietly = TRUE) && "unmix.poisson.fast" %in% ls(getNamespace("AutoSpectralRcpp"))
      u <- if (fast) {
        AutoSpectralRcpp::unmix.poisson.fast(raw.data = x, spectra = spectra, weights = weights, maxit = asp$rlm.iter.max, tol = 1e-06,
                                             n_threads = 0, divergence.threshold = 10000, divergence.handling = "Balance",
                                             balance.weight = 0.5, noise.floor = 125)
      } else {
        unmix.poisson(raw.data = x, spectra = spectra, asp = asp, initial.weights = weights, parallel = TRUE, threads = 0)
      }
      u <- u[, rownames(spectra), drop = FALSE]
    } else {
      u <- AutoSpectralRcpp::unmix.autospectral.rcpp(
        raw.data = x, spectra = spectra, af.spectra = af, spectra.variants = NULL, use.dist0 = TRUE, verbose = FALSE,
        speed = "fast", parallel = TRUE, threads = 0, n.variants = 1L, pipeline = "joint", n.af.passes = 1L,
        n.passes = 1L, cell.weight = FALSE, noise.floor = 125, alpha = 0.5, collinear.threshold = 0.5,
        joint.pair.resolution = TRUE, refine.af.quantile = 0.5)
      u <- u[, c(rownames(spectra), "AF", "AF Index"), drop = FALSE]
    }
    writeBin(as.vector(t(u)), out, size = 4)
    done <- done + nrow(x)
  }
  close(out)
  writeLines(c(version, paste0("columns\t", ncol(u)),
               if (mode == "percell" || (mode == "poisson" && requireNamespace("AutoSpectralRcpp", quietly = TRUE)))
                 paste0("rcpp\t", as.character(packageVersion("AutoSpectralRcpp")))),
             paste0(args[4], ".summary"))
}
close(con)
