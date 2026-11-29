#!/usr/bin/env bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
# Switch the experiment-config ConfigMap to a different condition and
# restart the webhook + operator so they pick up the change immediately.
#
# Usage:
#   ./rotate_condition.sh <A|B|C> <run_id>
# Example:
#   ./rotate_condition.sh A 004
#   ./rotate_condition.sh B 004
#   ./rotate_condition.sh C 004
set -euo pipefail

CONDITION="${1:?condition (A|B|C) required as first arg}"
RUN_ID="${2:?run_id required as second arg, e.g. 004}"

case "${CONDITION}" in
    A) WEBHOOK_POLICY="none";       NOTES="Tag-based baseline: webhook short-circuits, pod passes through unchanged." ;;
    B) WEBHOOK_POLICY="heuristic";  NOTES="Heuristic allocation: memory=p95*1.2, cpu=mean." ;;
    C) WEBHOOK_POLICY="rl";         NOTES="RL allocation: PPO model predicts CPU and memory." ;;
    *) echo "ERROR: condition must be A, B, or C (got ${CONDITION})" >&2; exit 1 ;;
esac

PATCH=$(printf '{"data":{"condition":"%s","run_id":"%s","webhook_policy":"%s","notes":"%s"}}' \
    "${CONDITION}" "${RUN_ID}" "${WEBHOOK_POLICY}" "${NOTES}")

echo "Patching experiment-config: condition=${CONDITION}, run_id=${RUN_ID}, webhook_policy=${WEBHOOK_POLICY}"
kubectl patch configmap experiment-config -n gitlab-operator --type merge -p "${PATCH}"

echo "Restarting resource-webhook to pick up new condition..."
kubectl rollout restart deployment/resource-webhook -n gitlab-operator
kubectl rollout status deployment/resource-webhook -n gitlab-operator --timeout=120s

echo "Restarting gitlab-operator to pick up new run_id..."
kubectl rollout restart deployment/gitlab-operator -n gitlab-operator
kubectl rollout status deployment/gitlab-operator -n gitlab-operator --timeout=120s

echo
echo "Rotation complete. Current ConfigMap:"
kubectl get configmap experiment-config -n gitlab-operator -o yaml | grep -E '^  (condition|run_id|webhook_policy|notes):'
