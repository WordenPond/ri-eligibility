"""Reports and metrics (ADR 0012): docs/architecture/reports.md.

Every figure is counted live from the records, as they were known at a moment (``as_of``), and
starts from ``records.Records``, the one place that says which decisions count. Each report has its
own definitions, with its citation. Nothing here returns a person's id."""
