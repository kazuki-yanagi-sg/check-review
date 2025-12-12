# 依頼事項：Git Push前 RAGチェックシステム（OpenAI利用・Docker環境）の設計と実装

## 1. プロジェクトの目的と概要

* **目的**: Git push実行直前に、レビュー指摘の修正漏れや、エビデンス（画像/動画）の添付漏れをAI（RAG）が自動でチェックし、違反があればpushをブロックするシステムを構築する。
* **LLM**: OpenAI GPTモデル（例: gpt-4-turbo）を使用する。
* **実行環境**: Docker-compose環境 (`rag-checker`サービス) でコンテナ化し、Git Hook (`pre-push`) から **Shellスクリプト**経由で実行する。
* **言語/フレームワーク**: Python（RAG実装）、Shell Script、YAML。

## 2. 実装ファイルの要件

以下の3つのファイルの**具体的な骨子コード**を生成してください。

### 2.1. ファイル 1: `docker-compose.yml`

* **サービス**: `rag-checker` サービスと、ベクトルデータベース（例: ChromaDB）サービスを定義する。
* **`rag-checker`**:
    * Python RAGスクリプト（`rag_checker.py`）を実行できる環境（Pythonイメージを想定）。
    * OpenAI APIキーを環境変数で渡す設定を行う。
    * **重要**: ローカルのGitリポジトリ（特に現在のブランチと差分ファイル）にアクセスできるよう、カレントディレクトリを適切にマウントする設定を行う。

### 2.2. ファイル 2: `.git/hooks/pre-push` （実行ファイル名: `pre-push-checker.sh`）

* **役割**: ローカルリポジトリに配置し、`git push`時に自動実行されるShellスクリプト。
* **ロジック**:
    1.  必須環境変数（例: `OPENAI_API_KEY`）の存在チェック。
    2.  現在のブランチ名 (`CURRENT_BRANCH`)、プッシュ対象の差分 (`DIFF_CONTENT`) を取得。
    3.  `docker-compose run --rm rag-checker` コマンドでRAGチェッカーコンテナを起動し、取得した情報を環境変数または引数で渡す。
    4.  コンテナの終了コードを受け取り、**`0` なら push 許可**、**`1` なら push 拒否**（`exit 1`）を実行する。

### 2.3. ファイル 3: `rag_checker.py` （RAGロジック本体）

* **役割**: `rag-checker`コンテナ内で実行されるPythonスクリプト。
* **RAGエンジン**: LangChainまたはLlamaIndexを使用することを想定。
* **データフロー**:
    1.  環境変数から `CURRENT_BRANCH` や `DIFF_CONTENT` を取得。
    2.  `PR_ID`特定のためGitHub APIを叩く処理（ブランチ名一致検索）。
    3.  **レビュー指摘チェック**: 以下のJSON形式のプロンプトをOpenAI LLMに投入する。
    4.  **エビデンスチェック**: 以下のJSON形式のプロンプトをOpenAI LLMに投入する。

---

## 3. RAGエンジンへの具体的なプロンプト構造（JSON入出力形式）

`rag_checker.py`内で使用する、OpenAI LLMへの依頼プロンプトとその期待されるJSON出力構造を定義します。

### 3.1. STEP 1: レビュー指摘修正チェック

**【LLMへのインプット JSON】**

```json
{
  "diff_content": "<pre-pushフックから渡された変更差分全体>",
  "pr_review_comments": [
    {"author": "レビュアーA", "comment": "A関数の引数チェックを厳密にしてください。"},
    {"author": "レビュアーB", "comment": "認証ロジックは問題ありません。"},
    // LGTMコメントは事前に除外されている前提
  ],
  "lgtm_status": "false" // レビュアーからのLGTMコメントがない場合
}
```

**【LLMからの期待アウトプット JSON】**

```json

{
  "check_name": "ReviewRequirementCheck",
  "status": "PASS" | "FAIL", // 全て解決されていればPASS
  "unresolved_issues": [
    {
      "original_comment": "A関数の引数チェックを厳密にしてください。",
      "analysis_reason": "Diff内で該当関数の変更は確認できましたが、指摘された引数チェックのロジックは追加されていません。"
    }
  ],
  "exit_code": 0 | 1 // 0ならpush許可、1ならブロック
}
```

### 3.2. STEP 2: エビデンス残し自動推論とチェック
**【LLMへのインプット JSON】**

```json
{
  "diff_content": "<pre-pushフックから渡された変更差分全体>",
  "project_kb_summary": "<KB-SYSTEM（ソースコード全体）の関連チャンクのサマリー>",
  "pr_has_attachments": true | false // GitHub APIで画像/動画添付の有無を事前にチェックした結果
}
```

**【LLMからの期待アウトプット JSON】**

```json
{
  "check_name": "EvidenceCheck",
  "evidence_required_inferred": true | false, // DiffとKB-SYSTEMを分析し、UI/設定/振る舞いに影響すると推論されたか
  "inference_reason": "DiffがReactコンポーネント（UI層）に影響を与えており、視覚的確認が必要です。",
  "status": "PASS" | "FAIL", // required=true かつ attachments=false の場合のみFAIL
  "exit_code": 0 | 1 // 0ならpush許可、1ならブロック
}
```# Test change

## Test Section
This is a test change for UI.

## Another Test
Adding more content for testing.
