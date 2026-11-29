#!/usr/bin/env python3
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
import kopf
import kubernetes
import os
import csv
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, Optional, List
import requests
from pathlib import Path
from google.cloud import monitoring_v3
from google.protobuf import timestamp_pb2

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
CSV_FILE = DATA_DIR / "job_observations.csv"

GITLAB_API_URL = os.getenv("GITLAB_API_URL", "https://gitlab.com/api/v4")
GITLAB_TOKEN = os.getenv("GITLAB_TOKEN", "")
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "rhassanein-4f056fd9")

monitoring_client = monitoring_v3.MetricServiceClient()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


CSV_HEADERS = [
    "job_id",
    "project_path",
    "job_name",
    "job_stage",
    "requested_runner_tag",
    "requested_cpu_cores",
    "requested_memory_bytes",
    "allocated_cpu_cores",
    "allocated_memory_bytes",
    "duration_seconds",
    "job_state",
    "termination_reason",
    "job_failure_reason",
    "memory_peak",
    "cpu_mean",
    "memory_25pct",
    "memory_50pct",
    "memory_75pct",
    "memory_100pct",
    "cpu_25pct",
    "cpu_50pct",
    "cpu_75pct",
    "cpu_100pct",
    "timestamp",
    "experiment_condition",  # NEW: A, B, or C
    "experiment_run_id",     # NEW: Run identifier
    # Webhook inference latency (annotations set by the admission webhook).
    # policy_ms: time spent inside policy.allocate() - pure inference cost.
    # historical_query_ms: time spent looking up historical stats from the CSV.
    # webhook_policy: which policy produced the allocation (tag-based|heuristic|rl).
    "webhook_policy_ms",
    "webhook_historical_query_ms",
    "webhook_policy",
]

# Experiment configuration - read from ConfigMap file
CONFIG_FILE = Path("/config/condition")
RUN_ID_FILE = Path("/config/run_id")

def get_experiment_condition():
    """Read current experiment condition from ConfigMap."""
    try:
        if CONFIG_FILE.exists():
            return CONFIG_FILE.read_text().strip()
    except Exception as e:
        logger.warning(f"Could not read experiment condition: {e}")
    return "UNKNOWN"

def get_experiment_run_id():
    """Read current experiment run ID from ConfigMap."""
    try:
        if RUN_ID_FILE.exists():
            return RUN_ID_FILE.read_text().strip()
    except Exception as e:
        logger.warning(f"Could not read experiment run_id: {e}")
    return "000"


def init_csv():
    """Create the CSV with the current headers, or migrate it in place.

    Migration is needed when CSV_HEADERS grows over time (e.g. new columns
    added for webhook latency). The header row is the only line we need to
    rewrite - existing observations keep their original (shorter) row width
    and the missing trailing fields read as empty strings, which is fine
    for downstream analysis.
    """
    if not CSV_FILE.exists():
        with open(CSV_FILE, 'w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
            writer.writeheader()
        logger.info(f"Initialized CSV file: {CSV_FILE}")
        return

    try:
        with open(CSV_FILE, 'r', newline='') as f:
            reader = csv.reader(f)
            existing_header = next(reader, [])
    except Exception as e:
        logger.error(f"Could not read CSV header for migration check: {e}")
        return

    if existing_header == CSV_HEADERS:
        return

    missing = [h for h in CSV_HEADERS if h not in existing_header]
    extra = [h for h in existing_header if h not in CSV_HEADERS]
    logger.info(
        f"CSV schema drift detected (missing in file: {missing}, extra in file: {extra}). "
        f"Rewriting header to current CSV_HEADERS."
    )

    # Read entire file, rewrite with new header. Safe because the operator
    # is single-writer and this runs once at startup.
    with open(CSV_FILE, 'r', newline='') as f:
        body_lines = f.readlines()[1:]  # skip the old header
    with open(CSV_FILE, 'w', newline='') as f:
        f.write(','.join(CSV_HEADERS) + '\n')
        f.writelines(body_lines)
    logger.info(f"CSV migrated: header now has {len(CSV_HEADERS)} columns")


WATCH_NAMESPACE = os.getenv("WATCH_NAMESPACE", "gitlab-runner")

@kopf.on.startup()
def configure(settings: kopf.OperatorSettings, **_):
    settings.posting.level = logging.INFO
    settings.watching.server_timeout = 600
    init_csv()
    logger.info(f"Operator started - monitoring namespace: {WATCH_NAMESPACE}")


def extract_job_env(pod: Dict) -> Optional[Dict]:
    try:
        containers = pod.get("spec", {}).get("containers", [])
        build_container = next((c for c in containers if c["name"] == "build"), None)
        
        if not build_container:
            return None
        
        env_vars = {e["name"]: e.get("value", "") for e in build_container.get("env", [])}
        
        job_id = env_vars.get("CI_JOB_ID")
        if not job_id:
            return None
        
        return {
            "job_id": job_id,
            "project_path": env_vars.get("CI_PROJECT_PATH", ""),
            "job_name": env_vars.get("CI_JOB_NAME", ""),
            "job_stage": env_vars.get("CI_JOB_STAGE", ""),
            "requested_runner_tag": env_vars.get("CI_RUNNER_TAGS", ""),
        }
    except Exception as e:
        logger.error(f"Error extracting job env: {e}")
        return None


def extract_resource_specs(pod: Dict) -> Dict:
    """Extract allocated resources - prefer pod-level, fallback to container-level"""
    try:
        spec = pod.get("spec", {})
        
        # Try pod-level resources first (webhook sets these)
        pod_resources = spec.get("resources", {})
        if pod_resources:
            requests = pod_resources.get("requests", {})
            limits = pod_resources.get("limits", {})
            
            return {
                "requested_cpu_cores": parse_cpu(requests.get("cpu", "0")),
                "requested_memory_bytes": parse_memory(requests.get("memory", "0")),
                "allocated_cpu_cores": parse_cpu(limits.get("cpu", "0")),
                "allocated_memory_bytes": parse_memory(limits.get("memory", "0")),
            }
        
        # Fallback to build container resources
        containers = spec.get("containers", [])
        build_container = next((c for c in containers if c["name"] == "build"), None)
        
        if not build_container:
            return {}
        
        resources = build_container.get("resources", {})
        requests = resources.get("requests", {})
        limits = resources.get("limits", {})
        
        return {
            "requested_cpu_cores": parse_cpu(requests.get("cpu", "0")),
            "requested_memory_bytes": parse_memory(requests.get("memory", "0")),
            "allocated_cpu_cores": parse_cpu(limits.get("cpu", "0")),
            "allocated_memory_bytes": parse_memory(limits.get("memory", "0")),
        }
    except Exception as e:
        logger.error(f"Error extracting resource specs: {e}")
        return {}


def parse_cpu(cpu_str: str) -> float:
    if not cpu_str:
        return 0.0
    cpu_str = str(cpu_str)
    if cpu_str.endswith("m"):
        return float(cpu_str[:-1]) / 1000
    return float(cpu_str)


def parse_memory(mem_str: str) -> int:
    if not mem_str:
        return 0
    mem_str = str(mem_str)
    
    units = {
        "Ki": 1024,
        "Mi": 1024**2,
        "Gi": 1024**3,
        "Ti": 1024**4,
        "K": 1000,
        "M": 1000**2,
        "G": 1000**3,
        "T": 1000**4,
    }
    
    for suffix, multiplier in units.items():
        if mem_str.endswith(suffix):
            return int(float(mem_str[:-len(suffix)]) * multiplier)
    
    return int(mem_str)


def fetch_gitlab_job_data(job_id: str, project_path: str) -> Dict:
    """
    Fetch job data from GitLab API with retries to get final job state.
    
    GitLab may report 'running' immediately after pod deletion, so we retry
    with exponential backoff to get the final state (success/failed).
    """
    if not GITLAB_TOKEN or not project_path:
        logger.warning(f"Missing GitLab token or project path for job {job_id}")
        return {}
    
    try:
        import time
        from urllib.parse import quote
        project_encoded = quote(project_path, safe='')
        url = f"{GITLAB_API_URL}/projects/{project_encoded}/jobs/{job_id}"
        headers = {"PRIVATE-TOKEN": GITLAB_TOKEN}
        
        # Retry up to 3 times with increasing delays to get final job state
        max_retries = 3
        retry_delays = [2, 5, 10]  # seconds
        
        for attempt in range(max_retries):
            response = requests.get(url, headers=headers, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            status = data.get("status", "unknown")
            
            # If status is terminal (success/failed), we're done
            if status in ["success", "failed", "canceled", "skipped"]:
                logger.info(f"Job {job_id} final state: {status} (attempt {attempt + 1})")
                return {
                    "duration_seconds": data.get("duration", 0),
                    "job_state": status,
                    "job_failure_reason": data.get("failure_reason", ""),
                }
            
            # If still running/pending and we have retries left, wait and retry
            if attempt < max_retries - 1:
                logger.info(f"Job {job_id} still in '{status}' state, retrying in {retry_delays[attempt]}s...")
                time.sleep(retry_delays[attempt])
            else:
                # Last attempt, return whatever we have
                logger.warning(f"Job {job_id} still in '{status}' state after {max_retries} attempts")
                return {
                    "duration_seconds": data.get("duration", 0),
                    "job_state": status,
                    "job_failure_reason": data.get("failure_reason", ""),
                }
        
    except Exception as e:
        logger.error(f"Error fetching GitLab job data for {job_id}: {e}")
        return {}


def fetch_gcp_metrics(pod_name: str, namespace: str, start_time: datetime, duration_seconds: float) -> Dict:
    """
    Fetch CPU and memory metrics from GCP Cloud Monitoring at specific percentiles.
    
    Args:
        pod_name: Name of the pod
        namespace: Kubernetes namespace
        start_time: Job start timestamp
        duration_seconds: Total job duration
    
    Returns:
        Dict with memory_peak, cpu_mean, and temporal samples
    """
    try:
        project_name = f"projects/{GCP_PROJECT_ID}"
        
        if start_time.tzinfo is not None:
            start_time = start_time.replace(tzinfo=None)
        
        end_time = start_time + timedelta(seconds=duration_seconds)
        
        query_start = start_time - timedelta(minutes=2)
        query_end = end_time + timedelta(minutes=2)
        
        percentile_times = {
            '25pct': start_time + timedelta(seconds=duration_seconds * 0.25),
            '50pct': start_time + timedelta(seconds=duration_seconds * 0.50),
            '75pct': start_time + timedelta(seconds=duration_seconds * 0.75),
            '100pct': end_time
        }
        
        results = {}
        
        # Query all containers in the pod (not just "build")
        # This matches pod-level resource allocation
        memory_filter = (
            f'metric.type="kubernetes.io/container/memory/used_bytes" '
            f'AND resource.type="k8s_container" '
            f'AND resource.labels.pod_name="{pod_name}"'
        )
        
        cpu_filter = (
            f'metric.type="kubernetes.io/container/cpu/core_usage_time" '
            f'AND resource.type="k8s_container" '
            f'AND resource.labels.pod_name="{pod_name}"'
        )
        
        interval = monitoring_v3.TimeInterval(
            {
                "start_time": {"seconds": int(query_start.timestamp())},
                "end_time": {"seconds": int(query_end.timestamp())},
            }
        )
        
        logger.info(f"Querying GCP metrics from {query_start} to {query_end} (job ran {start_time} to {end_time})")
        
        memory_values = []
        cpu_values = []
        
        # Collect memory metrics from all containers, then aggregate by timestamp
        memory_by_container = {}  # container_name -> [(timestamp, value), ...]
        
        try:
            memory_results = monitoring_client.list_time_series(
                request={
                    "name": project_name,
                    "filter": memory_filter,
                    "interval": interval,
                    "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
                }
            )
            
            for series in memory_results:
                container_name = series.resource.labels.get('container_name', 'unknown')
                if container_name not in memory_by_container:
                    memory_by_container[container_name] = []
                
                for point in series.points:
                    ts = point.interval.end_time
                    timestamp = datetime.utcfromtimestamp(ts.timestamp())
                    value = point.value.int64_value
                    memory_by_container[container_name].append((timestamp, value))
            
            # Aggregate across containers: sum memory at each unique timestamp
            timestamp_totals = {}
            for container_name, values in memory_by_container.items():
                for timestamp, value in values:
                    if timestamp not in timestamp_totals:
                        timestamp_totals[timestamp] = 0
                    timestamp_totals[timestamp] += value
            
            memory_values = [(ts, val) for ts, val in timestamp_totals.items()]
            memory_values.sort(key=lambda x: x[0])
            
            logger.debug(f"Aggregated memory across {len(memory_by_container)} containers")
            
        except Exception as e:
            logger.warning(f"Error fetching memory metrics: {e}")
        
        # Collect CPU metrics from all containers, then aggregate by timestamp
        cpu_by_container = {}  # container_name -> [(timestamp, value), ...]
        
        try:
            cpu_results = monitoring_client.list_time_series(
                request={
                    "name": project_name,
                    "filter": cpu_filter,
                    "interval": interval,
                    "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
                }
            )
            
            for series in cpu_results:
                container_name = series.resource.labels.get('container_name', 'unknown')
                if container_name not in cpu_by_container:
                    cpu_by_container[container_name] = []
                
                for point in series.points:
                    ts = point.interval.end_time
                    timestamp = datetime.utcfromtimestamp(ts.timestamp())
                    
                    # CPU metric is DELTA: cumulative CPU-seconds over the sampling interval
                    # Convert to cores by dividing by interval duration
                    cpu_seconds = point.value.double_value
                    interval_start = point.interval.start_time.timestamp()
                    interval_end = point.interval.end_time.timestamp()
                    interval_duration = interval_end - interval_start
                    
                    if interval_duration > 0:
                        cpu_cores = cpu_seconds / interval_duration
                    else:
                        cpu_cores = 0
                    
                    cpu_by_container[container_name].append((timestamp, cpu_cores))
            
            # Aggregate across containers: sum CPU at each unique timestamp
            timestamp_totals = {}
            for container_name, values in cpu_by_container.items():
                for timestamp, value in values:
                    if timestamp not in timestamp_totals:
                        timestamp_totals[timestamp] = 0
                    timestamp_totals[timestamp] += value
            
            cpu_values = [(ts, val) for ts, val in timestamp_totals.items()]
            cpu_values.sort(key=lambda x: x[0])
            
            logger.debug(f"Aggregated CPU across {len(cpu_by_container)} containers")
            
        except Exception as e:
            logger.warning(f"Error fetching CPU metrics: {e}")
        
        if memory_values:
            results['memory_peak'] = max(v[1] for v in memory_values)
            logger.info(f"Memory sample timestamps: {[t.strftime('%H:%M:%S') for t, v in memory_values]}")
            logger.info(f"Target percentile times: 25%={percentile_times['25pct'].strftime('%H:%M:%S')}, 50%={percentile_times['50pct'].strftime('%H:%M:%S')}, 75%={percentile_times['75pct'].strftime('%H:%M:%S')}, 100%={percentile_times['100pct'].strftime('%H:%M:%S')}")
            
            for pct_name, pct_time in percentile_times.items():
                closest = min(memory_values, key=lambda x: abs((x[0] - pct_time).total_seconds()))
                results[f'memory_{pct_name}'] = closest[1]
        
        if cpu_values:
            cpu_means = [v[1] for v in cpu_values]
            results['cpu_mean'] = sum(cpu_means) / len(cpu_means) if cpu_means else 0
            logger.info(f"CPU sample timestamps: {[t.strftime('%H:%M:%S') for t, v in cpu_values]}")
            
            for pct_name, pct_time in percentile_times.items():
                closest = min(cpu_values, key=lambda x: abs((x[0] - pct_time).total_seconds()))
                results[f'cpu_{pct_name}'] = closest[1]
        
        logger.info(f"Fetched {len(memory_values)} memory and {len(cpu_values)} CPU samples for {pod_name}")
        return results
        
    except Exception as e:
        logger.error(f"Error fetching GCP metrics for pod {pod_name}: {e}")
        return {}


def extract_webhook_annotations(pod: Dict) -> Dict:
    """Extract latency + policy annotations set by the admission webhook.

    The webhook adds these to /metadata/annotations on every pod it mutates:
      resource-webhook/policy            -> 'tag-based' | 'heuristic' | 'rl'
      resource-webhook/policy-ms         -> float string (e.g. "1.234")
      resource-webhook/historical-query-ms -> float string

    Returns CSV-ready string values; empty string when absent.
    """
    out = {
        "webhook_policy": "",
        "webhook_policy_ms": "",
        "webhook_historical_query_ms": "",
    }
    try:
        annotations = pod.get("metadata", {}).get("annotations", {}) or {}
        out["webhook_policy"] = annotations.get("resource-webhook/policy", "")
        out["webhook_policy_ms"] = annotations.get("resource-webhook/policy-ms", "")
        out["webhook_historical_query_ms"] = annotations.get(
            "resource-webhook/historical-query-ms", ""
        )
    except Exception as e:
        logger.error(f"Error extracting webhook annotations: {e}")
    return out


def extract_termination_reason(pod: Dict) -> str:
    try:
        containers = pod.get("status", {}).get("containerStatuses", [])
        build_container = next((c for c in containers if c["name"] == "build"), None)
        
        if not build_container:
            return ""
        
        terminated = build_container.get("state", {}).get("terminated", {})
        return terminated.get("reason", "")
    except Exception as e:
        logger.error(f"Error extracting termination reason: {e}")
        return ""


@kopf.on.delete('v1', 'pods')
def on_pod_deleted(body, name, namespace, **kwargs):
    if namespace != WATCH_NAMESPACE:
        return
    logger.info(f"Pod deleted: {namespace}/{name}")
    
    job_env = extract_job_env(body)
    if not job_env:
        logger.debug(f"Pod {name} is not a GitLab CI job pod, skipping")
        return
    
    job_id = job_env["job_id"]
    logger.info(f"Collecting data for completed job: {job_id}")
    
    resource_specs = extract_resource_specs(body)
    gitlab_data = fetch_gitlab_job_data(job_id, job_env["project_path"])
    termination_reason = extract_termination_reason(body)
    webhook_annotations = extract_webhook_annotations(body)
    
    metrics_data = {}
    if gitlab_data.get("duration_seconds"):
        try:
            start_time_str = body.get("status", {}).get("startTime")
            if start_time_str:
                from datetime import timezone
                start_time = datetime.fromisoformat(start_time_str.replace('Z', '+00:00')).replace(tzinfo=timezone.utc)
                duration = gitlab_data["duration_seconds"]
                
                logger.info(f"Fetching GCP metrics for job {job_id} (duration: {duration}s, start: {start_time})")
                metrics_data = fetch_gcp_metrics(name, namespace, start_time, duration)
            else:
                logger.warning(f"No start time found for pod {name}")
        except Exception as e:
            logger.error(f"Error processing metrics for job {job_id}: {e}")
    
    # For OOMKilled jobs without metrics, use allocated resources as proxy
    # This allows progressive growth: next allocation knows "we gave it 7Gi and it OOMKilled"
    if termination_reason == "OOMKilled" and not metrics_data.get("memory_peak"):
        allocated_memory = resource_specs.get("allocated_memory_bytes", 0)
        allocated_cpu = resource_specs.get("allocated_cpu_cores", 0)
        if allocated_memory > 0:
            logger.info(f"OOMKilled job with no metrics - using allocated resources as baseline: {allocated_memory/1024/1024:.0f}Mi")
            metrics_data["memory_peak"] = allocated_memory
            metrics_data["cpu_mean"] = allocated_cpu if allocated_cpu > 0 else 0.5
    
    observation = {
        **job_env,
        **resource_specs,
        **gitlab_data,
        **metrics_data,
        **webhook_annotations,
        "termination_reason": termination_reason,
        "timestamp": datetime.utcnow().isoformat(),
        "experiment_condition": get_experiment_condition(),
        "experiment_run_id": get_experiment_run_id(),
    }
    
    for header in CSV_HEADERS:
        if header not in observation:
            observation[header] = ""
    
    try:
        file_exists = CSV_FILE.exists() and CSV_FILE.stat().st_size > 0
        with open(CSV_FILE, 'a', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
            if not file_exists:
                writer.writeheader()
            writer.writerow(observation)
        
        condition = observation.get('experiment_condition', 'UNKNOWN')
        run_id = observation.get('experiment_run_id', '000')
        logger.info(f"Saved observation for job {job_id} [Condition {condition}, Run {run_id}]")
    except Exception as e:
        logger.error(f"Error writing to CSV: {e}")


@kopf.on.create('v1', 'pods')
def on_pod_created(body, name, namespace, **kwargs):
    if namespace != WATCH_NAMESPACE:
        return
    job_env = extract_job_env(body)
    if job_env:
        logger.info(f"Detected new GitLab CI job: {job_env['job_id']} ({job_env['job_name']})")
