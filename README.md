# Git Push前 RAGチェックシステム

Git push実行時に、レビュー指摘の修正漏れやエビデンス（画像/動画）の添付漏れをLLMが自動チェックし、違反があればpushをブロックするシステム。

## 機能

| チェック項目 | 内容 |
|-------------|------|
| レビュー指摘チェック | PRのレビューコメントがdiffで解決されているか確認 |
| エビデンスチェック | UI/設定変更時にスクリーンショット/動画が添付されているか確認 |

## セットアップ

### 方法1: グローバル設定（推奨）

全リポジトリで自動的にRAGチェックを有効化する方法。Dockerを使わないため高速。

#### 1. 依存パッケージをインストール

```bash
pip install langchain langchain-openai PyGithub
```

#### 2. スクリプトを共通の場所に配置

```bash
mkdir -p ~/.git-hooks
cp rag_checker.py ~/.git-hooks/
```

#### 3. グローバルpre-pushスクリプトを作成

```bash
cat << 'EOF' > ~/.git-hooks/pre-push
#!/bin/bash

# Load environment variables
if [ -f ~/.env ]; then
  export $(grep -v '^#' ~/.env | xargs)
fi

if [ -z "$OPENAI_API_KEY" ]; then
  echo "Error: OPENAI_API_KEY is not set in ~/.env"
  exit 1
fi

export CURRENT_BRANCH=$(git rev-parse --abbrev-ref HEAD)
export PROJECT_ROOT=$(git rev-parse --show-toplevel)

if git rev-parse @{u} >/dev/null 2>&1; then
    export DIFF_CONTENT=$(git diff @{u}...HEAD)
else
    export DIFF_CONTENT=$(git diff HEAD~1..HEAD)
fi

if [ -z "$DIFF_CONTENT" ]; then
    exit 0
fi

echo "Running RAG Checker..."
python ~/.git-hooks/rag_checker.py
EOF

chmod +x ~/.git-hooks/pre-push
```

#### 4. 環境変数を設定

```bash
cat << 'EOF' > ~/.env
OPENAI_API_KEY=your_openai_api_key_here
GITHUB_TOKEN=your_github_token_here
EOF
```

#### 5. グローバルhooksを有効化

```bash
git config --global core.hooksPath ~/.git-hooks
```

#### 確認

```bash
git config --global core.hooksPath
# 出力: /Users/yourname/.git-hooks
```

---

### 方法2: プロジェクト単位の設定（Docker使用）

特定のプロジェクトのみで使用する場合。

#### 1. 環境変数を設定

```bash
cp .env.example .env
# .envを編集してAPIキーを設定
```

#### 2. pre-push hookを有効化

```bash
cp pre-push-checker.sh .git/hooks/pre-push
chmod +x .git/hooks/pre-push
```

#### 3. Dockerイメージをビルド

```bash
docker-compose build
```

---

## 使い方

セットアップ完了後、通常通り `git push` するだけ。

```bash
git push origin feature/your-branch
```

### 出力例（成功時）

```
Running RAG Checker...
Checking branch: feature/your-branch
Found PR: #123 - Your PR Title

--- STEP 1: Checking Review Resolution ---
No outstanding review comments found (or all are LGTM).

--- STEP 2: Checking Evidence Requirement ---
Evidence Requirement: NO
Reason: The changes are documentation updates.

All Checks PASSED.
```

### 出力例（失敗時）

```
Running RAG Checker...
Checking branch: feature/your-branch
Found PR: #123 - Your PR Title

--- STEP 1: Checking Review Resolution ---
Review Resolution Check: FAIL
Reason: The review comment requesting input validation has not been addressed in the diff.

error: failed to push some refs to 'https://github.com/...'
```

---

## 環境変数

| 変数名 | 必須 | 説明 |
|--------|------|------|
| `OPENAI_API_KEY` | Yes | OpenAI APIキー |
| `GITHUB_TOKEN` | Yes | GitHub Personal Access Token（repo権限必要） |
| `GITHUB_REPOSITORY` | No | `owner/repo`形式。未設定の場合はgit remoteから自動取得 |

---

## チェックをスキップする方法

緊急時など、チェックをスキップしたい場合:

```bash
git push --no-verify
```

---

## トラブルシューティング

### PRが見つからない

```
Warning: No matching PR found. Skipping RAG checks.
```

→ 対象ブランチのPRがGitHub上にオープン状態で存在するか確認してください。

### GITHUB_TOKENのエラー

```
Error: GITHUB_TOKEN not set.
```

→ `~/.env`（グローバル設定）または `.env`（プロジェクト設定）にトークンを設定してください。

### グローバルhookを無効化したい

```bash
git config --global --unset core.hooksPath
```

### 特定リポジトリでグローバルhookを無効化したい

```bash
cd /path/to/repo
git config core.hooksPath .git/hooks
```
