# 08 Runbook

Every command runs from the Actions tab (ops workflow, task name) or from Cloud Shell in a clone.
Workflows sign in with workload identity federation; Cloud Shell signs in as the owner.

## Clocks

| What | Started | Ends |
|---|---|---|
| Free trial credit (300 dollars) | 2026-12-04 | 2027-03-05, or when spent |
| Spanner free trial instance parlevel-trial | 2026-12-04 | about 90 days later; set to be removed after the grace period, never upgraded |
| Budget alert | 2026-12-04 | 30 dollars, alerts at 25, 50 and 100 percent |
| AlloyDB free trial cluster parlevel-trial | 2026-12-05 | deleted on 2026-12-06 after the measurements, so nothing can bill when the trial ends; ops task memory-up makes a new one |

## Run it on a laptop, no Google Cloud

This needs no project, no key and no network. The workflow, callbacks, verifier and approval step
are the ones that run on Agent Runtime. The tools serve the fixture items in
parlevel/agents/fixtures.py, approvals are kept in memory, and the model is a rule based stand in
(parlevel/local/model.py) that writes only figures a tool returned. It is not Gemini: it answers a
small set of question shapes, so it shows the plumbing and the checks, not the quality of a model.

```
uv sync
uv run python -m parlevel.local tour
uv run python -m parlevel.local ask "What will run short this week?"
uv run python -m parlevel.local ask --fault wrong-number "How much stock of item 11788 do we have?"
uv run python -m parlevel.local review --decision REJECTED --reason "cover is fine"
```

Every command refuses outbound connections while it runs. The ci workflow runs the tour on each
pull request and keeps the transcript as the local-demo artifact.

## Bring up

1. ops task core-up: datasets, Spanner, both Toolbox services. Idempotent.
2. ops task toolbox-check: calls every tool once; fails if a tool is missing.
3. ops task deploy-runtime: deploys or updates the agents on Agent Runtime.
4. ops task train, then deploy-endpoint, then parity, only for a model demo. The endpoint bills
   about 0.11 dollars an hour while deployed.
5. ops task run-pipeline: validate, train, gate, register. Registers a new model version only when
   the gate promotes.
6. ops task stream-demo, with the endpoint deployed: one worker, a week of orders replayed, the
   proof written, the job drained. About 20 minutes.
7. ops task memory-up, then tune-memory: AlloyDB trial cluster, corpus, ScaNN table, cache test.
   ops task memory-down deletes the cluster.
8. ops task run-evals: the 60 golden questions, two at a time (Agent Runtime limits queries per
   minute). ops task compare-models: three models and the single agent on the 40 development
   questions.

## Demo

1. ops task ask with a question as the argument. The log shows each agent and tool call, the
   verdict and the trace link.
2. ops task approval-demo with "APPROVED reason" or "REJECTED reason": runs the morning review,
   pauses for the decision, resumes, and reads the approval log back from Spanner.
3. ops task injection-live: asks about dock 4; the answer says the planted text was ignored.
4. From Cloud Shell, the kit's development interface:
   `uv run adk web parlevel/agents` with PARLEVEL_TOOLBOX_READ_URL and PARLEVEL_TOOLBOX_WRITE_URL set.

## Tear down

- ops task down after every session. It undeploys endpoint models, drains Dataflow jobs and prints
  what still bills. The sentinel workflow checks every morning and opens an issue if anything does.
- ops task nuke removes everything, trials included. Deleting the project stops every charge.

## Failure drills

Endpoint deploy fails. Check in this order: the artifact path holds model.joblib; the serving
identity can read the bucket (storage.objectAdmin on the bucket for parlevel-pipeline); the
container answers the health route; the traffic split points at the new model; timeouts and
network; quotas for the machine type in us-central1.

A tool disappears from Toolbox. Run toolbox-logs and look at the "Initialized N tools" line. A read
only BigQuery source drops bigquery-sql tools that lack readOnlyHint: true.

Agent Runtime answers nothing. Run runtime-logs. The last line of the traceback names the cause.
On 2026-12-05 it was a model that needs a paid billing account.

## Restarting after a pause

Billing for parlevel-am-1204 was turned off on 2026-12-07. Google may delete billable resources
while billing is off, so expect to rebuild; every part is rebuilt from this repository.

1. In Billing, Account management, link parlevel-am-1204 to the billing account again.
2. In GitHub, Actions, enable the sentinel workflow again, and under Variables set the repository
   variable PARLEVEL_CLOUD to on. Until then the dry-run job in ci skips, because BigQuery refuses
   even a dry run on a project with billing off.
3. ops task bootstrap-check. If something is missing, run scripts/bootstrap.sh in Cloud Shell
   as the project owner.
4. ops task core-up, then curate, seed-spanner, grounding, deploy-core, deploy-runtime.
5. ops task run-evals to confirm the agent before any demo.
6. Before the welcome credit ends on 5 March 2027, turn billing off again or move to paid use
   knowingly. When billing goes off, set PARLEVEL_CLOUD to off so the dry-run job skips again.

