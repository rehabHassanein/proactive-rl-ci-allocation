#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WEBHOOK_DIR="$(dirname "$SCRIPT_DIR")"
MODEL_DIR="$WEBHOOK_DIR/../rl-model/models/ppo_e2e_010b"

echo "=== Redeploying Resource Allocation Webhook ==="

echo ""
echo "Step 1: Building and pushing Docker image (Cloud Build)..."
gcloud builds submit --config="$WEBHOOK_DIR/cloudbuild.yaml" "$WEBHOOK_DIR"

echo ""
echo "Step 2: Copying model files to PVC..."

copy_model_files() {
    local target_pod=$1
    local ns=$2
    echo "Target pod: $target_pod"
    kubectl exec -n "$ns" "$target_pod" -- mkdir -p /data/models
    base64 "$MODEL_DIR/ppo_final.zip"      | kubectl exec -i -n "$ns" "$target_pod" -- sh -c "base64 -d > /data/models/ppo_final.zip"
    base64 "$MODEL_DIR/normalization.json" | kubectl exec -i -n "$ns" "$target_pod" -- sh -c "base64 -d > /data/models/normalization.json"
    base64 "$MODEL_DIR/job_vocab.json"     | kubectl exec -i -n "$ns" "$target_pod" -- sh -c "base64 -d > /data/models/job_vocab.json"
    echo "Model files copied:"
    kubectl exec -n "$ns" "$target_pod" -- ls -lh /data/models/
}

POD=$(kubectl get pod -n gitlab-operator -l app=resource-webhook --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)

if [ -n "$POD" ]; then
    copy_model_files "$POD" "gitlab-operator"
else
    echo "No running webhook pod found, using temporary pod to access PVC..."
    TEMP_POD="model-upload-$$"
    kubectl run "$TEMP_POD" -n gitlab-operator --rm -i --restart=Never \
        --image=busybox \
        --overrides="{\"spec\":{\"volumes\":[{\"name\":\"data\",\"persistentVolumeClaim\":{\"claimName\":\"operator-data\"}}],\"containers\":[{\"name\":\"$TEMP_POD\",\"image\":\"busybox\",\"command\":[\"sh\",\"-c\",\"sleep 120\"],\"volumeMounts\":[{\"mountPath\":\"/data\",\"name\":\"data\"}]}]}}" &
    echo "Waiting for temp pod to be ready..."
    kubectl wait --for=condition=ready pod "$TEMP_POD" -n gitlab-operator --timeout=60s
    copy_model_files "$TEMP_POD" "gitlab-operator"
    kubectl delete pod "$TEMP_POD" -n gitlab-operator --ignore-not-found
fi

echo ""
echo "Step 3: Restarting deployment to load new image..."
kubectl rollout restart deployment/resource-webhook -n gitlab-operator
kubectl wait --for=condition=ready pod -l app=resource-webhook -n gitlab-operator --timeout=60s

echo ""
echo "=== Redeploy Complete ==="
echo ""
echo "Check health:"
echo "  kubectl port-forward -n gitlab-operator svc/resource-webhook 8443:443"
echo "  curl -k https://localhost:8443/health"
echo ""
echo "View logs:"
echo "  kubectl logs -n gitlab-operator -l app=resource-webhook -f"
