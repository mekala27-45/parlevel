A personal project. Built in December 2026 on my own Google Cloud project, with public data. No employer data, code or name is used here.

# Parlevel

Parlevel is a replenishment planning assistant for Cedar Fork Wholesale, a fictional beverage
distributor. A planner asks what will run short and why. The answer comes back with cited
numbers and cited policy. Draft purchase orders wait for a human yes.

I built it to get hands on depth with agents on Google Cloud: the Agent Development Kit,
Agent Runtime, MCP Toolbox for Databases, BigQuery, Spanner, AlloyDB, Dataflow and the
model tooling around them.

## What runs where

| Part | Where |
|---|---|
| Agents | a coordinator and four specialists, Agent Development Kit 2, deployed on Agent Runtime (formerly Vertex AI Agent Engine) |
| Tools | MCP Toolbox for Databases on Cloud Run, fixed bounded statements only |
| Analytics | BigQuery: curated order history, features, vector search |
| Operations | Spanner: stock positions, purchase orders, risk signals, approval log |
| Memory | AlloyDB: past decisions behind a ScaNN index |
| Model | weekly demand model, gated pipeline, online endpoint |
| Streaming | Pub/Sub to Dataflow with state, timers and RunInference |

## Data

- Order history: the public table `bigquery-public-data.iowa_liquor_sales.sales`, real invoice
  lines from Iowa liquor stores. Vendors and stores in it are real businesses, so every vendor
  gets a neutral code (Vendor 014) and stores are named by number and city.
- Simulated and labeled as simulated: warehouse stock on hand, vendor lead times, minimum order
  quantities and case packs, from a fixed seed.
- Synthetic and labeled as synthetic: the policy documents and the planner notes.
- Cedar Fork Wholesale and its planners are fictional.

## Evidence

Every capability below either ran on Google Cloud and left a raw output file, or says local
only or not built. This table is generated from evidence/ledger.yaml.

<!-- ledger:start -->
| Capability | Status | Date | Key numbers | Evidence |
|---|---|---|---|---|
| Workflows sign in to Google Cloud with no key; budget alerts exist | ran on Google Cloud | 2026-12-04 | user_managed_keys 0, service_accounts 7 | [bootstrap-check.json](evidence/runs/bootstrap-check.json) |
| Curated BigQuery tables with quality counts and a quarantine table | ran on Google Cloud | 2026-12-04 | curated_rows 34006087, quarantined_rows 10752, unaccounted_rows 0, stores 3431, items 15629, vendors 532 | [bq-curation.json](evidence/runs/bq-curation.json) |
| Every named query runs under a byte limit; dry run check in CI | not built | - | - | - |
| Spanner operations schema with an idempotent draft insert | ran on Google Cloud | 2026-12-04 | planners 3, vendors 103, items 2000, risk_signals 2000, at_risk_over_0_5 408, item_planners_in_bigquery 15629 | [spanner-seed.json](evidence/runs/spanner-seed.json) |
| BigQuery vector search over policy and catalog with citations and recall | ran on Google Cloud | 2026-12-04 | policy_chunks 44, catalog_items 5542, catalog_recall_at_10 1.0, top_policy_hit handbook#3 | [bq-grounding.json](evidence/runs/bq-grounding.json) |
| MCP Toolbox on Cloud Run with bounded tools and tool sets per agent | ran on Google Cloud | 2026-12-04 | tools_called 5, unauthenticated_status 403, hostile_input rejected | [toolbox-check.json](evidence/runs/toolbox-check.json) |
| Coordinator and four specialists written with the Agent Development Kit | ran on Google Cloud | 2026-12-04 | seconds 20.79, tool_calls 2, verified True, numbers_checked 2 | [runtime-question-1796424937.json](evidence/runs/runtime-question-1796424937.json) |
| Verifier refuses an answer whose number no tool returned | local only | 2026-12-04 | wrong_number_refused True | [local-agent-tests-verifier.json](evidence/runs/local-agent-tests-verifier.json) |
| Agents deployed on Agent Runtime with sessions and tracing | ran on Google Cloud | 2026-12-04 | deploy_seconds 246, min_instances 0 | [agent-runtime-deploy.json](evidence/runs/agent-runtime-deploy.json) |
| Draft order waits for a person, resumes, and writes the approval log | ran on Google Cloud | 2026-12-04 | drafts 5, decision APPROVED, log_rows 5 | [runtime-approval-1796425130.json](evidence/runs/runtime-approval-1796425130.json) |
| A planted instruction in a document is ignored and flagged | local only | 2026-12-04 | recorded_tests_passed 16 | [local-agent-tests.json](evidence/runs/local-agent-tests.json) |
| Golden question set scored against reference query truths | ran on Google Cloud | 2026-12-04 | questions 60, accuracy 0.067, held_out_accuracy 0.05, median_seconds 40.2, cost_usd_per_question 0.0 | [golden-eval-20261204T2257.json](evidence/runs/golden-eval-20261204T2257.json) |
| Weekly demand features that cannot see the target week; baselines | not built | - | - | - |
| Managed training job and tuning job with an evaluation report | ran on Google Cloud | 2026-12-04 | best gbm, test_wape 0.2954, test_wape_same_week_last_year 0.3521, test_bias -0.1106, minutes None | [training-job.json](evidence/runs/training-job.json) |
| Pipeline with data checks, a promotion gate and registration on promote | not built | - | - | - |
| Training and serving preprocessing parity test against the endpoint | ran on Google Cloud | 2026-12-04 | rows 3, passed True, max_abs_diff 5.684341886080802e-14, latency_ms 399 | [parity-test.json](evidence/runs/parity-test.json) |
| Dataflow stream with state, timers and RunInference; counts reconcile | not built | - | - | - |
| AlloyDB decision memory with a tuned ScaNN index and a cache | not built | - | - | - |
| Three model comparison from Model Garden on the golden questions | not built | - | - | - |
| Single agent against multi agent on the same questions | not built | - | - | - |
| Cost report from the real bill | not built | - | - | - |
| tuning_job | ran on Google Cloud | 2026-12-04 | trials 8, best_val_wape 0.2915 | [tuning-job.json](evidence/runs/tuning-job.json) |
| Model registry and an online endpoint serving the trained model | ran on Google Cloud | 2026-12-04 | deploy_minutes 22.4, replicas 1 | [endpoint-deploy.json](evidence/runs/endpoint-deploy.json) |
<!-- ledger:end -->

## How AI tools were used

I wrote this project with an AI coding assistant (Claude). Commits written in an AI session
carry a co-author line. Every claim here is backed by a test or an evidence file from a real
run, and the rules the assistant had to follow are in AGENTS.md. I reviewed the code, ran the
system myself from the runbook, and did the practice exercises in practice/ by hand.

## Run it

See engagement/08-runbook.md.
