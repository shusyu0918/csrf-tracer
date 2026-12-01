"""Conservative per-route CSRF middleware applicability, not a safety verdict."""
import ast

CSRF = "django.middleware.csrf.CsrfViewMiddleware"
SESSION = "django.contrib.sessions.middleware.SessionMiddleware"
STANDARD = {
    CSRF, SESSION, "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
}


def classify_coverage(middleware, middleware_status, decorator_status, view_tree,
                      use_sessions=None):
    if any(isinstance(node, ast.Attribute) and node.attr == "csrf_exempt"
           and isinstance(node.ctx, (ast.Store, ast.Del)) for node in ast.walk(view_tree)):
        return "判定不能", "ビューの免除属性への書き込みがあります"
    if decorator_status == "exempt":
        return "免除指定", "単独のcsrf_exemptを確認。標準ミドルウェアの検証を免除する指定です"
    if decorator_status != "no_decorators":
        return "判定不能", "未対応のデコレータがあり、効果を確定できません"
    if middleware_status != "literal" or not isinstance(middleware, (list, tuple)) or not all(isinstance(item, str) for item in middleware):
        return "判定不能", "MIDDLEWAREの一覧を確定できません"
    if any(item not in STANDARD for item in middleware):
        return "判定不能", "未評価のミドルウェアがあり、独自処理の影響は要確認です"
    if CSRF not in middleware:
        return "標準ミドルウェア登録なし", "別の検証処理の有無は未確認。脆弱性の確定ではありません"
    if middleware.count(CSRF) != 1:
        return "判定不能", "CSRFミドルウェアが重複しています"
    if use_sessions is None:
        return "判定不能", "CSRF_USE_SESSIONSを確定できません"
    if use_sessions and (SESSION not in middleware or middleware.index(SESSION) > middleware.index(CSRF)):
        return "判定不能", "セッション保存にはCSRFより前のSessionMiddlewareが必要です"
    return "検証の適用候補", "標準ミドルウェア登録あり・認識範囲で免除指定なし。安全でないメソッドへの適用候補です"


def show_coverage(middleware, status, decorator_status, view_tree, use_sessions,
                  settings_location, view_location):
    result, reason = classify_coverage(middleware, status, decorator_status, view_tree, use_sessions)
    print(f"    CSRF検証の整理: {result}")
    print(f"      理由: {reason}")
    print(f"      根拠: {settings_location} / {view_location}")
    print("      実行時の変更・別モジュールからの属性変更・実際のリクエスト経路は未確認です。")
