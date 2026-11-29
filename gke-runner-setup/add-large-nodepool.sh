#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.

set -e

PROJECT_ID="rhassanein-4f056fd9"
CLUSTER_NAME="gitlab-ci-research-cluster"
ZONE="us-central1-a"

echo "=== Adding Additional Node Pools to Cluster ==="
echo "Project: $PROJECT_ID"
echo "Cluster: $CLUSTER_NAME"
echo "Zone: $ZONE"
echo ""

# Add large pool (n1-standard-4: 4 vCPU, 15GB RAM)
echo "Creating large-pool..."
gcloud container node-pools create large-pool \
  --cluster=$CLUSTER_NAME \
  --zone=$ZONE \
  --project=$PROJECT_ID \
  --machine-type=n1-standard-4 \
  --num-nodes=0 \
  --enable-autoscaling \
  --min-nodes=0 \
  --max-nodes=5 \
  --disk-size=50 \
  --disk-type=pd-standard \
  --enable-autorepair \
  --enable-autoupgrade \
  --node-labels=workload=large

echo ""
echo "Creating xlarge-pool..."
# Add xlarge pool (n1-standard-16: 16 vCPU, 60GB RAM)
gcloud container node-pools create xlarge-pool \
  --cluster=$CLUSTER_NAME \
  --zone=$ZONE \
  --project=$PROJECT_ID \
  --machine-type=n1-standard-16 \
  --num-nodes=0 \
  --enable-autoscaling \
  --min-nodes=0 \
  --max-nodes=20 \
  --disk-size=50 \
  --disk-type=pd-standard \
  --enable-autorepair \
  --enable-autoupgrade \
  --node-labels=workload=xlarge

echo ""
echo "=== Node Pools Created ==="
echo ""
echo "Cluster now has 3 node pools:"
echo ""
echo "1. default-pool (n1-standard-2: 2 vCPU, 7.5GB RAM)"
echo "   - Autoscaling: 1-10 nodes"
echo "   - Max capacity: 20 vCPU, 75 GB"
echo ""
echo "2. large-pool (n1-standard-4: 4 vCPU, 15GB RAM)"
echo "   - Autoscaling: 0-5 nodes"
echo "   - Max capacity: 20 vCPU, 75 GB"
echo "   - Label: workload=large"
echo ""
echo "3. xlarge-pool (n1-standard-16: 16 vCPU, 60GB RAM)"
echo "   - Autoscaling: 0-20 nodes"
echo "   - Max capacity: 160 vCPU, 600 GB"
echo "   - Label: workload=xlarge"
echo ""
echo "Total max capacity: 200 vCPU, 750 GB RAM"
echo ""
echo "To use specific pools, add nodeSelector to pod specs:"
echo "  nodeSelector:"
echo "    workload: large    # or xlarge"
echo ""
