# 06 Blockers

From the private build log. Each entry is something that stopped progress, what I tried, how
long it took and where the answer came from.

| When (UTC) | Blocker | What I tried | Time | Where the answer came from |
|---|---|---|---|---|
| 12-04 21:30 | gcloud services enable failed: SU_MAX_BATCH_SIZE_EXCEEDED | read the error: at most 20 services per call | 5 min | the error message |
| 12-04 21:58 | 429 RESOURCE_EXHAUSTED creating service accounts | retry with a 30 second wait | 10 min | the error message names the per minute quota |
| 12-04 22:20 | bootstrap check treated a permission error as a key | made the check fail on errors; gave the deployer service account viewer | 10 min | the workflow log |
| 12-04 22:28 | no evidence saved from three green runs | found git add aborts on a missing pathspec (site/ was empty) | 10 min | the workflow log said "no evidence changes" |
| 12-04 23:08 | grounding stopped by the byte cap: 20 MB minimum billed | raised the cap for that one file | 5 min | BigQuery error text |
| 12-04 23:24 | identity tokens in workflows | fetch_id_token (no federated support); gcloud impersonating itself (needs token creator on itself); then generateIdToken from the federated principal | 30 min | IAM error text and the google-auth source |
| 12-04 23:58 | BigQuery tools missing from Toolbox, no warning | four check runs; Cloud Run logs showed "Initialized 4 tools" | 40 min | Toolbox docs: a readOnly BigQuery source hides bigquery-sql tools without readOnlyHint |
| 12-05 00:20 | Agent Runtime 404 on gemini-flash-latest | runtime warnings task; found my config edit never applied | 20 min | Agent Runtime logs |
| 12-05 00:35 | Agent Runtime: 403 "Access requires an eligible paid billing account" on Gemini 3.8 Flash | read the full runtime traceback through a log task | 15 min | the error text; the trial account must be upgraded (Money A) |
| 12-05 01:50 | Golden set: 4 of 60 correct. Agents answered "records unavailable" for most stock, vendor and demand questions | read the recording; guessed the secure parameter binding | cleared 12-05 23:10 | the guess was wrong; see the next row |
| 12-05 23:05 | same golden failure, session two | searched the Agent Runtime log for the framework's own error: "will run without the tools from toolset ToolboxToolset ... Session is closed"; AgentTool closes each specialist's runner, which closed the shared Toolbox session | 10 min | Agent Runtime logs, then the toolbox_adk source (decision 009) |
| 12-05 23:20 | golden rerun: 50 of 60 questions failed in under a second | the recording held 429 "Query Reasoning Engine requests per minute per region"; five questions at once was too many | 10 min | the error text; two at a time with a wait and retry |
| 12-05 23:35 | pipeline validate step failed at import | the step container held only the bundled files and train_job.py was missing; added it and a test that imports the step from the bundle alone | 10 min | the custom job log |
| 12-05 23:45 | pipeline validate failed the leak check: 692 mean_4 rows | the check's own read started in 2019, so early 2019 rows had earlier weeks outside the frame; compare only rows with four earlier weeks inside it | 10 min | reading the counts: lag_1 and lag_52 matched exactly |
| 12-05 23:45 | AlloyDB instance create refused | the password complexity flag is required when public IP is on | 5 min | the error text |
| 12-05 23:50 | stream demo could not stage its code | the runner environment has no setuptools; built a small wheel by hand | 10 min | the Beam stager traceback |
| 12-06 00:00 | drafting questions still failed: step cap, token budget, a looping drafter, and a scorer that could not see the draft | four fixes (decision 010) | 40 min | two live drafting questions and the run recordings |
| 12-06 00:30 | Dataflow job processed nothing for 30 minutes | worker logs: Streaming Engine endpoint closed with NOT_FOUND, and warnings that the subscription could not be read; removed the timestamp attribute (no tracking subscription) and gave the worker viewer on the subscription | open at the time of writing | Dataflow worker logs through a log task |
