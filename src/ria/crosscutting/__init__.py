"""Costs that cut across provisions. Order matters: equipment (low method)
reads the food and labor lines already in the ledger. Admin and software both
add administrative-cost lines (ICR burden; one-time software update).
Participation runs last: it scales the food and labor lines already in the
ledger (and adds nothing at the default of no participation change)."""

from . import admin, equipment, labor, participation, software

COMPONENTS = [("labor", labor), ("equipment", equipment), ("admin", admin), ("software", software),
              ("participation", participation)]
