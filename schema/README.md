# Legacy Reference Schema

> **Deprecated / Non-Authoritative:** `backend/alembic/` is the sole authoritative schema and migration mechanism for THE BIN Fleet OS.

`001_initial_schema.sql` is preserved only as an initial architectural reference and is **not** executed by `docker-compose.yml`, `Dockerfile`, or any production deployment workflow. Do not mount or apply it alongside Alembic migrations.
