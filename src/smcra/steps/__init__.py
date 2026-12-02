"""Pipeline steps. Each module has a ``main()`` and can be run on its own:
``python -m smcra.steps.step03_counterfactual``."""

STEPS = [
    "step01_extract",
    "step02_usual_intake",
    "step03_counterfactual",
    "step04_childhood",
    "step05_adult_cra",
    "step06_valuation",
    "step07_uncertainty",
    "step08_cost_benefit",
    "step09_persistence_sweep",
    "step10_report",
]
