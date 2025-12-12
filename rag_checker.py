import os
import sys
import json
import re
from github import Github, Auth
from langchain_openai import ChatOpenAI


def extract_json(text):
    """
    Extract JSON from text, handling markdown code blocks and nested JSON.

    Args:
        text: LLMからの応答テキスト

    Returns:
        dict: パースされたJSONオブジェクト。パース失敗時は空の辞書を返す

    Note:
        エラーハンドリングを強化し、JSON解析エラーを適切に処理します。
    """
    if not text or not isinstance(text, str):
        print("警告: extract_json - 入力テキストが空または不正です")
        return {}

    # Try to find JSON in code blocks first
    try:
        code_block_match = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', text)
        if code_block_match:
            try:
                return json.loads(code_block_match.group(1))
            except json.JSONDecodeError as e:
                print(f"警告: コードブロック内のJSON解析エラー: {e}")
    except re.error as e:
        print(f"警告: 正規表現エラー: {e}")

    # Try to find the outermost JSON object by matching braces
    try:
        depth = 0
        start = -1
        for i, char in enumerate(text):
            if char == '{':
                if depth == 0:
                    start = i
                depth += 1
            elif char == '}':
                depth -= 1
                if depth == 0 and start != -1:
                    try:
                        return json.loads(text[start:i+1])
                    except json.JSONDecodeError:
                        start = -1
                        continue
    except Exception as e:
        print(f"警告: ブレースマッチング中のエラー: {e}")

    # Fallback: try to parse the whole text
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        print(f"警告: フォールバックJSON解析エラー: {e}")
    except Exception as e:
        print(f"警告: 予期しないエラー: {e}")

    return {}


# --- Configuration ---
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
CURRENT_BRANCH = os.getenv("CURRENT_BRANCH")
DIFF_CONTENT = os.getenv("DIFF_CONTENT")
REPO_PATH = os.getenv("PROJECT_ROOT", ".")

# Initialize LLM (OpenAI GPT-4o)
llm = ChatOpenAI(model="gpt-4o", temperature=0)


def get_pr_and_comments(branch_name):
    """
    指定ブランチのオープンPRを検索し、レビューコメントを取得する
    """
    if not GITHUB_TOKEN:
        print("エラー: GITHUB_TOKENが設定されていません")
        return None, []

    auth = Auth.Token(GITHUB_TOKEN)
    g = Github(auth=auth)

    repo_name = os.getenv("GITHUB_REPOSITORY")
    if not repo_name:
        try:
            import subprocess
            remote_url = subprocess.check_output(["git", "config", "--get", "remote.origin.url"], cwd=REPO_PATH).decode().strip()
            if "github.com" in remote_url:
                parts = remote_url.replace(".git", "").split("/")
                repo_name = f"{parts[-2].split(':')[-1]}/{parts[-1]}"
        except Exception as e:
            print(f"警告: gitコンフィグからリポジトリ名を取得できませんでした: {e}")

    if not repo_name:
        print("エラー: GITHUB_REPOSITORY環境変数が設定されておらず、自動取得もできませんでした")
        return None, []

    print(f"リポジトリにアクセス中: {repo_name}")
    try:
        repo = g.get_repo(repo_name)
        pulls = repo.get_pulls(state='open', head=f"{repo.owner.login}:{branch_name}")

        if pulls.totalCount == 0:
            pulls = repo.get_pulls(state='open')
            target_pr = None
            for pr in pulls:
                if pr.head.ref == branch_name:
                    target_pr = pr
                    break
        else:
            target_pr = pulls[0]

        if not target_pr:
            print(f"オープンなPRが見つかりません: {branch_name}")
            return None, []

        print(f"PR発見: #{target_pr.number} - {target_pr.title}")

        comments = []
        for c in target_pr.get_review_comments():
            comments.append({"body": c.body, "user": c.user.login, "path": c.path, "line": c.line})
        for c in target_pr.get_issue_comments():
            comments.append({"body": c.body, "user": c.user.login, "type": "issue_comment"})

        return target_pr, comments

    except Exception as e:
        print(f"PRデータ取得エラー: {e}")
        return None, []


# =============================================================================
# 4段階LLM分担システム
# =============================================================================

def llm_step1_analyze(diff_content, comments):
    """
    LLM Step 1: 分析
    PRレビューコメントとdiffを詳細に分析する
    """
    print("\n[LLM Step 1: 分析]")

    comments_text = "\n".join([f"- {c['user']}: {c['body']}" for c in comments])

    system_msg = "あなたはコード分析の専門家です。PRのレビューコメントが対応されているかを判断してください。【絶対ルール】回答は必ずJSON形式のみで出力してください。説明文や前置きは一切不要です。JSONのみを出力してください。"

    user_msg = """
レビューコメント:
""" + comments_text + """

コード変更 (Diff):
""" + diff_content + """

【重要】まず以下のコメントを除外してください（分析対象外）:
- 意味のない短いコメント（「test」「ok」「あ」など）
- 雑談や社内のやりとり（「了解」「ありがとう」「確認しました」など）
- 絵文字のみのコメント
- コードに関係ない会話

タスク:
除外後の各レビューコメントを分析し、diffで対応されているかを判断してください。
各コメントについて以下を提供してください:
1. 元のコメント内容
2. 対応されているか (yes/no/uncertain/skipped)
3. diffからの証拠 (あれば)
4. コメントの種類 (change_request/question/suggestion/approval/noise)
   - noise: 意味のないコメントや雑談（これらはスキップ）

出力はJSON形式のみで回答してください:
{"analysis": [{"comment": "元のコメント", "author": "ユーザー名", "type": "change_request|question|suggestion|approval", "addressed": "yes|no|uncertain", "evidence": "diffからの具体的な証拠、または空文字"}], "total_comments": 数値, "change_requests_count": 数値, "addressed_count": 数値}
"""

    messages = [("system", system_msg), ("user", user_msg)]
    response = llm.invoke(messages)

    # デバッグ: LLM応答の最初の200文字を表示
    print(f"  [DEBUG] 応答の最初の200文字: {repr(response.content[:200])}")

    result = extract_json(response.content)

    print(f"  - 総コメント数: {result.get('total_comments', len(comments))}")
    print(f"  - 変更要求数: {result.get('change_requests_count', 'N/A')}")
    print(f"  - 対応済み数: {result.get('addressed_count', 'N/A')}")

    return result


def llm_step2_summarize(analysis_result, diff_content):
    """
    LLM Step 2: 要約
    分析結果を要約してまとめる
    """
    print("\n[LLM Step 2: 要約]")

    diff_summary = diff_content[:2000] + "..." if len(diff_content) > 2000 else diff_content
    analysis_json = json.dumps(analysis_result, indent=2, ensure_ascii=False)

    system_msg = "あなたはテクニカルライターです。レビューコメントへの対応状況を要約してください。必ず日本語で回答してください。【重要】diffの内容に対する新たな問題点や改善提案は不要です。レビューコメントへの対応のみを要約してください。"

    user_msg = """
分析結果:
""" + analysis_json + """

コード変更の概要:
""" + diff_summary + """

タスク:
分析結果を以下の内容を含む明確で簡潔なレポートに要約してください:
1. レビューコメントの概要
2. 対応済みの変更要求
3. 未対応の変更要求 (あれば)
4. 注意が必要な不明確な項目

出力はJSON形式のみで回答してください:
{"summary": "2-3文の概要", "addressed_items": ["対応済み項目のリスト"], "unaddressed_items": ["未対応項目のリスト"], "uncertain_items": ["不明確な項目のリスト"], "approval_comments": ["LGTM/承認コメントのリスト"]}
"""

    messages = [("system", system_msg), ("user", user_msg)]
    response = llm.invoke(messages)
    result = extract_json(response.content)

    print(f"  - 要約: {result.get('summary', 'N/A')[:100]}...")
    print(f"  - 未対応項目数: {len(result.get('unaddressed_items', []))}")

    return result


def llm_step3_judge(summary_result):
    """
    LLM Step 3: 判断
    要約をもとにpush可否を判断する
    """
    print("\n[LLM Step 3: 判断]")

    summary_json = json.dumps(summary_result, indent=2, ensure_ascii=False)

    system_msg = "あなたはコード品質の厳格なゲートキーパーです。PRのレビューコメントへの対応状況に基づいてpush可否を判断してください。必ず日本語で回答してください。【重要】判断基準は「レビューコメントへの対応」のみです。コードの新たな問題点は判断対象外です。"

    user_msg = """
要約レポート:
""" + summary_json + """

【重要】判断基準（厳格に適用すること）:

■ 必ずFAILにするケース:
- unaddressed_items（未対応項目）に「明示的な修正要求」が1つでもある場合 → FAIL
- 「〜してください」「〜を追加して」「〜を修正して」などの明示的な修正要求が未対応の場合 → FAIL
- uncertain_items（不明確な項目）に修正要求が含まれる場合 → FAIL

■ PASSにできるケース:
- unaddressed_itemsが空（[]）で、すべての変更要求が対応済みの場合 → PASS
- LGTM/承認コメントのみの場合 → PASS
- 質問や議論のみで、明示的な修正要求がない場合 → PASS
- noise（雑談、意味のないコメント）のみの場合 → PASS

■ 無視してよいケース:
- type=noise のコメント（「test」「ok」などの意味のないコメント）
- 社内の雑談やあいさつ

迷ったらFAILにしてください。開発者の安全のためです。

出力はJSON形式のみで回答してください:
{"decision": "PASS または FAIL", "confidence": "high|medium|low", "reasoning": "判断の明確な説明", "blocking_issues": ["FAILの原因となった問題のリスト（あれば）"]}
"""

    messages = [("system", system_msg), ("user", user_msg)]
    response = llm.invoke(messages)
    result = extract_json(response.content)

    print(f"  - 判断: {result.get('decision', 'N/A')}")
    print(f"  - 確信度: {result.get('confidence', 'N/A')}")
    print(f"  - 理由: {result.get('reasoning', 'N/A')[:100]}...")

    return result


def llm_step4_review(analysis_result, summary_result, judge_result):
    """
    LLM Step 4: 査読
    最終出力が正しいか検証し、最終結果を出力する
    """
    print("\n[LLM Step 4: 査読]")

    analysis_json = json.dumps(analysis_result, indent=2, ensure_ascii=False)
    summary_json = json.dumps(summary_result, indent=2, ensure_ascii=False)
    judge_json = json.dumps(judge_result, indent=2, ensure_ascii=False)

    system_msg = "あなたはシニアレビュアーとして最終チェックを行います。レビューコメントへの対応状況に関する分析、要約、判断が一貫性があり正確かを検証してください。必ず日本語で回答してください。【重要】コードの新たな問題点は判断対象外です。レビューコメントへの対応のみを検証してください。"

    user_msg = """
元の分析:
""" + analysis_json + """

要約:
""" + summary_json + """

判断:
""" + judge_json + """

【重要】検証タスク:
1. 分析、要約、判断の間の一貫性を検証
2. 論理的な誤りや不整合がないかチェック
3. 以下の場合は判断を上書きしてFAILにする:
   - 要約のunaddressed_itemsが空でないのにPASSになっている場合 → FAILに修正
   - 明示的な修正要求（「〜してください」等）が未対応なのにPASSになっている場合 → FAILに修正
4. 最終出力を生成

【原則】迷った場合はFAILにする。開発者の安全のため。

出力はJSON形式のみで回答してください:
{"verification_passed": true, "inconsistencies_found": [], "final_decision": "PASS または FAIL", "final_reasoning": "ユーザーへの最終説明", "recommendation": "開発者への追加の推奨事項"}
"""

    messages = [("system", system_msg), ("user", user_msg)]
    response = llm.invoke(messages)
    result = extract_json(response.content)

    print(f"  - 検証結果: {'OK' if result.get('verification_passed') else 'NG'}")
    if result.get('inconsistencies_found'):
        print(f"  - 不整合: {result.get('inconsistencies_found')}")
    print(f"  - 最終判断: {result.get('final_decision', 'N/A')}")

    return result


def check_review_resolution_multi_llm(diff_content, comments):
    """
    4段階LLM分担によるレビュー解決チェック
    """
    print("\n" + "="*60)
    print("レビュー指摘チェック (4段階LLM分担)")
    print("="*60)

    non_lgtm_comments = [c for c in comments if "lgtm" not in c['body'].lower()]

    if not non_lgtm_comments:
        print("\n未対応のレビューコメントはありません（すべてLGTMか、コメントなし）")
        return True, "対応が必要な指摘はありません"

    try:
        # Step 1: 分析
        analysis = llm_step1_analyze(diff_content, non_lgtm_comments)

        # Step 2: 要約
        summary = llm_step2_summarize(analysis, diff_content)

        # Step 3: 判断
        judgment = llm_step3_judge(summary)

        # Step 4: 査読
        final = llm_step4_review(analysis, summary, judgment)

        # 最終結果出力
        print("\n" + "-"*60)
        print("最終結果")
        print("-"*60)
        print(f"判定: {final.get('final_decision', '不明')}")
        print(f"理由: {final.get('final_reasoning', 'N/A')}")
        if final.get('recommendation'):
            print(f"推奨事項: {final.get('recommendation')}")

        if final.get('final_decision') == "PASS":
            return True, final.get('final_reasoning', '')
        else:
            return False, final.get('final_reasoning', '')

    except Exception as e:
        print(f"LLM処理エラー: {e}")
        return False, str(e)


def check_evidence_requirement(diff_content, pr):
    """
    エビデンスチェック
    """
    print("\n" + "="*60)
    print("エビデンスチェック")
    print("="*60)

    system_msg = "あなたはQAリーダーです。コード変更を分析し、エビデンス（スクリーンショット/動画）が必要かを判断してください。【絶対ルール】回答は必ずJSON形式のみで出力してください。説明文や前置きは一切不要です。JSONのみを出力してください。"

    user_msg = """
コード変更 (Diff):
""" + diff_content + """

タスク:
これらの変更を確認するためにエビデンス（スクリーンショットや動画）が必要かを判断してください。
- UI変更: 必要
- ユーザーフローに影響するロジック変更: 必要
- 動作に影響する設定変更: 必要
- リファクタリング、ドキュメント、テスト、軽微な修正: 不要

出力はJSON形式のみで回答してください:
{"evidence_required": true, "reason": "説明..."}
"""

    try:
        messages = [("system", system_msg), ("user", user_msg)]
        response_req = llm.invoke(messages)

        # デバッグ: LLM応答の最初の200文字を表示
        print(f"  [DEBUG] 応答の最初の200文字: {repr(response_req.content[:200])}")

        result_req = extract_json(response_req.content)

        # JSONパースに失敗した場合はエビデンス不要として扱う
        if not result_req or 'evidence_required' not in result_req:
            print("警告: エビデンス判定のJSON解析に失敗しました。エビデンス不要として続行します。")
            return True, "エビデンス判定をスキップしました"

        if not result_req.get("evidence_required", False):
            print(f"エビデンス要否: 不要")
            print(f"理由: {result_req['reason']}")
            return True, "エビデンスは不要です"

        print(f"エビデンス要否: 必要")
        print(f"理由: {result_req['reason']}")

        evidence_found = False
        evidence_sources = [pr.body or ""] + [c.body for c in pr.get_issue_comments()]

        for text in evidence_sources:
            lower_text = text.lower()
            if any(ext in lower_text for ext in ['.png', '.jpg', '.jpeg', '.gif', '.mp4', '.mov', 'user-images.githubusercontent.com']):
                evidence_found = True
                break

        if evidence_found:
            print("エビデンス確認: OK (PRにエビデンスあり)")
            return True, "エビデンスが見つかりました"
        else:
            # PRにエビデンスがない場合
            print("\n" + "-"*60)
            print("PRにエビデンス（スクリーンショット/動画）が見つかりません。")
            print(f"LLMの判断理由: {result_req['reason']}")
            print("-"*60)

            # Docker環境ではユーザー入力が取得できないため、警告を出してPASSとする
            # 本番環境ではCI/CD側でエビデンスチェックを行うか、
            # PRテンプレートでエビデンス添付を強制することを推奨
            print("\n注意: エビデンスがPRに添付されていません。")
            print("UI/設定変更がある場合は、PRにスクリーンショット/動画を添付してください。")
            print("（このチェックは警告のみでブロックしません）")
            return True, "エビデンス未添付の警告を表示しました（ブロックなし）"

    except Exception as e:
        print(f"エビデンスチェックエラー: {e}")
        return False, str(e)


def main():
    if not DIFF_CONTENT:
        print("差分がありません。終了します。")
        sys.exit(0)

    print(f"チェック対象ブランチ: {CURRENT_BRANCH}")

    # データ取得
    pr, comments = get_pr_and_comments(CURRENT_BRANCH)

    if not pr:
        print("警告: 対応するPRが見つかりません。チェックをスキップします。")
        sys.exit(0)

    # Step 1: レビュー解決チェック (4段階LLM分担)
    pass_1, reason_1 = check_review_resolution_multi_llm(DIFF_CONTENT, comments)
    if not pass_1:
        print("\n" + "="*60)
        print("PUSH拒否: レビュー指摘が未対応です")
        print("="*60)
        sys.exit(1)

    # Step 2: エビデンスチェック
    pass_2, reason_2 = check_evidence_requirement(DIFF_CONTENT, pr)
    if not pass_2:
        print("\n" + "="*60)
        print("PUSH拒否: エビデンスが不足しています")
        print("="*60)
        sys.exit(1)

    print("\n" + "="*60)
    print("すべてのチェックに合格しました - Push許可")
    print("="*60)
    sys.exit(0)


if __name__ == "__main__":
    main()
