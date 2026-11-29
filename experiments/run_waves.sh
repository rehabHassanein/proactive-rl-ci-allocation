#!/usr/bin/env bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
# Trigger pipelines in small waves to avoid exceeding cluster runner capacity.
# Each wave triggers N pipelines and waits for them to finish before the next.
#
# Usage:
#   GITLAB_TOKEN=xxx ./run_waves.sh <label> <wave_size> <total>
# Example:
#   ./run_waves.sh measure-C-run007 10 35
set -euo pipefail

LABEL="${1:?label required}"
WAVE="${2:-10}"
TOTAL="${3:-35}"
PROJECT="rehabh/gitlab-ci-research/projectb"

done_count=0
wave_num=1
while [ "${done_count}" -lt "${TOTAL}" ]; do
    remaining=$(( TOTAL - done_count ))
    n=$(( remaining < WAVE ? remaining : WAVE ))
    echo "=== Wave ${wave_num}: triggering ${n} pipelines (${done_count}/${TOTAL} done) ==="
    python3 trigger_pipelines.py \
        --project "${PROJECT}" \
        --ref main \
        --count "${n}" \
        --interval 20 \
        --label "${LABEL}-wave${wave_num}"
    done_count=$(( done_count + n ))
    wave_num=$(( wave_num + 1 ))
    echo "=== Wave complete. ${done_count}/${TOTAL} total ==="
    sleep 10
done
echo "ALL WAVES COMPLETE: ${done_count} pipelines for ${LABEL}"
