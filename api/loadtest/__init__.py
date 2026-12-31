"""The load test (docs/architecture/load-test.md): synthetic cases at statewide volume, in a
throwaway database, and how long the system takes to serve them. Never part of the production
image, and it refuses any database but its own."""
