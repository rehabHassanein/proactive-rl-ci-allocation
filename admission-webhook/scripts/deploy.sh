#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.

set -e

echo "=== Deploying Resource Allocation Webhook ==="

# Step 1: Setup TLS certificates
echo ""
echo "Step 1: Setting up TLS certificates..."
chmod +x setup-certs.sh
./setup-certs.sh

# Step 2: Build and push Docker image via Cloud Build
echo ""
echo "Step 2: Building and pushing Docker image (Cloud Build)..."
#gcloud builds submit --config=cloudbuild.yaml .

# Step 3: Verify operator PVC exists
echo ""
echo "Step 3: Verifying operator PVC exists..."
if ! kubectl get pvc -n gitlab-operator operator-data &>/dev/null; then
    echo "ERROR: PVC 'operator-data' not found. Phase 1.2 operator must be deployed first."
    exit 1
fi
echo "PVC 'operator-data' found"

# Step 4: Enable webhook in gitlab-runner namespace
echo ""
echo "Step 4: Enabling webhook in gitlab-runner namespace..."
kubectl label namespace gitlab-runner webhook=enabled --overwrite

# Step 5: Deploy webhook server + webhook configuration
echo ""
echo "Step 5: Deploying webhook server and configuration..."
CA_BUNDLE=$(cat /tmp/ca-bundle.txt)
export CA_BUNDLE
envsubst < ../k8s.yaml | kubectl apply -f -

# Restart deployment to load new image
echo "Restarting webhook deployment..."
kubectl rollout restart deployment/resource-webhook -n gitlab-operator

# Wait for webhook pod to be ready
echo "Waiting for webhook pod to be ready..."
kubectl wait --for=condition=ready pod -l app=resource-webhook -n gitlab-operator --timeout=60s

echo ""
echo "=== Deployment Complete ==="
echo ""
echo "Webhook server status:"
kubectl get pods -n gitlab-operator -l app=resource-webhook
echo ""
echo "Check webhook health:"
echo "  kubectl port-forward -n gitlab-operator svc/resource-webhook 8443:443"
echo "  curl -k https://localhost:8443/health"
echo ""
echo "View logs:"
echo "  kubectl logs -n gitlab-operator -l app=resource-webhook -f"
echo ""
echo "To test, run a GitLab CI job and check allocation:"
echo "  kubectl get pods -n gitlab-runner -o yaml | grep -A5 'resource-webhook'"
echo ""
