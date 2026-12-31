"""Reports and metrics (ADR 0012): docs/architecture/reports.md.

Every figure is counted from the records, as they were known at a moment (``as_of``), by the
``reports`` worker (``worker.py``) when someone asks, never in the API's processes (#399). Each
starts from ``records.Records``, the one place that says which decisions count. Each report has its
own definitions, with its citation. Nothing here returns a person's id."""
