# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
"""
RL-Based Resource Allocation Policy

Loads the PPO model trained by rl-model/notebooks/00_train_e2e.ipynb.
The model outputs actions in [-1, 1]; they are mapped to physical CPU/memory
units on a log scale using the action_scaling block in normalization.json.
"""

import json
import logging
import os
import re
import sys
from typing import Dict, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
from gymnasium import spaces
from stable_baselines3 import PPO
from stable_baselines3.common.torch_layers import BaseFeaturesExtractor

logger = logging.getLogger(__name__)

UNKNOWN_INDEX = 0

# Post-inference memory headroom, mirroring the heuristic baseline (p95 * 1.2).
MEMORY_HEADROOM = float(os.getenv('RL_MEMORY_HEADROOM', '1'))


def normalize_job_name(name) -> str:
    """Strip trailing -N digits (rspec-unit-3 -> rspec-unit)."""
    if name is None or (isinstance(name, float) and name != name):
        return "unknown"
    s = str(name)
    return re.sub(r"-\d+$", "", s) if s else "unknown"


class JobVocab:
    """Maps normalised job names to embedding indices; index 0 is <unknown>."""

    def __init__(self, name_to_index: Dict[str, int]):
        self.name_to_index = dict(name_to_index)

    @property
    def size(self) -> int:
        return len(self.name_to_index)

    def index_of(self, name) -> int:
        return self.name_to_index.get(normalize_job_name(name), UNKNOWN_INDEX)

    @classmethod
    def load(cls, path: str) -> "JobVocab":
        with open(path, "r") as f:
            return cls(json.load(f)["name_to_index"])


class JobEmbeddingExtractor(BaseFeaturesExtractor):
    """Embeds the job index (last observation element) and concatenates it with the continuous features."""

    def __init__(self, observation_space: spaces.Box, vocab_size: int, embedding_dim: int = 8):
        n_continuous = int(observation_space.shape[0]) - 1
        super().__init__(observation_space, features_dim=n_continuous + embedding_dim)
        self.n_continuous = n_continuous
        self.vocab_size = vocab_size
        self.embedding = nn.Embedding(vocab_size, embedding_dim)

    def forward(self, observations: torch.Tensor) -> torch.Tensor:
        continuous = observations[:, : self.n_continuous]
        job_index = observations[:, self.n_continuous].long().clamp(0, self.vocab_size - 1)
        return torch.cat([continuous, self.embedding(job_index)], dim=1)


# Checkpoints trained in the notebook pickle this class as __main__.JobEmbeddingExtractor.
setattr(sys.modules['__main__'], 'JobEmbeddingExtractor', JobEmbeddingExtractor)


class RLPolicy:

    def __init__(self, model_path: str):
        self.model = PPO.load(model_path)
        self.allocation_count = 0
        self.cold_start_count = 0
        self.rl_count = 0

        with open(model_path.replace('ppo_final.zip', 'normalization.json')) as f:
            stats = json.load(f)
        self.feature_cols = stats['continuous_cols']
        self.feature_mean = np.array(stats['feature_mean'], dtype=np.float32)
        self.feature_std = np.array(stats['feature_std'], dtype=np.float32)
        scaling = stats['action_scaling']
        self.cpu_range = scaling['cpu_range']
        self.memory_gi_range = scaling['memory_gi_range']

        self.vocab = JobVocab.load(model_path.replace('ppo_final.zip', 'job_vocab.json'))

        logger.info(
            f"Loaded PPO model from {model_path}: {len(self.feature_cols)} features, "
            f"vocab={self.vocab.size}, cpu_range={self.cpu_range}, memory_gi_range={self.memory_gi_range}"
        )

    def allocate(
        self,
        job_metadata: Dict[str, str],
        historical_stats: Optional[Dict[str, float]],
    ) -> Optional[Tuple[float, int]]:
        self.allocation_count += 1

        if not historical_stats or historical_stats.get('sample_count', 0) == 0:
            self.cold_start_count += 1
            logger.info(
                f"Cold start for {job_metadata.get('job_name')}: "
                f"No historical data, allowing GitLab defaults"
            )
            return None

        cpu, memory = self._allocate_rl(job_metadata, historical_stats)
        self.rl_count += 1
        logger.info(
            f"RL allocation for {job_metadata.get('job_name')}: "
            f"CPU={cpu:.2f} cores, Memory={memory/1024/1024:.0f}Mi "
            f"(based on {historical_stats['sample_count']} samples)"
        )
        return cpu, memory

    def _denorm(self, x: float, lo: float, hi: float) -> float:
        """Map [-1, 1] to [lo, hi] on a log scale, matching CIJobEnv.denormalize_action."""
        t = (float(np.clip(x, -1.0, 1.0)) + 1.0) / 2.0
        return float(np.exp(np.log(lo) + t * (np.log(hi) - np.log(lo))))

    def _allocate_rl(
        self,
        job_metadata: Dict[str, str],
        historical_stats: Dict[str, float],
    ) -> Tuple[float, int]:
        features = self._construct_features(historical_stats)
        normalized = (features - self.feature_mean) / self.feature_std
        job_index = float(self.vocab.index_of(job_metadata.get('job_name')))
        observation = np.concatenate([normalized, [job_index]]).astype(np.float32)

        action, _ = self.model.predict(observation, deterministic=True)

        cpu_cores = self._denorm(action[0], *self.cpu_range)
        raw_memory_gi = self._denorm(action[1], *self.memory_gi_range)
        memory_gi = min(raw_memory_gi * MEMORY_HEADROOM, self.memory_gi_range[1])
        memory_bytes = int(memory_gi * 1024 ** 3)

        logger.debug(
            f"RL prediction: CPU={cpu_cores:.3f}, Memory={raw_memory_gi:.2f}Gi "
            f"x{MEMORY_HEADROOM} headroom -> {memory_gi:.2f}Gi"
        )

        return cpu_cores, memory_bytes

    def _construct_features(self, historical_stats: Dict[str, float]) -> np.ndarray:
        sample_count = historical_stats.get('sample_count', 0)
        oom_count = historical_stats.get('oom_count', 0)
        successful_count = historical_stats.get('successful_count', 0)

        feature_map = {
            'historical_run_count': sample_count,
            'historical_mean_duration': historical_stats.get('mean_duration', 0.0),
            'historical_p95_memory': historical_stats.get('p95_memory', 0.0),
            'historical_mean_memory_peak': historical_stats.get('mean_memory_peak', 0.0),
            'historical_mean_cpu': historical_stats.get('mean_cpu', 0.0),
            'historical_oomkill_rate': oom_count / sample_count if sample_count > 0 else 0.0,
            'historical_success_rate': successful_count / sample_count if sample_count > 0 else 1.0,
        }

        missing = [c for c in self.feature_cols if c not in feature_map]
        if missing:
            logger.warning(f"Features not provided by stats, defaulting to 0: {missing}")

        return np.array([feature_map.get(c, 0.0) for c in self.feature_cols], dtype=np.float32)

    def get_metrics(self) -> Dict[str, int]:
        return {
            'total_allocations': self.allocation_count,
            'rl_allocations': self.rl_count,
            'cold_start_allocations': self.cold_start_count,
            'rl_rate': (
                self.rl_count / self.allocation_count
                if self.allocation_count > 0 else 0
            ),
        }
