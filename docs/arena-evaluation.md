# Supplied Arena and IE evaluation

Open **Admin → Model → Arena and scenario comparison**. The charts and data table cover S0 through S5. Choose a baseline and comparison and inspect the documented Arena and Python DES comparisons. S0 uses the Python completed-customer tally because the licensed Arena runs used a different window. Compatible Arena S1–S5 results include sample size and uncertainty. S4 is the supplied average-day recommendation at 470 expected entrants. The original study starts the main-dish helper earlier for 500-entrant days.

The bundled artifact is the normalized Report 4 evaluation assembled from the IE team's supplied simulation outputs. It includes the independent Arena versus learned IE v2b comparison and the paired Python example. The application does not train the model, execute Arena, or use these values as measured cafeteria outcomes.

Verify an input with `python scripts/import_ie_evaluation.py path/to/arena_summary.json --check`. To write a validated canonical artifact to a new location, use `--output path/to/new.json`. The importer validates the complete schema, scenario order, physical ranges, confidence intervals and source constraints. It consumes the normalized evaluation artifact. The archived Report 4 importer remains the provenance for raw Arena/Python source processing.
