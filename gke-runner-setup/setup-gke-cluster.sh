#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
set -e

PROJECT_ID="rhassanein-4f056fd9"
CLUSTER_NAME="gitlab-ci-research-cluster"
REGION="us-central1"
ZONE="us-central1-a"

echo "=== Setting up GKE cluster for GitLab Runner ==="

echo "Setting GCP project to ${PROJECT_ID}..."
gcloud config set project ${PROJECT_ID}

echo "Enabling required APIs..."
gcloud services enable container.googleapis.com
gcloud services enable compute.googleapis.com

echo "Creating GKE cluster: ${CLUSTER_NAME}..."
gcloud container clusters create ${CLUSTER_NAME} \
  --zone=${ZONE} \
  --num-nodes=3 \
  --machine-type=n1-standard-2 \
  --disk-size=50 \
  --disk-type=pd-standard \
  --enable-autoscaling \
  --min-nodes=1 \
  --max-nodes=10 \
  --enable-autorepair \
  --enable-autoupgrade \
  --scopes=https://www.googleapis.com/auth/cloud-platform \
  --addons=HorizontalPodAutoscaling,HttpLoadBalancing,GcePersistentDiskCsiDriver

echo "Getting cluster credentials..."
gcloud container clusters get-credentials ${CLUSTER_NAME} --zone=${ZONE}

echo "Verifying cluster access..."
kubectl cluster-info
kubectl get nodes

echo ""
echo "=== GKE cluster created successfully ==="
echo "Cluster name: ${CLUSTER_NAME}"
echo "Zone: ${ZONE}"
echo "Project: ${PROJECT_ID}"
echo ""
echo "Next step: Run ./deploy-gitlab-runner.sh"
