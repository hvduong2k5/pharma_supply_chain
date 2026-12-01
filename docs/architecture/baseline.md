# Architecture Baseline

_Captured: 2026-12-01. This document records observed state only; it does not approve a target architecture._

## Bench observed

| Area | Observed state |
| --- | --- |
| Bench path | `/home/hvduong/frappe/frappe-bench` |
| Runtime style | Existing Bench development setup (`Procfile` runs `bench serve`, Socket.IO, scheduler and worker); no Docker Compose file was found at the Bench root. |
| Frappe | `version-16`, version `16.52.0`, commit `4515014c87ece6cb20ee91d2cfb121c5cbd1ff4a` |
| ERPNext source | `version-16`, version `16.51.1`, commit `5af6561f5aa48104559692fb4fd82f2580e8d338` |
| Custom app | `pharma_supply_chain`, `main`, commit `29b6ff0944e08be34aed293cdbbfb4a157149a98` |
| App remote | `https://github.com/hvduong2k5/pharma_supply_chain.git` |

The Frappe and ERPNext source trees are on compatible major branch `version-16`; their patch versions differ by one release. No upgrade was performed.

## Site observed

| Area | Observed state |
| --- | --- |
| Existing site | `site-pharma.localhost` |
| Database engine | PostgreSQL (as configured in the site configuration) |
| Installed apps | `frappe`, `pharma_supply_chain` |
| ERPNext installed on this site | No |

No database credential is recorded in source control or this document.

## App observed

The app is the generated Frappe app skeleton. It has no custom DocTypes, fixtures, modules, workflows, reports, migrations, or business hooks yet. Its `required_apps` setting is currently unset, so it does not declare ERPNext as a dependency.

## Consequence

The current site cannot validate the ERPNext procurement, inventory, batch, sales, quality, POS, or accounting acceptance flows. Schema and migration work remains paused until the target database, target site and ERPNext installation decision are approved.
