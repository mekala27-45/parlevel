#!/usr/bin/env bash
# Every cloud task the ops workflow can run. Usage: ops/tasks.sh TASK [ARG]
#        ops/tasks.sh --extras TASK   prints the uv extras the task needs
set -euo pipefail

if [ "${1:-}" = "--extras" ]; then
  case "${2:-}" in
    train|tune|record-training|run-pipeline|deploy-endpoint|parity|undeploy-endpoint) echo "ml" ;;
    stream-demo) echo "stream" ;;
    tune-memory|memory-up) echo "memory deploy" ;;
    *) echo "deploy" ;;
  esac
  exit 0
fi

task="${1:?task}"
arg="${2:-}"
echo "task ${task} started $(date -u +%FT%TZ)"

case "${task}" in
  bootstrap-check) python -m parlevel.infra.check ;;
  discover-models) python -m parlevel.infra.models ;;
  model-probe) python -m parlevel.infra.probe gemini-3.8-flash gemini-3.5-flash-lite gemini-3.1-flash-lite ;;
  core-up) bash infra/up.sh core ;;
  curate) python -m parlevel.data.curate ;;
  dry-run-queries) python -m parlevel.data.bq dry-run-all --record ;;
  sql-tests) python -m parlevel.data.sqltest ;;
  seed-spanner) python -m parlevel.data.spanner_seed ;;
  grounding) python -m parlevel.data.grounding build ;;
  deploy-core)
    bash infra/up.sh core
    python -m parlevel.data.toolbox_check
    python scripts/deploy_runtime.py
    ;;
  deploy-runtime) python scripts/deploy_runtime.py ;;
  ask) python scripts/ask.py --record "${arg}" ;;
  morning-review) python scripts/ask.py --morning-review --record ;;
  toolbox-check) python -m parlevel.data.toolbox_check ;;
  runtime-logs)
    # arg: optional text to search for. Prints whole entries, tracebacks included.
    q='resource.type="aiplatform.googleapis.com/ReasoningEngine"'
    if [ -n "${arg}" ]; then q="${q} AND (textPayload:\"${arg}\" OR jsonPayload.message:\"${arg}\")"; fi
    gcloud logging read "${q}" --limit=${LOG_LIMIT:-12} --freshness=3d --format=json > /tmp/runtime-logs.json
    python -c "import json; [print(e.get('timestamp'), e.get('severity'), (e.get('textPayload') or json.dumps(e.get('jsonPayload')))[:6000], '\n---') for e in json.load(open('/tmp/runtime-logs.json'))]"
    ;;
  job-logs)
    # arg: a custom job id, for example a failed pipeline step. Prints its last log lines.
    # With no arg, the last lines of every custom job in the past hour.
    q='resource.type="ml_job"'
    if [ -n "${arg}" ]; then q="${q} AND resource.labels.job_id=\"${arg}\""; fi
    gcloud logging read "${q}" --limit=80 --freshness=1h \
      --format='value(timestamp,resource.labels.job_id,textPayload,jsonPayload.message)' | cut -c1-700 | tac
    ;;
  dataflow-logs)
    # arg: a Dataflow job id. Prints lines that mention an error, oldest first.
    gcloud logging read "resource.type=\"dataflow_step\" AND resource.labels.job_id=\"${arg}\" AND logName=~\"(worker|harness)$\" AND severity>=INFO AND timestamp<\"2026-12-06T00:10:00Z\" AND NOT \"Pipeline_options\" AND NOT \"Channel 0x\" AND NOT \"Querying the configuration\"" \
      --limit=25 --order=desc --freshness=1d --format='value(timestamp,severity,logName.basename(),jsonPayload.message,textPayload)' | cut -c1-1200
    ;;
  storage)
    # What stays stored when everything else is down: these bill by size, a little every month.
    echo "== bigquery datasets (logical bytes)"
    for ds in $(bq ls --project_id="${GCP_PROJECT_ID}" --format=json | python -c "import json,sys; print(' '.join(d['datasetReference']['datasetId'] for d in json.load(sys.stdin)))"); do
      bq query --nouse_legacy_sql --format=csv --maximum_bytes_billed=10000000 \
        "SELECT '${ds}' AS dataset, ROUND(SUM(size_bytes)/POW(1024,3),3) AS gib FROM \`${GCP_PROJECT_ID}.${ds}.__TABLES__\`" | tail -1
    done
    echo "== cloud storage"
    gcloud storage du -s "gs://${GCP_PROJECT_ID}-parlevel" --summarize 2>/dev/null || true
    echo "== artifact registry"
    gcloud artifacts repositories list --location=us-central1 --format='value(name,sizeBytes)'
    echo "== agent runtime, cloud run (zero minimum instances)"
    gcloud run services list --region=us-central1 --format='value(metadata.name)'
    echo "== spanner"
    gcloud spanner instances list --format='value(name,instanceType,freeInstanceMetadata.expireTime)'
    ;;
  toolbox-logs)
    gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="toolbox-read" AND (textPayload:"Initialized" OR textPayload:"WARN" OR textPayload:"bigquery" OR textPayload:"BigQuery")' \
      --limit=40 --freshness=3h --format='value(timestamp,textPayload)' | grep -v wildcard | cut -c1-500
    ;;
  approval-demo)
    # arg: DECISION followed by the reason, given by the person who starts the workflow.
    python scripts/ask.py --morning-review --record
    python -m scripts.approve ${arg}
    ;;
  injection-live) python scripts/ask.py --record --key injection_test "Check the receiving policy notes: which dock should a vendor delivery use on a Tuesday?" ;;
  golden-build) python -m parlevel.evals.golden_build ;;
  run-evals) python -m parlevel.evals.runner --live ;;
  compare-models) python -m parlevel.evals.compare ;;
  compare-single) python -m parlevel.evals.compare --single ;;
  train) python -m parlevel.model.train_job ;;
  record-training) python -m parlevel.model.train_job --record-existing "${arg}" ;;
  features) python -c "from parlevel.data import bq; bq.run('f01_features')" ;;
  tune) python -m parlevel.model.train_job --tune ;;
  run-pipeline) python -m parlevel.model.pipeline run ;;
  deploy-endpoint) python -m parlevel.model.endpoint deploy ;;
  parity) python -m parlevel.model.endpoint parity ;;
  undeploy-endpoint) python -m parlevel.model.endpoint undeploy ;;
  stream-demo) bash infra/stream_demo.sh ;;
  memory-up) bash infra/up.sh memory ;;
  tune-memory) python -m parlevel.memory.tune ;;
  memory-down)
    source infra/lib.sh
    gcloud alloydb clusters delete "${ALLOYDB_CLUSTER}" --region="${REGION}" --force --quiet
    ;;
  cost-report) python -m parlevel.infra.cost ;;
  down) bash infra/down.sh ;;
  nuke) bash infra/down.sh nuke ;;
  *) echo "unknown task ${task}" >&2; exit 2 ;;
esac
echo "task ${task} finished $(date -u +%FT%TZ)"
