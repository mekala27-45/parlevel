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
| Memory | AlloyDB: decision memory and planner notes behind a ScaNN index, measured from the workflows; the drafter does not read it yet (decision 012) |
| Model | weekly demand model: training and tuning jobs, a pipeline that checks the data, gates and registers, an online endpoint |
| Streaming | Pub/Sub to Dataflow: keyed state drops duplicates, timers expire old days, RunInference calls the endpoint; rules in parlevel/stream/logic.py |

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
| Every named query runs under a byte limit; dry run check in CI | ran on Google Cloud | 2026-12-05 | queries_dry_run 5, queries_skipped 18, over_header 0, largest_bytes 77761505, hard_max_bytes 21474836480 | [bq-dry-run.json](evidence/runs/bq-dry-run.json) |
| Spanner operations schema with an idempotent draft insert | ran on Google Cloud | 2026-12-04 | planners 3, vendors 103, items 2000, risk_signals 2000, at_risk_over_0_5 408, item_planners_in_bigquery 15629 | [spanner-seed.json](evidence/runs/spanner-seed.json) |
| BigQuery vector search over policy and catalog with citations and recall | ran on Google Cloud | 2026-12-04 | policy_chunks 44, catalog_items 5542, catalog_recall_at_10 1.0, top_policy_hit handbook#3 | [bq-grounding.json](evidence/runs/bq-grounding.json) |
| MCP Toolbox on Cloud Run with bounded tools and tool sets per agent | ran on Google Cloud | 2026-12-04 | tools_called 5, unauthenticated_status 403, hostile_input rejected | [toolbox-check.json](evidence/runs/toolbox-check.json) |
| Coordinator and four specialists written with the Agent Development Kit | ran on Google Cloud | 2026-12-06 | seconds 90.96, tool_calls 1, verified True, numbers_checked 11 | [runtime-question-1796516547.json](evidence/runs/runtime-question-1796516547.json) |
| Verifier refuses an answer whose number no tool returned | local only | 2026-12-04 | wrong_number_refused True | [local-agent-tests-verifier.json](evidence/runs/local-agent-tests-verifier.json) |
| Agents deployed on Agent Runtime with sessions and tracing | ran on Google Cloud | 2026-12-06 | deploy_seconds 166, min_instances 0 | [agent-runtime-deploy.json](evidence/runs/agent-runtime-deploy.json) |
| Draft order waits for a person, resumes, and writes the approval log | ran on Google Cloud | 2026-12-04 | drafts 5, decision APPROVED, log_rows 5 | [runtime-approval-1796425130.json](evidence/runs/runtime-approval-1796425130.json) |
| A planted instruction in a document is ignored and flagged | local only | 2026-12-04 | recorded_tests_passed 16 | [local-agent-tests.json](evidence/runs/local-agent-tests.json) |
| Golden question set scored against reference query truths | ran on Google Cloud | 2026-12-06 | questions 60, accuracy 0.933, held_out_accuracy 0.85, median_seconds 13.48, cost_usd_per_question 0.00643 | [golden-eval-20261206T0049.json](evidence/runs/golden-eval-20261206T0049.json) |
| Weekly demand features that cannot see the target week; baselines | ran on Google Cloud | 2026-12-05 | rows_checked 104091, lag_1_mismatches 0, lag_52_mismatches 0, mean_4_mismatches 0, last_target_week 2026-04-20, passed True | [features-leak-check-1796514470.json](evidence/runs/features-leak-check-1796514470.json) |
| Managed training job and tuning job with an evaluation report | ran on Google Cloud | 2026-12-04 | best gbm, test_wape 0.2954, test_wape_same_week_last_year 0.3521, test_bias -0.1106, minutes None | [training-job.json](evidence/runs/training-job.json) |
| Pipeline with data checks, a promotion gate and registration on promote | ran on Google Cloud | 2026-12-05 | data_checks_passed True, candidate_validation_wape 0.2915, same_week_last_year_wape 0.3532, champion_validation_wape 0.2984, margin 0.05, promoted True, registered_version 2, minutes 9.9 | [pipeline-run-1796514470.json](evidence/runs/pipeline-run-1796514470.json) |
| Training and serving preprocessing parity test against the endpoint | ran on Google Cloud | 2026-12-04 | rows 3, passed True, max_abs_diff 5.684341886080802e-14, latency_ms 399 | [parity-test.json](evidence/runs/parity-test.json) |
| Dataflow stream with state, timers and RunInference; counts reconcile | ran on Google Cloud | 2026-12-06 | events_unique 1485, events_scored 1485, duplicates_sent 43, duplicates_dropped 43, malformed_sent 7, dead_letters_malformed 7, late_sent 15, late_dead_letters 15, latency_p50_ms 12159, latency_p95_ms 26172, all_counts_reconcile True, final_state JOB_STATE_DRAINED | [stream-proof-1796519577.json](evidence/runs/stream-proof-1796519577.json) |
| AlloyDB decision memory with a tuned ScaNN index and a cache | ran on Google Cloud | 2026-12-06 | rows_loaded 20673, queries 100, chosen_setting scann num_leaves_to_search=30, chosen_recall_at_10 0.965, chosen_p50_ms 2.997, exact_p50_ms 68.723, cache_repeat_p50_ms 140.45, cache_first_p50_ms 1306.175, decisions_written 5 | [alloydb-memory-1796516965.json](evidence/runs/alloydb-memory-1796516965.json) |
| Three Gemini tiers compared on the 40 development questions | ran on Google Cloud | 2026-12-06 | questions 40, 3_8_flash_accuracy 0.975, 3_8_flash_cost_usd_per_q 0.00678, 3_5_flash_lite_accuracy 1.0, 3_5_flash_lite_cost_usd_per_q 0.00199, 3_1_flash_lite_accuracy 1.0, 3_1_flash_lite_cost_usd_per_q 0.0015 | [model-comparison-20261206T0135.json](evidence/runs/model-comparison-20261206T0135.json) |
| Single agent against multi agent on the 40 development questions | ran on Google Cloud | 2026-12-06 | questions 40, multi_accuracy 0.975, single_accuracy 1.0, multi_median_seconds 13.48, single_median_seconds 9.79, multi_mean_tokens 7265, single_mean_tokens 6278 | [single-vs-multi-20261206T0205.json](evidence/runs/single-vs-multi-20261206T0205.json) |
| Cost report from the real bill | ran on Google Cloud | 2026-12-07 | last_bill_read_at 2026-12-07 11:40 America/New_York, last_bill_usage_usd 12.08, last_bill_after_credits_usd 0.0, measured_agent_tokens_usd 2.3, budget_usd 30 | [cost-report.json](evidence/runs/cost-report.json) |
| Hyperparameter tuning job, 8 trials, 2 at a time | ran on Google Cloud | 2026-12-04 | trials 8, best_val_wape 0.2915 | [tuning-job.json](evidence/runs/tuning-job.json) |
| Model registry and an online endpoint serving the trained model | ran on Google Cloud | 2026-12-05 | deploy_minutes 16.0, replicas 1 | [endpoint-deploy.json](evidence/runs/endpoint-deploy.json) |
| The whole workflow on a laptop with fixture tools, no cloud and no network | local only | 2026-12-12 | questions 8, verified 7, refused_invented_number 1, planted_text_flagged True, drafts_approved 2, seconds_all_turns 0.167 | [local-demo-49012297119.json](evidence/runs/local-demo-49012297119.json) |
<!-- ledger:end -->

## Reading the numbers

- The golden set has 60 questions with truths from reference queries, never from a model. Two
  runs on 2026-12-06, 26 minutes apart on the same deployment, scored 59 and 56. The ledger shows
  the later one; the note says why they differ. Earlier runs scored 4 and 45; decisions 009 and 010
  say what was wrong and what changed.
- Costs per question are token counts times the list price for the region, an upper bound. The
  bill itself is in engagement/09-cost.md.
- Latencies measured from the GitHub runner include the network round trip to us-central1. Where
  a server side time exists (AlloyDB EXPLAIN ANALYZE), the table says so.

## How AI tools were used

I wrote this project with an AI coding assistant (Claude). Commits written in an AI session
carry a co-author line. Every claim here is backed by a test or an evidence file from a real
run, and the rules the assistant had to follow are in AGENTS.md. I reviewed the code, ran the
system myself from the runbook, and did the practice exercises in practice/ by hand.

## Run it

On a laptop, with no Google Cloud project, key or network:

```
uv sync
uv run python -m parlevel.local tour
```

The tour runs the real workflow (routing, specialists, verifier, the morning review pause and the
approval log) on fixture data with a rule based stand in for the model. It shows how the parts fit
and what the checks catch, not how well Gemini answers; the golden set above measures that.

On Google Cloud, see engagement/08-runbook.md.
