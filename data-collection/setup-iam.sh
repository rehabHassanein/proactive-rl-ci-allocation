#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
set -e

PROJECT_ID="rhassanein-4f056fd9"
NAMESPACE="gitlab-operator"
KSA_NAME="gitlab-operator"
GSA_NAME="gitlab-operator-monitoring"

echo "=== Setting up IAM for GCP Cloud Monitoring ==="

echo "1. Creating Google Service Account..."
gcloud iam service-accounts create ${GSA_NAME} \
    --display-name="GitLab Operator Monitoring Service Account" \
    --project=${PROJECT_ID} || echo "Service account already exists"

echo ""
echo "2. Granting Monitoring Viewer role..."
gcloud projects add-iam-policy-binding ${PROJECT_ID} \
    --member="serviceAccount:${GSA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com" \
    --role="roles/monitoring.viewer"

echo ""
echo "3. Binding Kubernetes Service Account to Google Service Account..."
gcloud iam service-accounts add-iam-policy-binding \
    ${GSA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com \
    --role roles/iam.workloadIdentityUser \
    --member "serviceAccount:${PROJECT_ID}.svc.id.goog[${NAMESPACE}/${KSA_NAME}]"

echo ""
echo "4. Annotating Kubernetes Service Account..."
kubectl annotate serviceaccount ${KSA_NAME} \
    --namespace ${NAMESPACE} \
    iam.gke.io/gcp-service-account=${GSA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com \
    --overwrite

echo ""
echo "=== IAM setup complete ==="
echo ""
echo "Google Service Account: ${GSA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
echo "Kubernetes Service Account: ${NAMESPACE}/${KSA_NAME}"
echo ""
echo "Restart the operator to apply changes:"
echo "  kubectl rollout restart deployment/gitlab-operator -n gitlab-operator"
