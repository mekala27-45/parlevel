#!/usr/bin/env bash
# The stream demo: topic and subscription, then the job, the replay, the proof and the drain.
# parlevel/stream/demo.py drains the job in a finally block; down.sh drains anything left.
source "$(dirname "$0")/lib.sh"
bash "${INFRA_DIR}/up.sh" stream
python -m parlevel.stream.demo
