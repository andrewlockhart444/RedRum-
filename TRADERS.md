# Optional trader evidence

Only include calls you have permission to use. Keep the JSON private, outside Git. The scanner reads a local file and returns aggregate counts. It never contacts the URLs, audits a brokerage, or verifies a person's identity or profits. A trusted operator must review the records and maintain the file. Do not let a feed or a caller edit the registry.

## Example with one fictional source

```json
{
  "traders": [{
    "trader": "sample",
    "source_group": "desk-1",
    "record_url": "https://example.invalid/records/sample",
    "history_start": "2026-07-01T00:00:00Z",
    "history_end": "2027-01-01T00:00:00Z",
    "reviewed_at": "2027-01-03T14:00:00Z",
    "net_expectancy": 2.10,
    "max_drawdown_pct": 12.6
  }],
  "calls": [{
    "trader": "sample",
    "url": "https://example.invalid/post/1001",
    "direction": "bearish",
    "published_at": "2027-01-04T14:44:00Z",
    "observed_at": "2027-01-04T14:44:20Z"
  }]
}
```

Before adding a trader, check a complete, independently supported SPX or ES record, including losses. Enter average dollars per completed trade after costs, peak-to-trough drawdown as a positive percentage, and the time you actually finished reviewing the record. Use a unique HTTPS permalink with a distinct path for each record and post. Group aliases, reposts and traders following a shared source together. IDs accept 1–64 ASCII letters, digits, dots, dashes and underscores, ignoring case.

A positive average over at least six calendar months is required. Review must precede or coincide with publication. Use timestamps with UTC offsets. Record when a call became observable to the system, including any ingestion delay. Retain the original times for historical replay and use the registry that was available then. Refresh stale reviews yourself. The code does not expire them.

Each trader's latest visible call within five minutes counts. Directions are `bearish`, `bullish` and `neutral`. A source group gets one vote. Confirmation requires at least three bearish groups, at least 80% bearish agreement, zero bullish groups and zero conflicts. Unregistered traders and future observations get no votes. Duplicate records or posts shared across groups invalidate the count. Use an atomic file replacement and keep the UTF-8 JSON file under 1 MiB. With no usable data, confirmation stays false.
