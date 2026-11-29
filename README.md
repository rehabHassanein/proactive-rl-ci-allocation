# Proactive RL Resource Allocation for GitLab CI/CD on Kubernetes

Implementation artefact for the dissertation *"Proactive Reinforcement Learning
for Non-Interruptible CI/CD Resource Allocation in Kubernetes"*. It contains a
Kubernetes mutating admission webhook with three swappable allocation policies
(tag-based, heuristic, RL), a Kubernetes operator that collects post-execution
job observations, and the offline PPO training and analysis pipeline behind the
dissertation's Chapters 4-6.

## Quick orientation

| Directory | What it is |
|---|---|
| `admission-webhook/` | The policy router (tag / heuristic / RL) and historical-statistics service. Deployed to GKE. |
| `data-collection/` | The Kubernetes operator that joins pod spec + GitLab API + GCP metrics into `job_observations.csv`. |
| `rl-model/` | Everything RL: raw dataset snapshots, training/analysis notebooks, trained model checkpoints, results. **See below.** |
| `experiments/` | Scripts that trigger and rotate the controlled A/B/C pipeline experiments (`rotate_condition.sh`, `run_waves.sh`, `trigger_pipelines.py`). |
| `test-projects/projectB/` | The 23-job CI workload used for the controlled experiments. |
| `gke-runner-setup/` | Cluster and GitLab Runner bootstrap scripts. |

## The notebooks (start here)

All training, evaluation, and analysis run from Jupyter notebooks under
`rl-model/notebooks/`:

| Notebook | Purpose |
|---|---|
| `00_train_e2e.ipynb` | The end-to-end training pipeline: raw CSV -> past-only feature engineering -> condition-stratified split -> PPO reward-weight sweep -> cross-model evaluation -> promotion of the chosen model to deployment artefacts. |
| `00_train_e2e_*ModelProduced.ipynb` | Executed copies of the training notebook, one per deployed model (run_id 010, 010b, 011, 011b), preserved with outputs intact as the record of each model's training run. |
| `01_condition_comparison.ipynb` | Cross-condition comparison (duration, utilisation, allocation) of A/B/C across the experiment runs, configurable per dataset/run_id. |
| `02_dissertation_figures.ipynb` | Regenerates the dissertation's Figures 6-12 and every statistic reported in Chapter 5 (Shapiro-Wilk, Wilcoxon/paired t, bootstrap CIs, Bonferroni). |
| `03_grouping_strategies.ipynb` | The Secondary Q1 analysis: compares four job-grouping keys on cold-start coverage, dispersion, and a time-ordered prediction backtest. |
| `06_effect_sizes.ipynb` | Added after submission for the journal manuscript: matched-pairs rank-biserial correlation and Vargha–Delaney A12 for every pairwise comparison in `02_dissertation_figures.ipynb` (Supplementary Table S2). Writes `results/effect_sizes_*.csv`. |

```bash
cd rl-model
pip install -r requirements.txt
jupyter lab notebooks/
```

## Datasets

`rl-model/data/raw/` holds one snapshot per controlled-experiment run, named
for the run it preceded (a run's condition-C rows therefore appear in the
*next* snapshot):

- `job_observations_012.csv` is the final and most complete snapshot (14,259
  rows) containing all cohorts: development-period runs 001-009 and the
  controlled cohorts 010 (A/B/C), 010b, 010b2, and 012.
- Earlier snapshots (`_010`, `_010b`, `_010c`, `_011b`) are the exact inputs
  the corresponding executed training notebooks ran against.

## Models

`rl-model/models/` holds the trained checkpoints:

- `ppo_sweep_<run>/` - the reward-weight sweep (configurations S1-S6) behind
  each deployed model, with per-config `best_model.zip` and evaluation logs.
- `ppo_e2e*/` - the promoted deployment artefact sets: `ppo_final.zip`,
  `normalization.json` (feature stats + action scaling + chosen config), and
  `job_vocab.json`. These three files are what `admission-webhook/rl.py`
  loads at inference time.

Note the promoted checkpoint is re-saved inside the webhook's container image
(Section 4.2.7 of the dissertation) so that the stable-baselines3/torch
versions that write it match the versions that load it in the pod; a
checkpoint saved directly from a newer local environment fails to load.

## Deployment

Container images are built with Google Cloud Build (`cloudbuild.yaml` in
`admission-webhook/` and `data-collection/`) and deployed to GKE with the
`k8s.yaml` manifests. The active policy (A/B/C) and experiment run identifier
are switched via the `experiment-config` ConfigMap. Model artefacts are copied
to the cluster's persistent volume at `/data/models/`.

## Reproducibility notes

- PPO training is not bit-reproducible across machines/library versions even
  with a fixed seed; the executed notebook copies preserve the exact outputs
  each deployed model was selected from.
- Every statistic and figure in the dissertation's Chapter 5 regenerates from
  `02_dissertation_figures.ipynb` against `data/raw/job_observations_012.csv`.

---

*Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.*
