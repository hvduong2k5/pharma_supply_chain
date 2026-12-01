# Isolated Demo Environment Verification

_Verified: 2026-12-01_

## Target

| Item | Verified value |
| --- | --- |
| Bench | `/home/hvduong/frappe/pharma-demo-bench` |
| Site | `pharma.localhost` |
| Database | MariaDB 11.8.9 |
| Frappe | 16.52.0, `4515014c87ece6cb20ee91d2cfb121c5cbd1ff4a` |
| ERPNext | 16.51.1, `5af6561f5aa48104559692fb4fd82f2580e8d338` |
| Custom app | `pharma_supply_chain` (soft-linked to the project repository) |
| Installed apps | `frappe`, `erpnext`, `pharma_supply_chain` |

## Isolation controls

The original Bench and PostgreSQL site `site-pharma.localhost` were not modified.

The demo Bench uses separate runtime ports: Redis cache/socket.io 14000, Redis queue 12000, web 8100, Socket.IO 9100, and file watcher 7787.

## Tests run

| Test | Result |
| --- | --- |
| MariaDB root authentication | Passed; server reported 11.8.9 |
| Create `pharma.localhost` with `--db-type mariadb` | Passed |
| Install ERPNext | Passed |
| Install `pharma_supply_chain` | Passed |
| `bench --site pharma.localhost migrate` | Passed after starting the demo Bench's separate Redis cache and queue instances |
| `bench --site pharma.localhost list-apps` | Passed; all three target apps listed |

Scheduler is currently disabled and no workers are running. That is expected for this baseline; scheduler/worker validation belongs to the alerting phase.
