# 09 Cost

## The bill as read

| Read on | Period | Total shown | Note |
|---|---|---|---|
| 2026-12-05 about 00:05 local | 1 to 4 December 2026 | 0.00 dollars | the console says costs take a few hours to show and can take more than 24 hours |
| 2026-12-05 about 13:10 local | 1 to 5 December 2026 | 0.00 dollars after credits | usage 2.26 dollars on Vertex AI (the Gemini platform), all of it covered by credits; Cloud Run 0.00; Cloud Text-to-Speech 0.00 (the first model probe). Training, tuning and the endpoint may still be landing |

This file is updated from Billing, Reports once the day's usage has landed. No figure here is an
estimate dressed as a bill.

## What ran, from the evidence files

| Resource | How long | Where it is recorded |
|---|---|---|
| BigQuery curation | about 14 GB billed across the curation queries (inside the monthly free tier) | evidence/runs/bq-curation.json |
| Training job, n1-standard-4 | about 16 minutes | evidence/runs/training-job.json |
| Tuning job, 8 trials, 2 at a time | 30.7 minutes | evidence/runs/tuning-job.json |
| Online endpoint, n1-standard-2, one replica | deployed for about 35 minutes, then undeployed by down | evidence/runs/endpoint-deploy.json, parity-test.json |
| Agent Runtime | zero minimum instances; billed only while answering | evidence/runs/agent-runtime-deploy.json |
| Cloud Run Toolbox services | zero minimum instances | evidence/runs/toolbox-check.json |
| Spanner | free trial instance | evidence/runs/spanner-seed.json |
| Gemini tokens | counted per question in the golden set run | evidence/runs/golden-eval-*.json |

## Session two, measured (not a bill)

From python -m parlevel.infra.cost on 2026-12-06 (evidence/runs/cost-report.json).

| What | Measured |
|---|---|
| Agent model tokens, golden runs and experiments of 2026-12-05 and 06 | about 2.30 dollars at the regional list price, an upper bound |
| Not in that figure | the verifier's model checks, the embeddings for the AlloyDB corpus, single questions asked through the ask task, and the session one golden run (it recorded no token counts) |
| Online endpoint, n1-standard-2, one replica | deployed 23:51 to 01:33 UTC, about 1.7 hours |
| Pipeline runs | 2.7 and 9.9 minutes, plus a first run that stopped at the validate step |
| Dataflow, one n1-standard-2 worker with Streaming Engine | three jobs, each drained or cancelled by the demo |
| AlloyDB | free trial cluster, deleted after the measurements |

Bill read on 2026-12-07 11:40 New York time, 1 to 7 December, including session two: usage
12.08 dollars (Vertex AI 11.84, Dataflow 0.20, Cloud Run 0.02, networking 0.02, the rest 0.00),
all covered by the welcome credit. Total charged: 0.00. Credit left: 293.04 of 300.00, ending
5 March 2027.

At rest, what stays stored fits the free tiers: BigQuery 5.5 GiB (10 GiB free), Cloud Storage
6 MB, Artifact Registry one small repository, the Spanner free instance (removed on 2027-03-04).
Before the credit ends, billing is turned off for the project so nothing can reach the card.

## After a session

The down task reported "nothing billable is up, total about 0.00 USD per hour" on 2026-12-05 and
again on 2026-12-06 after session two.

## A month of light use

Agent Runtime, Cloud Run and the endpoint bill only while used or deployed, Spanner and AlloyDB
are on free trials, and BigQuery stays inside the free tier at this size. A month of light use is
the model tokens of the questions asked plus any hours the endpoint is left deployed. The token
side is measured per question in the golden set run; multiply by the questions you expect.
