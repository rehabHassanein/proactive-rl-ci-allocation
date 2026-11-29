# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
"""
Heuristic Resource Allocation Policy

Implements the deterministic rules:
- Memory: historical_p95_memory × 1.2 (20% safety buffer)
- CPU: historical_mean_cpu
- Cold start: Falls back to runner tag defaults
"""

import logging
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# Resource bounds
MIN_CPU = 0.1  # cores
MAX_CPU = 8.0  # cores
MIN_MEMORY = 128 * 1024 * 1024  # 128Mi bytes
MAX_MEMORY = 24 * 1024 * 1024 * 1024  # 24Gi bytes

# Memory multiplier for safety buffer
MEMORY_MULTIPLIER = 1.2

# Runner tag defaults for cold start
# These match the GitLab Runner pod-level defaults
RUNNER_TAG_DEFAULTS = {
    'small': {'cpu': 0.5, 'memory': 512 * 1024 * 1024},  # 512Mi
    'medium': {'cpu': 1.0, 'memory': 1024 * 1024 * 1024},  # 1Gi
    'large': {'cpu': 2.0, 'memory': 2048 * 1024 * 1024},  # 2Gi
    'xlarge': {'cpu': 4.0, 'memory': 4096 * 1024 * 1024},  # 4Gi
    'default': {'cpu': 1.0, 'memory': 2 * 1024 * 1024 * 1024},  # 1 vCPU, 2Gi (matches runner config)
    'gitlab-org': {'cpu': 2.0, 'memory': 8 * 1024 * 1024 * 1024},  # 2 vCPU, 8Gi
}


class HeuristicPolicy:
    """Heuristic-based resource allocation policy"""
    
    def __init__(self):
        self.allocation_count = 0
        self.cold_start_count = 0
        self.heuristic_count = 0
    
    def allocate(
        self,
        job_metadata: Dict[str, str],
        historical_stats: Optional[Dict[str, float]],
    ) -> Optional[Tuple[float, int]]:
        """
        Allocate resources based on heuristic policy.
        
        Args:
            job_metadata: Dict with 'job_name', 'job_stage', 'project_path', 'runner_tags'
            historical_stats: Dict with 'p95_memory', 'mean_cpu', 'sample_count' or None
        
        Returns:
            Tuple of (cpu_cores, memory_bytes) or None if no historical data (cold start)
        """
        self.allocation_count += 1
        
        if historical_stats and historical_stats.get('sample_count', 0) > 0:
            # Heuristic allocation
            cpu, memory = self._allocate_heuristic(job_metadata, historical_stats)
            self.heuristic_count += 1
            logger.info(
                f"Heuristic allocation for {job_metadata.get('job_name')}: "
                f"CPU={cpu:.2f} cores, Memory={memory/1024/1024:.0f}Mi "
                f"(based on {historical_stats['sample_count']} samples)"
            )
            return cpu, memory
        else:
            # Cold start - no historical data, let GitLab's defaults apply
            self.cold_start_count += 1
            logger.info(
                f"Cold start for {job_metadata.get('job_name')}: "
                f"No historical data, allowing GitLab defaults"
            )
            return None
    
    def _allocate_heuristic(
        self,
        job_metadata: Dict[str, str],
        historical_stats: Dict[str, float],
    ) -> Tuple[float, int]:
        """
        Apply heuristic rules with failure-aware adjustments:
        - Base: Memory = p95 × 1.2, CPU = mean
        - If recent failures: Increase allocation progressively
        - If consecutive failures: More aggressive increase
        
        Failure multipliers:
        - 1 recent failure: 1.3x memory
        - 2 recent failures: 1.5x memory
        - 3+ recent failures or 2+ consecutive: 2.0x memory
        """
        # Base allocation
        p95_memory = historical_stats.get('p95_memory', 0)
        mean_cpu = historical_stats.get('mean_cpu', 0)
        
        # If no metrics available (all OOMKilled without metrics), fall back to runner defaults
        # Only override if BOTH are missing - don't erase good memory data just because CPU is 0
        if p95_memory == 0 and mean_cpu == 0:
            logger.warning("No metrics in history (likely all OOMKilled), using runner defaults as base")
            runner_tag = self._detect_runner_tag(job_metadata)
            defaults = RUNNER_TAG_DEFAULTS.get(runner_tag, RUNNER_TAG_DEFAULTS['default'])
            p95_memory = defaults['memory']
            mean_cpu = defaults['cpu']
        elif mean_cpu == 0:
            # Have memory data but no CPU - use default CPU
            runner_tag = self._detect_runner_tag(job_metadata)
            defaults = RUNNER_TAG_DEFAULTS.get(runner_tag, RUNNER_TAG_DEFAULTS['default'])
            mean_cpu = defaults['cpu']
            logger.debug(f"Using allocated memory {p95_memory/1024/1024:.0f}Mi with default CPU {mean_cpu}")
        elif p95_memory == 0:
            # Have CPU data but no memory - use default memory
            runner_tag = self._detect_runner_tag(job_metadata)
            defaults = RUNNER_TAG_DEFAULTS.get(runner_tag, RUNNER_TAG_DEFAULTS['default'])
            p95_memory = defaults['memory']
            logger.debug(f"Using default memory {p95_memory/1024/1024:.0f}Mi with measured CPU {mean_cpu}")
        
        # Check for failures
        sample_count = historical_stats.get('sample_count', 0)
        consecutive_failures = historical_stats.get('consecutive_failures', 0)
        successful_count = historical_stats.get('successful_count', 0)
        oom_count = historical_stats.get('oom_count', 0)
        recent_oom = historical_stats.get('recent_oom', 0)
        
        # Determine failure multiplier based on failure patterns
        failure_multiplier = 1.0
        failure_reason = None
        
        # OOMKilled is strongest signal - always increase aggressively
        if recent_oom > 0:
            failure_multiplier = 3.0
            failure_reason = f"{recent_oom} recent OOMKilled (total {oom_count})"
        # No successful runs ever - very aggressive scaling
        elif successful_count == 0 and sample_count > 0:
            failure_multiplier = 2.5
            failure_reason = f"NO successful runs (all {sample_count} failed)"
        # Consecutive failures - progressive scaling
        elif consecutive_failures >= 3:
            failure_multiplier = 2.0
            failure_reason = f"{consecutive_failures} consecutive failures"
        elif consecutive_failures == 2:
            failure_multiplier = 1.5
            failure_reason = f"{consecutive_failures} consecutive failures"
        elif consecutive_failures == 1:
            failure_multiplier = 1.3
            failure_reason = f"{consecutive_failures} consecutive failure"
        # If no consecutive failures, no multiplier (job succeeding intermittently)
        
        # Log the chosen multiplier once
        if failure_multiplier > 1.0:
            logger.warning(
                f"Failure-aware adjustment: {failure_multiplier}x multiplier due to {failure_reason}"
            )
        
        # Apply base multiplier and failure adjustment
        total_multiplier = MEMORY_MULTIPLIER * failure_multiplier
        allocated_memory = int(p95_memory * total_multiplier)
        
        # CPU allocation (use mean, failures typically don't affect CPU much)
        allocated_cpu = mean_cpu
        
        # Apply bounds
        allocated_cpu = max(MIN_CPU, min(MAX_CPU, allocated_cpu))
        allocated_memory = max(MIN_MEMORY, min(MAX_MEMORY, allocated_memory))
        
        logger.debug(
            f"Heuristic calculation: "
            f"p95_mem={p95_memory/1024/1024:.0f}Mi × {total_multiplier:.1f} → {allocated_memory/1024/1024:.0f}Mi, "
            f"mean_cpu={mean_cpu:.2f} → {allocated_cpu:.2f} "
            f"(success={successful_count}, consecutive_fail={consecutive_failures})"
        )
        
        return allocated_cpu, allocated_memory
    
    def _detect_runner_tag(self, job_metadata: Dict[str, str]) -> str:
        """Detect which runner tag to use from job metadata"""
        runner_tags = job_metadata.get('runner_tags', [])
        
        # Try to match runner tag to defaults
        for tag in runner_tags:
            tag_lower = tag.lower()
            if tag_lower in RUNNER_TAG_DEFAULTS:
                return tag_lower
        
        return 'default'
    
    def get_metrics(self) -> Dict[str, int]:
        """Return policy metrics"""
        return {
            'total_allocations': self.allocation_count,
            'heuristic_allocations': self.heuristic_count,
            'cold_start_allocations': self.cold_start_count,
            'heuristic_rate': (
                self.heuristic_count / self.allocation_count
                if self.allocation_count > 0 else 0
            ),
        }


def format_resources_for_k8s(cpu_cores: float, memory_bytes: int) -> Dict[str, str]:
    """
    Format CPU and memory for Kubernetes resource specs.
    
    Args:
        cpu_cores: CPU in cores (e.g., 1.5)
        memory_bytes: Memory in bytes
    
    Returns:
        Dict with 'cpu' and 'memory' formatted for K8s
    """
    # CPU: can be integer cores or millicores
    if cpu_cores >= 1.0:
        cpu_str = f"{int(cpu_cores)}" if cpu_cores.is_integer() else f"{cpu_cores:.2f}"
    else:
        # Use millicores for fractional cores
        cpu_str = f"{int(cpu_cores * 1000)}m"
    
    # Memory: convert to Mi or Gi
    # NOTE: Pod-level resources don't support decimal Gi values (K8s bug)
    # Use integer Gi or Mi to avoid corruption
    import math
    memory_mi = memory_bytes / (1024 * 1024)
    memory_mi_ceil = math.ceil(memory_mi)
    memory_str = f"{memory_mi_ceil}Mi"
    
    return {
        'cpu': cpu_str,
        'memory': memory_str,
    }
