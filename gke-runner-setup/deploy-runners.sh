#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
set -e

echo "Deploying GitLab Runners (6 deployments)..."
echo "============================================"

kubectl apply -f gitlab-runner-config.yaml

echo ""
echo "Waiting for runners to be ready..."
for runner in xsmall small medium large projecta oldgitlab; do
  kubectl wait --for=condition=ready pod -l app=gitlab-runner-${runner} -n gitlab-runner --timeout=120s || true
done

echo ""
echo "Runner status:"
echo "============================================"
kubectl get pods -n gitlab-runner -l runner-type

echo ""
echo "Runner deployments:"
kubectl get deployments -n gitlab-runner

echo ""
echo "To check runner logs:"
for runner in xsmall small medium large projecta oldgitlab; do
  echo "  ${runner}: kubectl logs -n gitlab-runner -l app=gitlab-runner-${runner} -f"
done

echo ""
echo "To verify registration:"
for runner in xsmall small medium large projecta oldgitlab; do
  echo "  kubectl exec -n gitlab-runner deployment/gitlab-runner-${runner} -- gitlab-runner verify"
done
