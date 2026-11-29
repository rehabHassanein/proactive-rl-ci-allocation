# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
"""
Historical Data Service

Queries historical job execution data from Phase 1.2 CSV
and computes statistics for resource allocation.
"""

import csv
import logging
import os
from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Optional
import statistics

logger = logging.getLogger(__name__)

# Job identifier strategy
JOB_IDENTIFIER_STRATEGY = os.getenv('JOB_IDENTIFIER_STRATEGY', 'full_path')

# Minimum samples required for heuristic allocation
MIN_SAMPLES = int(os.getenv('MIN_SAMPLES', '3'))


class HistoricalDataService:
    """Service for querying historical job execution data"""
    
    def __init__(self, csv_path: str = '/data/job_observations.csv'):
        self.csv_path = csv_path
        self.data_cache: Dict[str, Dict[str, float]] = {}
        self.last_refresh = None
        self.cache_ttl_seconds = 5  # Refresh every 5 seconds (short TTL for OOMKilled progressive growth)
        
        logger.info(f"Initialized HistoricalDataService with CSV: {csv_path}")
        logger.info(f"Job identifier strategy: {JOB_IDENTIFIER_STRATEGY}")
        logger.info(f"Minimum samples required: {MIN_SAMPLES}")
    
    def get_stats(self, job_metadata: Dict[str, str]) -> Optional[Dict[str, float]]:
        """
        Get historical statistics for a job.
        
        Args:
            job_metadata: Dict with 'job_name', 'job_stage', 'project_path'
        
        Returns:
            Dict with 'p95_memory', 'mean_cpu', 'sample_count' or None
        """
        # Refresh cache if needed
        self._refresh_cache_if_needed()
        
        # Generate job identifier
        job_id = self._generate_job_identifier(job_metadata)
        
        # Query cache
        stats = self.data_cache.get(job_id)
        
        if stats:
            logger.debug(
                f"Cache hit for job_id='{job_id}': "
                f"p95_mem={stats['p95_memory']/1024/1024:.0f}Mi, "
                f"mean_cpu={stats['mean_cpu']:.2f}, "
                f"samples={stats['sample_count']}"
            )
        else:
            logger.debug(f"Cache miss for job_id='{job_id}'")
        
        return stats
    
    def _generate_job_identifier(self, job_metadata: Dict[str, str]) -> str:
        """
        Generate job identifier based on configured strategy.
        
        Strategies:
        - 'full_path': {project_path}/{job_name}
        - 'stage_path': {project_path}/{job_stage}
        - 'job_name': {job_name}
        """
        project_path = job_metadata.get('project_path', 'unknown')
        job_name = job_metadata.get('job_name', 'unknown')
        job_stage = job_metadata.get('job_stage', 'unknown')
        
        if JOB_IDENTIFIER_STRATEGY == 'full_path':
            return f"{project_path}/{job_name}"
        elif JOB_IDENTIFIER_STRATEGY == 'stage_path':
            return f"{project_path}/{job_stage}"
        elif JOB_IDENTIFIER_STRATEGY == 'job_name':
            return job_name
        else:
            logger.warning(f"Unknown strategy '{JOB_IDENTIFIER_STRATEGY}', using full_path")
            return f"{project_path}/{job_name}"
    
    def _refresh_cache_if_needed(self):
        """Refresh data cache if TTL expired"""
        now = datetime.now()
        
        if self.last_refresh is None:
            # First load
            self._load_data()
            self.last_refresh = now
        elif (now - self.last_refresh).total_seconds() > self.cache_ttl_seconds:
            # Cache expired
            logger.info("Cache TTL expired, refreshing data")
            self._load_data()
            self.last_refresh = now
    
    def _load_data(self):
        """Load and process CSV data"""
        if not os.path.exists(self.csv_path):
            logger.warning(f"CSV file not found: {self.csv_path}")
            self.data_cache = {}
            return
        
        try:
            # Group observations by job identifier
            job_observations = defaultdict(list)
            
            with open(self.csv_path, 'r') as f:
                reader = csv.DictReader(f, delimiter=',', skipinitialspace=True)
                
                for row in reader:
                    # Skip rows without complete data
                    if not self._is_valid_observation(row):
                        continue
                    
                    # Generate job identifier
                    job_metadata = {
                        'project_path': row.get('project_path', ''),
                        'job_name': row.get('job_name', ''),
                        'job_stage': row.get('job_stage', ''),
                    }
                    job_id = self._generate_job_identifier(job_metadata)
                    
                    # Extract metrics and job state
                    memory_peak = self._parse_float(row.get('memory_peak'))
                    cpu_mean = self._parse_float(row.get('cpu_mean'))
                    duration = self._parse_float(row.get('duration_seconds'))
                    allocated_memory = self._parse_float(row.get('allocated_memory_bytes'))
                    job_state = row.get('job_state', '').strip().lower()
                    failure_reason = row.get('job_failure_reason', '').strip()
                    termination_reason = row.get('termination_reason', '').strip()
                    
                    # OOMKilled jobs are tracked even without metrics
                    if termination_reason == 'OOMKilled':
                        # Use actual peak if available, otherwise use allocated memory
                        oom_memory = memory_peak if memory_peak else allocated_memory
                        job_observations[job_id].append({
                            'memory_peak': oom_memory,
                            'cpu_mean': cpu_mean,
                            'duration': duration,
                            'job_state': 'failed',
                            'failure_reason': failure_reason,
                            'termination_reason': termination_reason,
                        })
                    elif memory_peak and cpu_mean:
                        job_observations[job_id].append({
                            'memory_peak': memory_peak,
                            'cpu_mean': cpu_mean,
                            'duration': duration,
                            'job_state': job_state,
                            'failure_reason': failure_reason,
                            'termination_reason': termination_reason,
                        })
            
            # Compute statistics for each job
            new_cache = {}
            for job_id, observations in job_observations.items():
                if len(observations) >= MIN_SAMPLES:
                    stats = self._compute_stats(job_id, observations)
                    new_cache[job_id] = stats
            
            self.data_cache = new_cache
            logger.info(
                f"Loaded {len(new_cache)} job identifiers with "
                f"{sum(s['sample_count'] for s in new_cache.values())} total observations"
            )
            
        except Exception as e:
            logger.error(f"Error loading CSV data: {e}", exc_info=True)
            self.data_cache = {}
    
    def _is_valid_observation(self, row: Dict[str, str]) -> bool:
        """Check if observation has required fields"""
        # Minimum required: job identity and state
        basic_fields = ['job_name', 'project_path', 'job_state']
        if not all(row.get(field) and row.get(field).strip() for field in basic_fields):
            return False
        
        # OOMKilled jobs are valid even without metrics (strong failure signal)
        termination_reason = row.get('termination_reason', '').strip()
        if termination_reason == 'OOMKilled':
            return True
        
        # Other jobs need metrics
        metric_fields = ['memory_peak', 'cpu_mean']
        return all(row.get(field) and row.get(field).strip() for field in metric_fields)
    
    def _parse_float(self, value: str) -> Optional[float]:
        """Parse float value from CSV"""
        if not value or not value.strip():
            return None
        try:
            return float(value.strip())
        except ValueError:
            return None
    
    def _compute_stats(self, job_id: str, observations: List[Dict[str, float]]) -> Dict[str, float]:
        """
        Compute statistics from observations.
        
        Strategy for handling failures:
        1. Use only successful jobs for baseline stats
        2. Track recent failure count to adjust allocation upward
        3. Track consecutive failures for progressive increase
        
        Returns:
            Dict with 'p95_memory', 'mean_cpu', 'sample_count', 'recent_failures', 'consecutive_failures'
        """
        # Separate successful and failed observations
        successful_obs = [obs for obs in observations if obs.get('job_state') == 'success']
        failed_obs = [obs for obs in observations if obs.get('job_state') not in ['success', 'canceled']]
        
        logger.debug(f"Observations: {len(observations)} total, {len(successful_obs)} successful, {len(failed_obs)} failed")
        
        # Get last N observations to check recent failures
        recent_window = 5
        recent_obs = observations[-recent_window:] if len(observations) > recent_window else observations
        recent_failures = sum(1 for obs in recent_obs if obs.get('job_state') not in ['success', 'canceled'])
        
        # Count consecutive failures from most recent
        consecutive_failures = 0
        for obs in reversed(observations):
            if obs.get('job_state') not in ['success', 'canceled']:
                consecutive_failures += 1
            else:
                break
        
        # Separate observations with metrics from OOMKilled (no metrics)
        obs_with_metrics = [obs for obs in observations if obs.get('memory_peak') is not None]
        
        # If we have successful jobs, use them for baseline
        if successful_obs:
            memory_values = [obs['memory_peak'] for obs in successful_obs if obs.get('memory_peak')]
            cpu_values = [obs['cpu_mean'] for obs in successful_obs if obs.get('cpu_mean')]
            
            logger.debug(f"[{job_id}] Using {len(successful_obs)} successful observations. Memory values: {[f'{v/(1024**2):.0f}Mi' for v in memory_values]}")
            p95_memory = self._percentile(memory_values, 95) if memory_values else 0
            mean_cpu = statistics.mean(cpu_values) if cpu_values else 0
        else:
            # No successful jobs - use observations with metrics
            logger.debug(f"[{job_id}] No successful jobs in history, using all {len(obs_with_metrics)} observations")
            memory_values = [obs['memory_peak'] for obs in obs_with_metrics if obs.get('memory_peak')]
            cpu_values = [obs['cpu_mean'] for obs in obs_with_metrics if obs.get('cpu_mean')]
            
            logger.debug(f"[{job_id}] All {len(obs_with_metrics)} observations failed. Memory values: {[f'{v/(1024**2):.0f}Mi' for v in memory_values]}")
            # Use max instead of p95 since all failed
            p95_memory = max(memory_values) if memory_values else 0
            mean_cpu = max(cpu_values) if cpu_values else 0
            logger.debug(f"[{job_id}] Calculated max memory: {p95_memory/(1024**2):.0f}Mi from {len(memory_values)} samples")
        
        # Check for OOMKilled in recent observations (strong signal for memory increase)
        # BUT: if the most recent run succeeded, don't apply OOM multiplier
        oom_count = sum(1 for obs in observations if obs.get('termination_reason') == 'OOMKilled')
        
        # Only count recent OOM if we haven't had a success since
        if observations and observations[-1].get('job_state') == 'success':
            # Most recent run succeeded - clear recent OOM signal
            recent_oom = 0
        else:
            # Still failing or most recent not success - count OOM in recent window
            recent_oom = sum(1 for obs in recent_obs if obs.get('termination_reason') == 'OOMKilled')
        
        duration_values = [obs['duration'] for obs in observations if obs.get('duration')]
        all_memory_values = [obs['memory_peak'] for obs in observations if obs.get('memory_peak')]

        stats = {
            'p95_memory': p95_memory,
            'mean_cpu': mean_cpu,
            'mean_duration': statistics.mean(duration_values) if duration_values else 0,
            'mean_memory_peak': statistics.mean(all_memory_values) if all_memory_values else 0,
            'sample_count': len(observations),
            'successful_count': len(successful_obs),
            'failed_count': len(failed_obs),
            'recent_failures': recent_failures,
            'consecutive_failures': consecutive_failures,
            'oom_count': oom_count,
            'recent_oom': recent_oom,
        }
        
        logger.debug(
            f"Computed stats: p95_mem={p95_memory/1024/1024:.0f}Mi, mean_cpu={mean_cpu:.2f}, "
            f"samples={len(observations)}, success={len(successful_obs)}, failed={len(failed_obs)}, "
            f"oom={oom_count}"
        )
        
        return stats
    
    def _percentile(self, values: List[float], percentile: float) -> float:
        """Calculate percentile of values"""
        if not values:
            return 0.0
        
        sorted_values = sorted(values)
        k = (len(sorted_values) - 1) * (percentile / 100.0)
        f = int(k)
        c = f + 1
        
        if c >= len(sorted_values):
            return sorted_values[-1]
        
        # Linear interpolation
        d0 = sorted_values[f] * (c - k)
        d1 = sorted_values[c] * (k - f)
        return d0 + d1
    
    def get_cache_stats(self) -> Dict[str, int]:
        """Return cache statistics"""
        return {
            'cached_jobs': len(self.data_cache),
            'total_observations': sum(s['sample_count'] for s in self.data_cache.values()),
            'cache_age_seconds': (
                (datetime.now() - self.last_refresh).total_seconds()
                if self.last_refresh else -1
            ),
        }
