#!/bin/bash

# pre-push-checker.sh
# This script is intended to be called by .git/hooks/pre-push

echo "Running Pre-Push RAG Checker..."

# Load .env if exists
if [ -f .env ]; then
  export $(grep -v '^#' .env | xargs)
fi

# 1. Prerequisite Check
if [ -z "$OPENAI_API_KEY" ]; then
  echo "Error: OPENAI_API_KEY is not set."
  exit 1
fi

if [ -z "$GITHUB_TOKEN" ]; then
  echo "Warning: GITHUB_TOKEN is not set. GitHub API calls might fail or be rate-limited."
fi

# 2. Get Context
CURRENT_BRANCH=$(git rev-parse --abbrev-ref HEAD)
PROJECT_ROOT=$(pwd)

# Get diff content (staged changes? or committed but not pushed? pre-push usually checks what is about to be pushed)
# For pre-push, we want to check the difference between local HEAD and the remote branch.
# However, the user requirement mentions "DIFF_CONTENT (git diff --cached or git diff @{u}...HEAD)".
# Since it's pre-push, checking what's about to be pushed (commits ahead of remote) is most appropriate.
# If the remote branch doesn't exist yet, we might check against main or just local changes.
# Let's use @{u}...HEAD if upstream exists, otherwise just HEAD.
# But for simplicity and safety, let's try to get the diff of what is being pushed.
# The pre-push hook receives arguments: remote_name remote_url
# And stdin: local_ref local_sha remote_ref remote_sha
# But the user instruction says "git diff @{u}...HEAD" is acceptable.
# Let's stick to the user's suggestion or a safe fallback.

# mainブランチからの全差分を取得（PRの全体像を把握するため）
# mainが存在しない場合はmasterを試す
if git rev-parse --verify main >/dev/null 2>&1; then
    BASE_BRANCH="main"
elif git rev-parse --verify master >/dev/null 2>&1; then
    BASE_BRANCH="master"
else
    echo "Warning: main/masterブランチが見つかりません。直前のコミットのみチェックします。"
    BASE_BRANCH="HEAD~1"
fi

DIFF_CONTENT=$(git diff ${BASE_BRANCH}...HEAD)

if [ -z "$DIFF_CONTENT" ]; then
    echo "No changes detected or empty diff."
    exit 0
fi

# 3. Run Docker
# We use 'docker-compose run' to start the service.
# We pass environment variables.
# Note: Passing large DIFF_CONTENT via env var might hit limits.
# A better way is to write to a temp file and mount it, but let's try env var first as per plan.
# If it fails, we can switch to file passing.

echo "Starting RAG Checker Container..."

# Export variables for docker-compose to pick up
export CURRENT_BRANCH
export DIFF_CONTENT

# エビデンス確認のユーザー入力を事前に取得（Docker内では/dev/ttyが使えないため）
# デフォルトは空（未回答=LLMの判断に従う）
export EVIDENCE_USER_OVERRIDE=""

# Run the container. --rm to clean up after run.
# We assume docker-compose.yml is in the current directory or we know where it is.
# The script is likely run from root.
docker-compose run -T --rm rag-checker

# 4. Capture Exit Code
EXIT_CODE=$?

if [ $EXIT_CODE -eq 0 ]; then
    echo "RAG Check PASSED."
    exit 0
else
    echo "RAG Check FAILED."
    exit 1
fi
