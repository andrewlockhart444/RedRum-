# RED RUM Ω
Research-only bearish market surveillance prototype. No orders, no live alerts by default.
Python 3.11+. Run `python -m unittest discover -s tests`.
The decision engine consumes normalized, independently verified snapshots; it is not a market data connector. Scores are heuristic, not probabilities. Paper validate before enabling notifications. SPX is an index; use traded SPY/ES volume. Never commit credentials.
Next: licensed streaming adapter, exchange calendar, persistent worker, historical replay, verified trader records, push delivery.
