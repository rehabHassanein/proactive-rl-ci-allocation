#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
set -e

PROJECT_ID="rhassanein-4f056fd9"
CLUSTER_NAME="gitlab-ci-research-cluster"
ZONE="us-central1-a"

echo "=== Cleanup GitLab Runner Resources ==="

read -p "Remove GitLab Runner deployment? [y/N] " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    echo "Deleting GitLab Runner deployment..."
    kubectl delete -f gitlab-runner-config.yaml --ignore-not-found=true
    echo "Runner deployment removed."
fi

echo ""
read -p "Delete entire GKE cluster? [y/N] " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    echo "WARNING: This will delete the cluster and all data!"
    read -p "Are you sure? [y/N] " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        echo "Deleting GKE cluster ${CLUSTER_NAME}..."
        gcloud container clusters delete ${CLUSTER_NAME} \
          --zone=${ZONE} \
          --project=${PROJECT_ID} \
          --quiet
        echo "Cluster deleted."
    fi
fi

echo ""
echo "Cleanup complete."
