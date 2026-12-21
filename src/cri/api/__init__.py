"""HTTP API over the Credit Risk Intelligence engine, used by the React interface.

The API adds no calculations of its own beyond simple arithmetic on saved results
(counts, sums, a risk-limit simulation on saved scores). Every model, analysis and
check still runs in the existing pipeline modules.
"""
