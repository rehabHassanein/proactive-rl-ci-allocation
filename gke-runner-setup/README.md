# GKE Cluster and GitLab Runner Setup

Bootstrap scripts for the GKE cluster and the GitLab Runners the experiments
run on.

## Files

- `setup-gke-cluster.sh` - creates the GKE cluster (`gitlab-ci-research-cluster`, `us-central1-a`, autoscaling node pool)
- `add-large-nodepool.sh` - adds the larger node pool used for heavyweight jobs
- `deploy-runners.sh`, `gitlab-runner-config.yaml` - deploys the runner fleet (xsmall/small/medium/large tiers plus project-specific runners) into the `gitlab-runner` namespace
- `verify-setup.sh`, `quick-test.sh` - post-deploy checks
- `cleanup.sh` - tears everything down

## Deployment

```bash
./setup-gke-cluster.sh
./deploy-runners.sh
./verify-setup.sh
```

Runner registration tokens are supplied via environment variables at deploy
time; see `deploy-runners.sh`.

## Notes

- The `gitlab-runner` namespace carries the `webhook: enabled` label required
  by the admission webhook's `namespaceSelector`; it is set in
  `gitlab-runner-config.yaml` so a re-apply never strips it.
- The global `concurrent` setting and per-runner `request_concurrency` were
  raised during the project to avoid queue-wait timeouts
  (`runner_system_failure`) when many pipelines are triggered at once; the
  values in `gitlab-runner-config.yaml` reflect the corrected configuration.

---

*Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.*
