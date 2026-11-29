#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
set -e

OPERATOR_POD=$(kubectl get pod -n gitlab-operator -l app=gitlab-operator -o jsonpath='{.items[0].metadata.name}')

case "${1:-view}" in
  view)
    echo "=== Job Observations CSV ==="
    kubectl exec -n gitlab-operator "$OPERATOR_POD" -- cat /data/job_observations.csv | column -t -s,
    ;;
  tail)
    echo "=== Tailing new entries (Ctrl+C to exit) ==="
    kubectl exec -n gitlab-operator "$OPERATOR_POD" -- tail -f /data/job_observations.csv
    ;;
  copy)
    echo "=== Copying CSV to local ==="
    kubectl cp "gitlab-operator/$OPERATOR_POD:/data/job_observations.csv" ./job_observations.csv
    echo "Saved to: ./job_observations.csv"
    ;;
  count)
    echo "=== Row count ==="
    kubectl exec -n gitlab-operator "$OPERATOR_POD" -- sh -c 'wc -l < /data/job_observations.csv'
    echo "(including header row)"
    ;;
  *)
    echo "Usage: $0 [view|tail|copy|count]"
    echo "  view  - Display CSV with column formatting (default)"
    echo "  tail  - Watch for new entries in real-time"
    echo "  copy  - Copy CSV to current directory"
    echo "  count - Show number of rows"
    exit 1
    ;;
esac
