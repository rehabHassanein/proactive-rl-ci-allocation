#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.

set -e

echo "=== Testing Resource Allocation Webhook ==="

# Check webhook pod is running
echo ""
echo "1. Checking webhook pod status..."
kubectl get pods -n gitlab-operator -l app=resource-webhook

WEBHOOK_POD=$(kubectl get pods -n gitlab-operator -l app=resource-webhook -o jsonpath='{.items[0].metadata.name}')

if [ -z "$WEBHOOK_POD" ]; then
    echo "ERROR: Webhook pod not found"
    exit 1
fi

echo "Webhook pod: $WEBHOOK_POD"

# Check webhook logs
echo ""
echo "2. Recent webhook logs:"
kubectl logs -n gitlab-operator "$WEBHOOK_POD" --tail=20

# Check health endpoint
echo ""
echo "3. Checking webhook health..."
kubectl exec -n gitlab-operator "$WEBHOOK_POD" -- python -c "
import urllib.request
import ssl
import json

ctx = ssl._create_unverified_context()
response = urllib.request.urlopen('https://localhost:8443/health', context=ctx)
data = json.loads(response.read())
print(json.dumps(data, indent=2))
"

# Check metrics endpoint
echo ""
echo "4. Checking webhook metrics..."
kubectl exec -n gitlab-operator "$WEBHOOK_POD" -- python -c "
import urllib.request
import ssl
import json

ctx = ssl._create_unverified_context()
response = urllib.request.urlopen('https://localhost:8443/metrics', context=ctx)
data = json.loads(response.read())
print(json.dumps(data, indent=2))
"

# Check webhook configuration
echo ""
echo "5. Checking webhook configuration..."
kubectl get mutatingwebhookconfigurations resource-allocation-webhook -o yaml | grep -A10 webhooks

# Check if gitlab-runner namespace is labeled
echo ""
echo "6. Checking gitlab-runner namespace label..."
kubectl get namespace gitlab-runner --show-labels | grep webhook

# Check historical data is accessible
echo ""
echo "7. Checking historical data CSV..."
kubectl exec -n gitlab-operator "$WEBHOOK_POD" -- python -c "
import os
csv_path = '/data/job_observations.csv'
if os.path.exists(csv_path):
    with open(csv_path, 'r') as f:
        lines = f.readlines()
    print(f'CSV exists with {len(lines)} lines')
    if len(lines) > 1:
        print('First data row:', lines[1][:100])
else:
    print('WARNING: CSV file not found at', csv_path)
"

echo ""
echo "=== Test Complete ==="
echo ""
echo "To test allocation on a real job:"
echo "  1. Trigger a GitLab CI job"
echo "  2. Watch webhook logs: kubectl logs -n gitlab-operator -l app=resource-webhook -f"
echo "  3. Check pod resources: kubectl get pod <pod-name> -n gitlab-runner -o yaml | grep -A10 resources"
echo ""
