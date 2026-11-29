# Data-Collection Operator

Kubernetes operator (`kopf`) that watches GitLab Runner job pods and appends
one observation per completed job to `/data/job_observations.csv` on the
shared persistent volume.

## Data sources per observation

1. **Pod environment**: `CI_JOB_ID`, `CI_PROJECT_PATH`, `CI_JOB_NAME`, `CI_JOB_STAGE`, runner tag
2. **Pod spec**: resource requests/limits, termination reason
3. **GitLab API**: duration, final job state, failure reason (with retry back-off)
4. **GCP Cloud Monitoring**: memory/CPU sampled at 25/50/75/100% of job duration, plus peak memory and mean CPU
5. **Webhook annotations**: active policy and per-request latency (`webhook_policy`, `webhook_policy_ms`, `webhook_historical_query_ms`)
6. **experiment-config ConfigMap**: `experiment_condition` (A/B/C) and `experiment_run_id` tags

The CSV has 29 columns (full schema in the dissertation, Appendix D). The
operator performs in-place header migration when columns are added.

## Setup

```bash
# GitLab token (kept out of k8s.yaml so re-applies don't overwrite it)
kubectl create secret generic gitlab-credentials \
  --from-literal=token="$GITLAB_TOKEN" -n gitlab-operator

./setup-iam.sh                                 # Workload Identity + monitoring.viewer
gcloud builds submit --config=cloudbuild.yaml  # build image
kubectl apply -f k8s.yaml
```

## Files

- `operator.py` - the operator
- `k8s.yaml`, `cloudbuild.yaml`, `Dockerfile` - deployment
- `experiment-config.yaml` - the condition/run_id ConfigMap
- `setup-iam.sh` - GCP IAM for Cloud Monitoring
- `scripts/view-data.sh` - CSV inspection helper

---

*Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.*
