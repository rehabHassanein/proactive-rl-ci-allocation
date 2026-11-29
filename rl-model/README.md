# rl-model

The offline RL pipeline: datasets, training/analysis notebooks, trained
checkpoints, and results.

## Layout

| Directory | Contents |
|---|---|
| `notebooks/` | All training and analysis notebooks; see the table in the repository root README. Start with `00_train_e2e.ipynb`. |
| `data/raw/` | One dataset snapshot per experiment run (`job_observations_012.csv` is the final, complete one). |
| `data/processed/` | Train/validation splits and feature metadata written by the training notebook. |
| `models/` | Trained checkpoints: `ppo_sweep_<run>/` (reward-weight sweeps S1-S6) and `ppo_e2e_<run>/` (promoted deployment artefacts: `ppo_final.zip`, `normalization.json`, `job_vocab.json`). |
| `results/` | Figures, comparison tables, and statistics produced by the notebooks. |

## Setup

```bash
pip install -r requirements.txt
jupyter lab notebooks/
```

Training a full sweep (6 configurations x 150k timesteps) takes roughly
30 minutes on a modern laptop CPU. The promote step at the end of
`00_train_e2e.ipynb` requires the webhook Docker image built locally
(`docker build -t webhook-local-test ../admission-webhook/`) so the
checkpoint is re-saved with the library versions the pod will load it with.

---

*Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.*
