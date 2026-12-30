# Local Infrastructure Topology

- **PostgreSQL 19.0 (Windows Host OS):** All 5 service databases (`intake_db`, `reconciliation_db`, `discrepancy_db`, `reporting_db`, `audit_db`) are hosted on the main Windows OS and owned by the non-superuser role `frp_dev`. Use the `my-postgres` MCP server for inspecting schemas and queries.
- **Infrastructure VM (`frp-vm`):** Ubuntu VM running in VirtualBox at `192.168.56.50`. Connect via `ssh frp-vm "<cmd>"` (alias, user, port, and key auth are configured locally in `~/.ssh/config`). Use this VM for Kafka, Kafka UI, Minikube, and other non-database infrastructure. **Do not** run PostgreSQL inside this VM.
- **Networking Notes:**
  - Kafka running on `frp-vm` must advertise `192.168.56.50:9092` (not `localhost`) so services on Windows can connect.
  - Services running inside `frp-vm` that need to reach PostgreSQL on Windows must use the VirtualBox Host-Only host IP (typically `192.168.56.1`), not `localhost`.
  - Keep credentials and local passwords only in `.env` (gitignored); never commit secrets or keys.
