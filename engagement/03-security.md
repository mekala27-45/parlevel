# 03 Security

Role play written by the engineer.

## Identities

One service account per component, listed with every role and the reason in docs/identities.md.
GitHub Actions signs in through workload identity federation; no key exists anywhere.

## Data paths

| From | To | How |
|---|---|---|
| Agent Runtime | toolbox-read, toolbox-write | HTTPS with an identity token; both services refuse unauthenticated calls (403 recorded in evidence/runs/toolbox-check.json) |
| toolbox-read | Spanner | read only transactions as parlevel-toolbox-read |
| toolbox-read | BigQuery | as parlevel-bq-reader, source set to read only with a 1 GiB byte cap |
| toolbox-write | Spanner | one INSERT OR IGNORE statement, drafts only |
| Approval code | Spanner | status change and approval log in one transaction |

## What the agents cannot do

- Run any SQL they write. Every tool is a fixed statement with typed, bounded parameters.
- See or set the planner id or the planning date. Both are secure parameters bound by the application.
- Read another planner's items. Every scoped tool filters by the bound planner id.
- Approve or place an order. Approval is application code after a person answers the pause.
- Draft after a retrieved passage tried to instruct them. The draft callback refuses for the rest of the run.

## The approval rule

A draft becomes APPROVED or REJECTED only when the planner answers the pause in the morning
review. The approval log stores who, when, the decision, the reason and a SHA-256 fingerprint of
the evidence the planner was shown.
