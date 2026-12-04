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
| 12-05 01:50 | Golden set: 4 of 60 correct. Agents answered "records unavailable" for most stock, vendor and demand questions | read the recording; policy search (no secure parameter) works, tools with secure parameters fail often inside Agent Runtime | open | next session: log the secure parameter getter inside the runtime and test the binding of the run ledger in nested AgentTool runs |
