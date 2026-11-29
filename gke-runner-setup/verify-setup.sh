#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
set -e

echo "=== Verifying GitLab Runner Setup ==="
echo ""

echo "1. Checking GKE cluster access..."
if kubectl cluster-info &>/dev/null; then
    echo "   ✓ Cluster accessible"
    kubectl get nodes
else
    echo "   ✗ Cannot access cluster"
    exit 1
fi

echo ""
echo "2. Checking gitlab-runner namespace..."
if kubectl get namespace gitlab-runner &>/dev/null; then
    echo "   ✓ Namespace exists"
else
    echo "   ✗ Namespace not found"
    exit 1
fi

echo ""
echo "3. Checking runner deployment..."
if kubectl get deployment gitlab-runner -n gitlab-runner &>/dev/null; then
    echo "   ✓ Deployment exists"
    kubectl get deployment gitlab-runner -n gitlab-runner
else
    echo "   ✗ Deployment not found"
    exit 1
fi

echo ""
echo "4. Checking runner pods..."
RUNNER_POD=$(kubectl get pod -n gitlab-runner -l app=gitlab-runner -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)
if [ -n "$RUNNER_POD" ]; then
    echo "   ✓ Runner pod found: $RUNNER_POD"
    kubectl get pod "$RUNNER_POD" -n gitlab-runner
else
    echo "   ✗ No runner pods found"
    exit 1
fi

echo ""
echo "5. Checking runner registration..."
if kubectl exec -n gitlab-runner "$RUNNER_POD" -- gitlab-runner verify 2>&1 | grep -q "is alive"; then
    echo "   ✓ Runner is registered and alive"
    kubectl exec -n gitlab-runner "$RUNNER_POD" -- gitlab-runner list
else
    echo "   ✗ Runner not properly registered"
    echo "   Recent logs:"
    kubectl logs -n gitlab-runner "$RUNNER_POD" --tail=20
    exit 1
fi

echo ""
echo "6. Checking RBAC permissions..."
if kubectl auth can-i create pods --namespace=gitlab-runner --as=system:serviceaccount:gitlab-runner:gitlab-runner &>/dev/null; then
    echo "   ✓ Service account can create pods"
else
    echo "   ✗ Service account lacks pod creation permissions"
fi

echo ""
echo "=== Setup Verification Complete ==="
echo ""
echo "Runner is ready to execute jobs with tags: gke, kubernetes, ci-research, gitlab-org"
echo ""
echo "To test, add this to your .gitlab-ci.yml:"
echo ""
cat <<'EOF'
test-job:
  tags:
    - gke
    - ci-research
    - gitlab-org
  script:
    - echo "Hello from GKE runner!"
    - echo "Job ID: $CI_JOB_ID"
EOF
