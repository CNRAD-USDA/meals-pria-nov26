#!/usr/bin/env Rscript
# R/usual_intake.R
#
# The one step of the pipeline that still runs in R: NCI-method usual-intake
# distributions (MIXTRAN + DISTRIB) for the descriptive Table 1, via the
# nciusual package (v0.5.0 or later). Python has no
# equivalent implementation. Nothing else in the model depends on this output:
# the risk assessment uses survey-weighted MEAN dietary changes.
#
# Called by smcra/steps/step02_usual_intake.py as
#   Rscript R/usual_intake.R <processed_dir>
# Reads   <processed_dir>/children_person_day.csv
# Writes  <processed_dir>/usual_intake_summary.csv
#
# Requires: R >= 4.4, nciusual >= 0.5.0, dplyr, purrr, readr
#   install.packages(c("dplyr", "purrr", "readr"))
# Install nciusual separately from its approved distribution source.

suppressPackageStartupMessages({
  library(nciusual)
  library(dplyr)
  library(purrr)
  library(readr)
})

if (utils::packageVersion("nciusual") < "0.5.0") {
  stop("nciusual >= 0.5.0 is required.")
}

args <- commandArgs(trailingOnly = TRUE)
processed_dir <- if (length(args)) args[1] else "data/processed"

# Day-1 dietary weight; weekend = Saturday/Sunday, so 2/7 of days.
NCI_WEIGHT_VAR <- "WTDRD1"
WKEND_PROP     <- 2 / 7

pd <- read_csv(file.path(processed_dir, "children_person_day.csv"),
               show_col_types = FALSE) |>
  mutate(
    day_num       = day,
    weekend       = as.integer(as.logical(weekend)),
    race_NHB      = as.integer(race_eth == "NHB"),
    race_Hispanic = as.integer(race_eth == "Hispanic"),
    race_NHAsian  = as.integer(race_eth == "NHAsian"),
    race_Other    = as.integer(race_eth == "Other")
  )

covariates <- c("RIDAGEYR", "RIAGENDR", "race_NHB", "race_Hispanic",
                "race_NHAsian", "race_Other")

components <- list(
  list(var = "total_added_sugars_g", model = "amount"),
  list(var = "total_sodium_mg",      model = "amount"),
  list(var = "total_wholegrain_g",   model = "corr"),
  list(var = "total_fruit_cupeq",    model = "corr"),
  list(var = "total_juice_cupeq",    model = "corr")
)

# Starting value for the correlation between the probability and amount random
# effects in correlated two-part models.
CORR_RHO_START <- 0.5
corr_start <- structure(list(theta = c(Z_U = atanh(CORR_RHO_START))),
                        class = "mixtran_fit")

run_one <- function(comp) {
  message("MIXTRAN: ", comp$var, " (", comp$model, ")")
  t0 <- Sys.time()
  fit <- mixtran(
    data = pd, intake_var = comp$var, subject_var = "SEQN",
    repeat_var = "day_num", model_type = comp$model, covariates = covariates,
    weekend_var = "weekend", weight_var = NCI_WEIGHT_VAR,
    subgroup_var = "grade_group", skip_if_empty = TRUE,
    start = if (comp$model == "corr") corr_start else NULL
  )
  message(sprintf("  fitted in %.1f min", as.numeric(difftime(Sys.time(), t0, units = "mins"))))
  if (is.null(fit)) return(NULL)
  if (!isTRUE(fit$converged)) warning(comp$var, ": MIXTRAN did not fully converge")
  dist <- distrib(fit, subgroup_var = "grade_group",
                  percentiles = c(5, 10, 25, 50, 75, 90, 95),
                  n_sims = 200, seed = 12345, wkend_prop = WKEND_PROP)
  distrib_to_df(dist) |>
    as_tibble() |>
    mutate(population = "children", component = comp$var,
           model_type = fit$model_type, converged = fit$converged,
           n_subjects = fit$n_subjects, .before = 1)
}

summary <- map(components, run_one) |> compact() |> bind_rows()
write_csv(summary, file.path(processed_dir, "usual_intake_summary.csv"))
message("Wrote usual_intake_summary.csv (", nrow(summary), " rows)")
