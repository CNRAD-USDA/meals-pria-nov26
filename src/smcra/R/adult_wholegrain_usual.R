#!/usr/bin/env Rscript
# R/adult_wholegrain_usual.R
#
# NCI-method usual-intake distribution of whole grains for ADULTS, by sex x
# race/ethnicity (the adult burden strata), via nciusual. Used only by the
# nonlinear whole-grain dose-response sensitivity (steps 07 and 09): its
# potential impact fraction averages the relative risk over each stratum's
# usual-intake distribution. The base case does not use it.
#
# Called by smcra/steps/step02_usual_intake.py as
#   Rscript R/adult_wholegrain_usual.R <processed_dir>
# Reads   <processed_dir>/adults_person_day.csv
# Writes  <processed_dir>/adult_wholegrain_usual.csv
#         (one row per stratum: mean, sd and percentiles 1-99, g/day)
#
# Requires: R >= 4.4, nciusual >= 0.5.0, dplyr, readr

suppressPackageStartupMessages({
  library(nciusual)
  library(dplyr)
  library(readr)
})

if (utils::packageVersion("nciusual") < "0.5.0") {
  stop("nciusual >= 0.5.0 is required (older versions give different results).")
}

args <- commandArgs(trailingOnly = TRUE)
processed_dir <- if (length(args)) args[1] else "data/processed"

# Same conventions as R/usual_intake.R: day-1 weight, weekend = 2/7 of days.
NCI_WEIGHT_VAR <- "WTDRD1"
WKEND_PROP     <- 2 / 7

pd <- read_csv(file.path(processed_dir, "adults_person_day.csv"),
               show_col_types = FALSE) |>
  mutate(
    day_num       = day,
    weekend       = as.integer(as.logical(weekend)),
    race_NHB      = as.integer(race_eth == "NHB"),
    race_Hispanic = as.integer(race_eth == "Hispanic"),
    race_NHAsian  = as.integer(race_eth == "NHAsian"),
    race_Other    = as.integer(race_eth == "Other"),
    stratum       = paste(as.integer(RIAGENDR), race_eth, sep = "|")
  ) |>
  filter(!is.na(.data[[NCI_WEIGHT_VAR]]), .data[[NCI_WEIGHT_VAR]] > 0)

covariates <- c("RIDAGEYR", "RIAGENDR", "race_NHB", "race_Hispanic",
                "race_NHAsian", "race_Other")

message("MIXTRAN: adult total_wholegrain_g (corr)")
t0 <- Sys.time()
# Correlated two-part model (whole grains are episodic: about half of adult
# recall days have none). rho starts at 0.5, as in R/usual_intake.R.
corr_start <- structure(list(theta = c(Z_U = atanh(0.5))), class = "mixtran_fit")
fit <- mixtran(
  data = pd, intake_var = "total_wholegrain_g", subject_var = "SEQN",
  repeat_var = "day_num", model_type = "corr", covariates = covariates,
  weekend_var = "weekend", weight_var = NCI_WEIGHT_VAR,
  subgroup_var = "stratum", start = corr_start
)
message(sprintf("  fitted in %.1f min", as.numeric(difftime(Sys.time(), t0, units = "mins"))))
if (!isTRUE(fit$converged)) stop("adult whole-grain MIXTRAN did not converge")

dist <- distrib(fit, subgroup_var = "stratum", percentiles = 1:99,
                n_sims = 200, seed = 12345, wkend_prop = WKEND_PROP)
out <- distrib_to_df(dist) |>
  as_tibble() |>
  mutate(component = "total_wholegrain_g", converged = fit$converged,
         n_subjects = fit$n_subjects, .before = 1)
write_csv(out, file.path(processed_dir, "adult_wholegrain_usual.csv"))
message("Wrote adult_wholegrain_usual.csv (", nrow(out), " rows)")
