# Build state

Updated: 2026-12-06 (end of session two)

## Reached

Phase 1 and Phase 2 built and run on Google Cloud, with evidence for each part in
evidence/ledger.yaml: bootstrap, curation, Spanner, grounding, Toolbox on Cloud Run, agents on
Agent Runtime, approval flow, golden set, training and tuning jobs, pipeline with a gate, registry
and endpoint, parity test, Dataflow stream with its proof, AlloyDB memory with ScaNN tuning, model
comparison, single against multi agent, byte check in CI, cost report.

Local only: the planted instruction test and the verifier's wrong number test (recorded tests).

## Next

1. A held out golden run on gemini-3.5-flash-lite, then move the agents to it (decision 011).
2. An AlloyDB role for the agent identity (project owner), then decision recall in the drafter.
3. The order quantity formula inside the draft statement.
4. A bill reading that includes session two, then run python -m parlevel.infra.cost again.

## Paused

Billing for the project was turned off on 2026-12-07 at the owner's request, until an interview
is scheduled. The daily cost check workflow is paused too. To restart, follow "Restarting after a
pause" in engagement/08-runbook.md.

## Blocked

Nothing. Everything that bills while idle is down: endpoint undeployed, Dataflow jobs drained,
AlloyDB cluster deleted. Agent Runtime and Cloud Run run with zero minimum instances.
