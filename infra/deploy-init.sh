#!/bin/bash
# Initial deployment to a fresh EC2 instance.
# Usage: ./infra/deploy-init.sh <EC2_IP> <SSH_KEY_PATH>
#
# Prerequisites:
# - EC2 instance created via Terraform (user_data installs Docker)
# - SSH key pair configured
# - .env file ready with all secrets

set -euo pipefail

EC2_IP="${1:?Usage: $0 <EC2_IP> <SSH_KEY_PATH>}"
SSH_KEY="${2:?Usage: $0 <EC2_IP> <SSH_KEY_PATH>}"
SSH_OPTS="-o StrictHostKeyChecking=no -i $SSH_KEY"
REMOTE="ubuntu@${EC2_IP}"
AWS_REGION="${AWS_REGION:-us-west-2}"
ECR_REGISTRY="${ECR_REGISTRY:-103002841599.dkr.ecr.us-west-2.amazonaws.com}"

echo "=== Deploying Self-Learning Agents to ${EC2_IP} ==="

# 1. Wait for instance to be ready
echo "Waiting for instance..."
until ssh $SSH_OPTS $REMOTE "test -f /opt/sla/READY" 2>/dev/null; do
    echo "  Not ready yet, waiting 10s..."
    sleep 10
done
echo "Instance ready."

# 2. Copy files to server
echo "Copying deployment files..."
scp $SSH_OPTS docker-compose.prod.yml "${REMOTE}:/opt/sla/"
scp $SSH_OPTS -r infra/nginx "${REMOTE}:/opt/sla/infra/"
scp $SSH_OPTS .env "${REMOTE}:/opt/sla/.env"

# 3. Build images locally (AMD64) and push to ECR
echo "Building AMD64 images..."

# Login to ECR locally
aws ecr get-login-password --region $AWS_REGION | docker login --username AWS --password-stdin $ECR_REGISTRY

SERVICES="config-service learning-engine agent-service slack-bot web-ui meeting-bot"
for svc in $SERVICES; do
    echo "  Building $svc for linux/amd64..."
    docker buildx build \
        --platform linux/amd64 \
        --tag "${ECR_REGISTRY}/self-learning-agents/${svc}:latest" \
        --push \
        "./${svc}"
done

# 4. Start services on EC2
echo "Starting services on EC2..."
ssh $SSH_OPTS $REMOTE bash <<'REMOTE_SCRIPT'
set -euo pipefail
cd /opt/sla

# Login to ECR
aws ecr get-login-password --region us-west-2 | \
    docker login --username AWS --password-stdin 103002841599.dkr.ecr.us-west-2.amazonaws.com

# Set image config
cat >> .env <<EOF
ECR_REGISTRY=103002841599.dkr.ecr.us-west-2.amazonaws.com
IMAGE_TAG=latest
EOF

# Pull and start
docker compose -f docker-compose.prod.yml --env-file .env up -d

# Wait for health
echo "Waiting for services..."
sleep 30
docker compose -f docker-compose.prod.yml ps

echo ""
echo "=== Deployment complete ==="
echo "Web UI: http://$(curl -s http://169.254.169.254/latest/meta-data/public-ipv4)"
echo "API:    http://$(curl -s http://169.254.169.254/latest/meta-data/public-ipv4)/api/v1/"
echo "Health: http://$(curl -s http://169.254.169.254/latest/meta-data/public-ipv4)/health"
REMOTE_SCRIPT

echo ""
echo "=== Done! ==="
echo "SSH: ssh $SSH_OPTS $REMOTE"
echo "Logs: ssh $SSH_OPTS $REMOTE 'cd /opt/sla && docker compose -f docker-compose.prod.yml logs -f'"
