#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
echo "=== Testing Operator Data Collection ==="
echo ""
echo "This will create a test pod in gitlab-runner namespace to simulate a CI job"
echo ""

kubectl run test-ci-job-$RANDOM \
  --namespace=gitlab-runner \
  --image=alpine:latest \
  --restart=Never \
  --env="CI_JOB_ID=12345" \
  --env="CI_PROJECT_PATH=test/project" \
  --env="CI_JOB_NAME=test-job" \
  --env="CI_JOB_STAGE=test" \
  --command -- sh -c "echo 'Test job running'; sleep 5; echo 'Test complete'"

echo ""
echo "Waiting for pod to complete..."
sleep 10

echo ""
echo "Check operator logs:"
kubectl logs -n gitlab-operator -l app=gitlab-operator --tail=30 | grep -E "(Detected|Collecting|Saved)"

echo ""
echo "Check CSV for new data:"
kubectl exec -n gitlab-operator $(kubectl get pod -n gitlab-operator -l app=gitlab-operator -o jsonpath='{.items[0].metadata.name}') -- tail -5 /data/job_observations.csv
