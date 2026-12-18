# shellcheck shell=bash disable=SC2034 # variables are read by the scripts that source this file
# Copy to config.sh and edit. config.sh is git-ignored. Nothing secret goes here:
# passwords and keys are generated or typed at run time and live only in SSM.

# Region is fixed by the design (02 section 7).
AWS_REGION="ap-northeast-2"

# Prefix for names of the resources created by these scripts.
NAME_PREFIX="covlens"

# S3 bucket names are global; make this one unique (for example add your account id).
S3_BUCKET="covlens-prod-CHANGE-ME"

# ECR repository name. Must match .github/workflows/deploy-agent.yml.
ECR_REPO="covlens-agent"

# Domain that points at the EC2 Elastic IP: your own (DNS A record) or, without one,
# "<elastic ip with dashes>.sslip.io" (for example 3-35-10-20.sslip.io). Caddy gets its TLS
# certificate for this name. Before 07-ec2.sh the IP is unknown; set it after, then rerun 09.
API_DOMAIN="api.example.com"

# Screen origins the API accepts (CORS_ALLOW_ORIGINS, comma separated, exact, no "*"). Step 9.
API_ORIGINS="https://covlens.example.com"

# Seed accounts (step 9 stores them in SSM; passwords are generated there, never written here).
SEED_OPERATOR_EMAIL="operator@example.com"
SEED_REVIEWER_EMAIL="reviewer@example.com"

# Browser origins allowed to PUT/GET S3 objects (space separated). No bare "*".
# One "*" inside the host is allowed for Vercel preview URLs.
VERCEL_ORIGINS="https://covlens.example.com https://covlens-*-example.vercel.app"

# SSM Parameter Store path for the secrets (SecureString).
SSM_PREFIX="/covlens/prod"

# EC2
EC2_INSTANCE_TYPE="t3.large"
EC2_ROOT_VOLUME_GB="60"
COMPOSE_VERSION="v2.29.7"

# RDS (02 section 7: PostgreSQL 16, single AZ, db.t4g.small)
RDS_INSTANCE_CLASS="db.t4g.small"
RDS_ENGINE_VERSION="16"
RDS_STORAGE_GB="20"
RDS_DB_NAME="covlens"
RDS_MASTER_USER="covlens"

# GitHub OIDC: only this repository and branch may assume the deploy role.
GITHUB_REPO="CovLens-Project/covlens"
GITHUB_BRANCH="main"

# Optional safety check: abort if the caller is in another AWS account.
EXPECTED_ACCOUNT_ID=""
