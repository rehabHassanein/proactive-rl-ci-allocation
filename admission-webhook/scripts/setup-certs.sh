#!/bin/bash
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.

set -e

NAMESPACE="gitlab-operator"
SERVICE_NAME="resource-webhook"
SECRET_NAME="webhook-server-tls"

echo "=== Setting up TLS certificates for webhook ==="

# Create temporary directory
TEMP_DIR=$(mktemp -d)
cd "$TEMP_DIR"

echo "Generating certificates in $TEMP_DIR"

# Generate CA private key
openssl genrsa -out ca.key 2048

# Generate CA certificate
openssl req -x509 -new -nodes -key ca.key -days 365 -out ca.crt -subj "/CN=webhook-ca"

# Generate server private key
openssl genrsa -out tls.key 2048

# Generate server certificate signing request
cat >csr.conf <<EOF
[req]
req_extensions = v3_req
distinguished_name = req_distinguished_name

[req_distinguished_name]

[v3_req]
basicConstraints = CA:FALSE
keyUsage = nonRepudiation, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = @alt_names

[alt_names]
DNS.1 = ${SERVICE_NAME}
DNS.2 = ${SERVICE_NAME}.${NAMESPACE}
DNS.3 = ${SERVICE_NAME}.${NAMESPACE}.svc
DNS.4 = ${SERVICE_NAME}.${NAMESPACE}.svc.cluster.local
EOF

openssl req -new -key tls.key -out tls.csr -subj "/CN=${SERVICE_NAME}.${NAMESPACE}.svc" -config csr.conf

# Sign server certificate with CA
openssl x509 -req -in tls.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out tls.crt -days 365 -extensions v3_req -extfile csr.conf

echo "Certificates generated successfully"

# Create Kubernetes secret
kubectl create namespace "$NAMESPACE" 2>/dev/null || true

echo "Creating Kubernetes secret '$SECRET_NAME' in namespace '$NAMESPACE'"
kubectl create secret tls "$SECRET_NAME" \
  --cert=tls.crt \
  --key=tls.key \
  --namespace="$NAMESPACE" \
  --dry-run=client -o yaml | kubectl apply -f -

echo "Secret created successfully"

# Save CA bundle for webhook configuration
echo "Extracting CA bundle for webhook configuration..."
CA_BUNDLE=$(cat ca.crt | base64 | tr -d '\n')

echo ""
echo "=== Setup Complete ==="
echo ""
echo "CA Bundle (use in webhook-config.yaml):"
echo "$CA_BUNDLE"
echo ""
echo "To use in webhook configuration, run:"
echo "  export CA_BUNDLE=\"$CA_BUNDLE\""
echo "  envsubst < webhook-config.yaml | kubectl apply -f -"
echo ""

# Save CA bundle to file for convenience
echo "$CA_BUNDLE" > /tmp/ca-bundle.txt
echo "CA bundle saved to /tmp/ca-bundle.txt"

# Cleanup
cd /
rm -rf "$TEMP_DIR"

echo "Temporary files cleaned up"
