# Admission Webhook

Kubernetes Mutating Admission Webhook that intercepts GitLab Runner pod
creation and patches CPU/memory requests and limits according to the active
allocation policy.

## Policies

| Condition | Policy | Rule |
|---|---|---|
| A | tag-based | fixed allocation per runner tag (production default) |
| B | heuristic (`heuristic.py`) | memory = `historical_p95_memory * 1.2`, CPU = `historical_mean_cpu` |
| C | RL (`rl.py`) | PPO model: state = historical p95 memory + mean CPU + job-identity embedding; log-scale action denormalisation; configurable memory headroom (`RL_MEMORY_HEADROOM`, default 1.2) |

Both B and C fall back to tag defaults when a job has no historical data
(cold start). The active policy is switched via the `experiment-config`
ConfigMap:

```bash
kubectl patch configmap experiment-config -n gitlab-operator \
  --type merge -p '{"data":{"condition":"C"}}'
```

## Files

- `server.py` - HTTPS server: parses AdmissionReview, queries historical stats, calls the active policy, returns the JSON patch, annotates the pod with the decision and per-request latency
- `data_service.py` - in-memory job statistics from the operator's CSV (p95/mean memory, mean CPU, mean duration, failure counts), refreshed periodically
- `heuristic.py`, `rl.py` - policies (see table above)
- `k8s.yaml`, `cloudbuild.yaml`, `Dockerfile` - deployment
- `scripts/` - TLS setup (`setup-certs.sh`), deploy, test helpers

## Deployment

```bash
./scripts/setup-certs.sh                      # TLS secret + CA bundle
gcloud builds submit --config=cloudbuild.yaml # build image via Cloud Build
./scripts/deploy.sh                           # envsubst CA_BUNDLE into k8s.yaml and apply
```

Deploy via `deploy.sh`, not `kubectl apply` directly: the
`MutatingWebhookConfiguration` needs `${CA_BUNDLE}` substituted, and applying
the raw manifest leaves it empty, which silently disables mutation
(`failurePolicy: Ignore`).

## RL model artefacts

`rl.py` loads three files from `/data/models/` (see `RL_MODEL_PATH`):
`ppo_final.zip`, `normalization.json` (feature stats + action scaling), and
`job_vocab.json`. They are produced by the training notebook's promote step
(`rl-model/notebooks/00_train_e2e.ipynb`), which re-saves the checkpoint
inside this image so library versions match at load time.

## Verifying

```bash
kubectl logs -n gitlab-operator -l app=resource-webhook --tail=50   # allocation decisions
kubectl get mutatingwebhookconfigurations resource-allocation-webhook -o yaml  # check caBundle non-empty
```

---

*Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.*
