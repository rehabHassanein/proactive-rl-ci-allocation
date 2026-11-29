# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
"""
Kubernetes Mutating Admission Webhook Server

Intercepts GitLab Runner pod creation and applies resource allocation
based on a configurable policy (heuristic or RL). The active policy
can be switched at runtime by updating the experiment-config ConfigMap.
"""

import base64
import json
import logging
import os
import time
from collections import deque
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
import ssl
from typing import Dict, List, Optional, Tuple

from data_service import HistoricalDataService
from heuristic import HeuristicPolicy, format_resources_for_k8s
from rl import RLPolicy

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
)
logger = logging.getLogger(__name__)

WEBHOOK_PORT = int(os.getenv('WEBHOOK_PORT', '8443'))
TLS_CERT_PATH = os.getenv('TLS_CERT_PATH', '/etc/webhook/certs/tls.crt')
TLS_KEY_PATH = os.getenv('TLS_KEY_PATH', '/etc/webhook/certs/tls.key')
CSV_DATA_PATH = os.getenv('CSV_DATA_PATH', '/data/job_observations.csv')
CONDITION_CONFIG_PATH = os.getenv('CONDITION_CONFIG_PATH', '/config/condition')
RL_MODEL_PATH = os.getenv('RL_MODEL_PATH', '/data/models/ppo_final.zip')
CONDITION_CHECK_TTL = 5


class PolicyRouter:
    """Selects the active policy based on the experiment-config ConfigMap.

    Both policies are loaded once at startup. The config file is re-read
    periodically (every CONDITION_CHECK_TTL seconds) so switching between
    heuristic and RL requires only a ConfigMap update - no pod restart.
    """

    def __init__(self):
        self.heuristic = HeuristicPolicy()
        logger.info("Loaded Heuristic policy")

        try:
            self.rl = RLPolicy(model_path=RL_MODEL_PATH)
            logger.info(f"Loaded RL policy from {RL_MODEL_PATH}")
        except Exception as e:
            logger.warning(f"Failed to load RL policy: {e}. RL condition will fall back to heuristic.")
            self.rl = None

        self._condition = None
        self._last_check = None
        self._refresh_condition()

    def get_active(self) -> Tuple:
        now = datetime.now()
        if self._last_check is None or (now - self._last_check).total_seconds() > CONDITION_CHECK_TTL:
            self._refresh_condition()
        return self._resolve()

    def _refresh_condition(self):
        try:
            with open(CONDITION_CONFIG_PATH, 'r') as f:
                new_condition = f.read().strip()
            if new_condition != self._condition:
                logger.info(f"Policy condition changed: {self._condition} -> {new_condition}")
                self._condition = new_condition
        except FileNotFoundError:
            if self._condition is None:
                logger.warning(f"Condition config not found at {CONDITION_CONFIG_PATH}, defaulting to B (heuristic)")
                self._condition = 'B'
        except Exception as e:
            logger.error(f"Error reading condition config: {e}")
        self._last_check = datetime.now()

    def _resolve(self) -> Tuple:
        if self._condition == 'A':
            logger.debug("Condition A (tag-based) - webhook should be disabled")
            return self.heuristic, 'tag-based'
        elif self._condition == 'C' and self.rl is not None:
            return self.rl, 'rl'
        else:
            return self.heuristic, 'heuristic'


class LatencyTracker:
    """Rolling histogram of recent webhook request latencies.

    Records the last MAX_SAMPLES entries per metric and exposes summary
    statistics (count, mean, p50, p95, p99, max) via /metrics. Adding a
    sample is O(1); summarising is O(n log n) and only runs when /metrics
    is hit, so per-request overhead is negligible.
    """

    MAX_SAMPLES = 1000

    def __init__(self):
        self._samples: Dict[str, deque] = {
            'total_ms': deque(maxlen=self.MAX_SAMPLES),
            'policy_ms': deque(maxlen=self.MAX_SAMPLES),
            'historical_query_ms': deque(maxlen=self.MAX_SAMPLES),
        }

    def record(self, **kwargs):
        for key, value in kwargs.items():
            if value is None or key not in self._samples:
                continue
            self._samples[key].append(value)

    def summary(self) -> Dict[str, Dict[str, float]]:
        out = {}
        for key, samples in self._samples.items():
            if not samples:
                out[key] = {'count': 0}
                continue
            ordered = sorted(samples)
            n = len(ordered)
            out[key] = {
                'count': n,
                'mean': sum(ordered) / n,
                'p50': ordered[int(n * 0.50)],
                'p95': ordered[min(n - 1, int(n * 0.95))],
                'p99': ordered[min(n - 1, int(n * 0.99))],
                'max': ordered[-1],
            }
        return out


class WebhookHandler(BaseHTTPRequestHandler):
    """HTTP request handler for admission webhook"""

    historical_data = HistoricalDataService(csv_path=CSV_DATA_PATH)
    router = PolicyRouter()
    latency = LatencyTracker()
    request_count = 0

    def do_POST(self):
        """Handle POST requests (AdmissionReview)"""
        WebhookHandler.request_count += 1
        request_start = time.perf_counter()
        # Per-request latency bag - populated by _handle_admission_request
        # and consumed when building the response patch and recording metrics.
        self._latency = {'historical_query_ms': None, 'policy_ms': None}

        try:
            # Read request body
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length)

            # Parse AdmissionReview
            admission_review = json.loads(body)
            admission_request = admission_review.get('request', {})

            logger.info(
                f"Received admission request #{WebhookHandler.request_count}: "
                f"UID={admission_request.get('uid')}, "
                f"namespace={admission_request.get('namespace')}, "
                f"name={admission_request.get('name')}"
            )

            # Process request
            admission_response = self._handle_admission_request(admission_request)

            # Build response
            response_body = {
                'apiVersion': 'admission.k8s.io/v1',
                'kind': 'AdmissionReview',
                'response': admission_response,
            }

            # Send response
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(response_body).encode('utf-8'))

        except Exception as e:
            logger.error(f"Error handling request: {e}", exc_info=True)
            self._send_error_response(str(e))
        finally:
            total_ms = (time.perf_counter() - request_start) * 1000.0
            WebhookHandler.latency.record(
                total_ms=total_ms,
                policy_ms=self._latency.get('policy_ms'),
                historical_query_ms=self._latency.get('historical_query_ms'),
            )
            logger.info(
                f"Webhook latency: total={total_ms:.2f}ms, "
                f"policy={self._latency.get('policy_ms')}, "
                f"historical_query={self._latency.get('historical_query_ms')}"
            )
    
    def do_GET(self):
        """Handle GET requests (health check)"""
        if self.path == '/health':
            self._send_health_response()
        elif self.path == '/metrics':
            self._send_metrics_response()
        else:
            self.send_response(404)
            self.end_headers()
    
    def _handle_admission_request(self, request: Dict) -> Dict:
        """
        Process admission request and return response.
        
        Returns:
            AdmissionResponse dict
        """
        uid = request.get('uid')
        
        # Extract pod spec
        pod = request.get('object', {})
        
        # Check if this is a GitLab Runner pod
        if not self._is_gitlab_runner_pod(pod):
            logger.debug(f"Request {uid}: Not a GitLab Runner pod, allowing without modification")
            return {
                'uid': uid,
                'allowed': True,
            }
        
        # Extract job metadata from pod environment variables
        job_metadata = self._extract_job_metadata(pod)
        
        if not job_metadata:
            logger.warning(f"Request {uid}: Could not extract job metadata, allowing without modification")
            return {
                'uid': uid,
                'allowed': True,
            }
        
        logger.info(
            f"Request {uid}: Processing job '{job_metadata.get('job_name')}' "
            f"from project '{job_metadata.get('project_path')}'"
        )

        # Resolve the active policy once. For condition A (tag-based baseline)
        # we short-circuit immediately: the pod passes through unmodified, so
        # GitLab Runner's tag-mapped resource defaults stand. This is what the
        # historical condition=A,run_id=001 rows captured (requested == allocated).
        # Latency layers stay at zero, which is the honest measurement for
        # "no policy ran".
        policy, policy_type = WebhookHandler.router.get_active()
        if policy_type == 'tag-based':
            self._latency['historical_query_ms'] = 0.0
            self._latency['policy_ms'] = 0.0
            logger.info(
                f"Request {uid}: Condition A (tag-based), allowing GitLab defaults"
            )
            return {
                'uid': uid,
                'allowed': True,
            }

        # Query historical data
        hist_start = time.perf_counter()
        historical_stats = WebhookHandler.historical_data.get_stats(job_metadata)
        self._latency['historical_query_ms'] = (time.perf_counter() - hist_start) * 1000.0

        # Apply the policy
        policy_start = time.perf_counter()
        allocation_result = policy.allocate(
            job_metadata,
            historical_stats,
        )
        self._latency['policy_ms'] = (time.perf_counter() - policy_start) * 1000.0
        
        # If no allocation (cold start), allow pod without patching
        if allocation_result is None:
            logger.info(
                f"Request {uid}: Cold start, allowing GitLab defaults"
            )
            return {
                'uid': uid,
                'allowed': True,
            }
        
        cpu_cores, memory_bytes = allocation_result
        
        # Format resources for Kubernetes
        resources = format_resources_for_k8s(cpu_cores, memory_bytes)
        
        # Generate JSON patch to modify pod spec
        json_patch = self._generate_resource_patch(pod, resources)
        
        logger.info(
            f"Request {uid}: Allocating CPU={resources['cpu']}, Memory={resources['memory']}"
        )
        
        # Debug: log the actual patch
        logger.info(f"Request {uid}: JSON Patch: {json.dumps(json_patch, indent=2)}")
        
        # Return admission response with patch
        return {
            'uid': uid,
            'allowed': True,
            'patchType': 'JSONPatch',
            'patch': base64.b64encode(json.dumps(json_patch).encode('utf-8')).decode('utf-8'),
        }
    
    def _is_gitlab_runner_pod(self, pod: Dict) -> bool:
        """Check if pod is a GitLab Runner job pod"""
        # Check for GitLab Runner labels/annotations
        metadata = pod.get('metadata', {})
        labels = metadata.get('labels', {})
        
        # GitLab Runner pods have specific labels from gitlab-runner kubernetes executor
        return (
            'manager.runner.gitlab.com/name' in labels or
            'project.runner.gitlab.com/id' in labels or
            'job.runner.gitlab.com/pod' in labels
        )
    
    def _extract_job_metadata(self, pod: Dict) -> Optional[Dict[str, str]]:
        """Extract job metadata from pod environment variables"""
        try:
            # Find build container
            containers = pod.get('spec', {}).get('containers', [])
            build_container = None
            
            for container in containers:
                if container.get('name') == 'build':
                    build_container = container
                    break
            
            if not build_container:
                return None
            
            # Extract environment variables
            env_vars = {}
            for env in build_container.get('env', []):
                name = env.get('name')
                value = env.get('value')
                if name and value:
                    env_vars[name] = value
            
            # Extract metadata
            job_id = env_vars.get('CI_JOB_ID')
            job_name = env_vars.get('CI_JOB_NAME')
            job_stage = env_vars.get('CI_JOB_STAGE')
            project_path = env_vars.get('CI_PROJECT_PATH')
            runner_tags = env_vars.get('CI_RUNNER_TAGS', '').split(',')
            
            if not all([job_name, project_path]):
                return None
            
            return {
                'job_id': job_id,
                'job_name': job_name,
                'job_stage': job_stage or 'unknown',
                'project_path': project_path,
                'runner_tags': [tag.strip() for tag in runner_tags if tag.strip()],
            }
            
        except Exception as e:
            logger.error(f"Error extracting job metadata: {e}", exc_info=True)
            return None
    
    def _generate_resource_patch(self, pod: Dict, resources: Dict[str, str]) -> List[Dict]:
        """
        Generate JSON patch to modify pod-level resource requests/limits.
        
        Sets pod-level resources which apply to the entire pod:
        - pod.spec.resources.requests
        - pod.spec.resources.limits
        
        Args:
            pod: Original pod spec
            resources: Dict with 'cpu' and 'memory' (K8s format)
        
        Returns:
            List of JSON patch operations
        """
        patch = []
        
        # Check if pod-level resources field exists
        pod_spec = pod.get('spec', {})
        has_pod_resources = 'resources' in pod_spec
        
        if not has_pod_resources:
            # Add pod-level resources field
            patch.append({
                'op': 'add',
                'path': '/spec/resources',
                'value': {
                    'requests': resources,
                    'limits': resources,
                }
            })
            logger.debug(f"Adding pod-level resources: {resources}")
        else:
            # Replace existing pod-level resources
            patch.append({
                'op': 'replace',
                'path': '/spec/resources/requests',
                'value': resources,
            })
            patch.append({
                'op': 'replace',
                'path': '/spec/resources/limits',
                'value': resources,
            })
            logger.debug(f"Replacing pod-level resources: {resources}")
        
        # Add annotation with allocation metadata
        _, active_policy_type = WebhookHandler.router.get_active()
        metadata_annotations = pod.get('metadata', {}).get('annotations', {})
        allocation_metadata = {
            'resource-webhook/cpu': resources['cpu'],
            'resource-webhook/memory': resources['memory'],
            'resource-webhook/policy': active_policy_type,
        }

        # Latency annotations (operator persists these to CSV).
        # `policy_ms` and `historical_query_ms` are inner-handler timings
        # captured in self._latency; total_ms is finalised after the
        # response is sent and is not available here (only via /metrics
        # and the per-request log line).
        latency = getattr(self, '_latency', {}) or {}
        if latency.get('policy_ms') is not None:
            allocation_metadata['resource-webhook/policy-ms'] = f"{latency['policy_ms']:.3f}"
        if latency.get('historical_query_ms') is not None:
            allocation_metadata['resource-webhook/historical-query-ms'] = f"{latency['historical_query_ms']:.3f}"
        
        if not metadata_annotations:
            patch.append({
                'op': 'add',
                'path': '/metadata/annotations',
                'value': allocation_metadata,
            })
        else:
            for key, value in allocation_metadata.items():
                patch.append({
                    'op': 'add',
                    'path': f'/metadata/annotations/{key.replace("/", "~1")}',
                    'value': value,
                })
        
        return patch
    
    def _send_error_response(self, error_message: str):
        """Send error response"""
        self.send_response(500)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps({'error': error_message}).encode('utf-8'))
    
    def _send_health_response(self):
        """Send health check response"""
        policy, policy_type = WebhookHandler.router.get_active()
        health_status = {
            'status': 'healthy',
            'active_policy': policy_type,
            'requests_processed': WebhookHandler.request_count,
            'policy_metrics': policy.get_metrics(),
            'cache_stats': WebhookHandler.historical_data.get_cache_stats(),
            'latency_ms': WebhookHandler.latency.summary(),
        }

        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(health_status, indent=2).encode('utf-8'))

    def _send_metrics_response(self):
        """Send metrics response"""
        policy, policy_type = WebhookHandler.router.get_active()
        metrics = {
            'total_requests': WebhookHandler.request_count,
            'active_policy': policy_type,
            'policy_metrics': policy.get_metrics(),
            'cache_stats': WebhookHandler.historical_data.get_cache_stats(),
            'latency_ms': WebhookHandler.latency.summary(),
        }

        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(metrics, indent=2).encode('utf-8'))
    
    def log_message(self, format, *args):
        """Override to use custom logger"""
        logger.debug(f"HTTP: {format % args}")


def create_ssl_context() -> ssl.SSLContext:
    """Create SSL context for HTTPS server"""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(TLS_CERT_PATH, TLS_KEY_PATH)
    return context


def main():
    """Run webhook server"""
    logger.info(f"Starting webhook server on port {WEBHOOK_PORT}")
    logger.info(f"TLS cert: {TLS_CERT_PATH}")
    logger.info(f"TLS key: {TLS_KEY_PATH}")
    logger.info(f"CSV data: {CSV_DATA_PATH}")
    
    # Create HTTPS server
    server = HTTPServer(('0.0.0.0', WEBHOOK_PORT), WebhookHandler)
    server.socket = create_ssl_context().wrap_socket(
        server.socket,
        server_side=True,
    )
    
    logger.info(f"Webhook server listening on https://0.0.0.0:{WEBHOOK_PORT}")
    
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down webhook server")
        server.shutdown()


if __name__ == '__main__':
    main()
