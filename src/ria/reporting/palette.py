"""Figure colors: the USDA palette, shared by the RIA and cost-benefit figures.

Sources:

* USDA logo colors, from USDA Digital Strategy, "Design and Brand Plays" (usda.gov):
  Dark Green PMS 343, #005440; Dark Blue PMS 288, #002D72.
* Beyond those, USDA directs sites to "use USWDS color tokens and avoid custom
  colors whenever possible" and not to use color alone to convey meaning. The
  other colors are U.S. Web Design System system tokens
  (designsystem.digital.gov/design-tokens/color/system-tokens).

Checks (OKLab distance x 100, normal vision and simulated protan/deutan/tritan
vision, Machado et al. 2009): the five categorical colors are at least 15.6
apart for normal, protan and deutan vision; USDA Dark Blue vs Dark Green is 7.4
for tritan vision (the rarest type), so every chart that uses both also carries
a legend or labels and a table. All categorical colors have at least 3:1
contrast on white (WCAG 1.4.11).
"""

from __future__ import annotations

USDA_DARK_BLUE = "#002D72"    # PMS 288 (USDA logo)
USDA_DARK_GREEN = "#005440"   # PMS 343 (USDA logo)

# USWDS system tokens
ORANGE_40V = "#e66f0e"
ORANGE_50V = "#c05600"
CYAN_40V = "#009ec1"
INDIGO_COOL_60V = "#3e4ded"
BLUE_40V = "#2491ff"
BLUE_50V = "#0076d6"
GRAY_COOL_10 = "#dfe1e2"
GRAY_COOL_30 = "#a9aeb1"
GRAY_50 = "#757575"

# Categorical series, in fixed order (never cycled)
CATEGORICAL = [USDA_DARK_BLUE, ORANGE_40V, CYAN_40V, USDA_DARK_GREEN, INDIGO_COOL_60V]

# Semantic pairs
BENEFIT = USDA_DARK_GREEN      # health benefit, favorable change
HARM = ORANGE_50V              # unfavorable diet change
COST = GRAY_50                 # costs, kept neutral so they never match the morbidity orange
MORTALITY = USDA_DARK_BLUE
MORBIDITY = ORANGE_40V
RATE = {0.0: BLUE_40V, 0.03: BLUE_50V, 0.07: USDA_DARK_BLUE}   # ordered: lighter = lower rate

# Diverging (negative -> neutral -> positive)
DIVERGING = [ORANGE_50V, GRAY_COOL_10, USDA_DARK_BLUE]

GRID = GRAY_COOL_10
