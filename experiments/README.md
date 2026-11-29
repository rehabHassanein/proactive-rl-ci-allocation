# experiments

Scripts that run the controlled A/B/C experiments.

- `rotate_condition.sh` - switches the active experiment condition: patches
  the `experiment-config` ConfigMap (condition A/B/C plus `experiment_run_id`)
  so the webhook changes policy and the operator tags new observations
  accordingly.
- `trigger_pipelines.py` - triggers N projectB pipelines via the GitLab API at
  a fixed interval and waits for completion.
- `run_waves.sh` - wraps `trigger_pipelines.py` to trigger pipelines in small
  waves, waiting for each wave to finish before the next, so the runner
  fleet's concurrency is never exceeded (avoids `runner_system_failure`
  queue-wait timeouts).

Typical batch:

```bash
./rotate_condition.sh C 012
GITLAB_TOKEN=xxx ./run_waves.sh measure-C-run012 10 35
```

---

*Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.*
