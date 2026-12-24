#!/bin/bash
set -euo pipefail

REGION="ap-southeast-2"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
ECR_REPO="infosociety-bak-import"
IMAGE_TAG="latest"
CLUSTER_NAME="infosociety"
TASK_FAMILY="infosociety-bak-import"
LOG_GROUP="/ecs/infosociety-bak-import"
S3_BUCKET="infosociety-media"

echo "=== Setting up Fargate BAK Import Infrastructure ==="
echo "Region: $REGION"
echo "Account: $ACCOUNT_ID"

# 1. Create ECR repository
echo "--- Creating ECR repository ---"
aws ecr create-repository --repository-name "$ECR_REPO" --region "$REGION" 2>/dev/null || echo "ECR repo already exists"

# 2. Create CloudWatch log group
echo "--- Creating log group ---"
aws logs create-log-group --log-group-name "$LOG_GROUP" --region "$REGION" 2>/dev/null || echo "Log group already exists"

# 3. Create IAM roles
echo "--- Creating IAM roles ---"

# ECS execution role (for pulling images and writing logs)
cat > /tmp/ecs-trust-policy.json << 'TRUST'
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Service": "ecs-tasks.amazonaws.com"},
    "Action": "sts:AssumeRole"
  }]
}
TRUST

aws iam create-role \
  --role-name infosociety-ecs-execution \
  --assume-role-policy-document file:///tmp/ecs-trust-policy.json 2>/dev/null || echo "Execution role exists"

aws iam attach-role-policy \
  --role-name infosociety-ecs-execution \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy 2>/dev/null || true

# Task role (for S3 access)
aws iam create-role \
  --role-name infosociety-ecs-task \
  --assume-role-policy-document file:///tmp/ecs-trust-policy.json 2>/dev/null || echo "Task role exists"

cat > /tmp/s3-policy.json << POLICY
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
    "Resource": "arn:aws:s3:::${S3_BUCKET}/imports/*"
  }]
}
POLICY

aws iam put-role-policy \
  --role-name infosociety-ecs-task \
  --policy-name s3-import-access \
  --policy-document file:///tmp/s3-policy.json

# 4. Create ECS cluster (if not exists)
echo "--- Creating ECS cluster ---"
aws ecs create-cluster --cluster-name "$CLUSTER_NAME" --region "$REGION" 2>/dev/null || echo "Cluster exists"

# 5. Build and push Docker image
echo "--- Building Docker image ---"
ECR_URI="$ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com/$ECR_REPO"

aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$ECR_URI"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
docker build -t "$ECR_REPO:$IMAGE_TAG" "$SCRIPT_DIR"
docker tag "$ECR_REPO:$IMAGE_TAG" "$ECR_URI:$IMAGE_TAG"
docker push "$ECR_URI:$IMAGE_TAG"

# 6. Register task definition
echo "--- Registering task definition ---"
EXEC_ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/infosociety-ecs-execution"
TASK_ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/infosociety-ecs-task"

sed -e "s|\${EXECUTION_ROLE_ARN}|$EXEC_ROLE_ARN|g" \
    -e "s|\${TASK_ROLE_ARN}|$TASK_ROLE_ARN|g" \
    -e "s|\${ECR_IMAGE_URI}|$ECR_URI:$IMAGE_TAG|g" \
    "$SCRIPT_DIR/task-definition.json" > /tmp/task-def-resolved.json

aws ecs register-task-definition \
  --cli-input-json file:///tmp/task-def-resolved.json \
  --region "$REGION"

echo ""
echo "=== Setup complete ==="
echo "ECR Image: $ECR_URI:$IMAGE_TAG"
echo "ECS Cluster: $CLUSTER_NAME"
echo "Task Family: $TASK_FAMILY"
echo ""
echo "Add these to your .env:"
echo "  ECS_CLUSTER=$CLUSTER_NAME"
echo "  ECS_TASK_DEFINITION=$TASK_FAMILY"
echo "  ECS_SUBNETS=<your-subnet-ids>"
echo "  ECS_SECURITY_GROUP=<your-sg-id>"

rm -f /tmp/ecs-trust-policy.json /tmp/s3-policy.json /tmp/task-def-resolved.json
