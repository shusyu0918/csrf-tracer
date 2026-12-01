"""Django標準ミドルウェアの保存・読み出し・照合処理を示す。"""

import ast
import tokenize


def show_middleware_evidence(source_path, use_sessions):
    with tokenize.open(source_path) as source_file:
        source = source_file.read()
    tree = ast.parse(source, filename=str(source_path))
    classes = [
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "CsrfViewMiddleware"
    ]
    print("\nDjango標準実装の根拠（各URLで実際に適用されるかは未確認）:")
    if len(classes) != 1:
        print("  CsrfViewMiddlewareを特定できません（要確認）")
        return
    methods = {
        node.name: node for node in classes[0].body
        if isinstance(node, ast.FunctionDef)
    }

    def show(label, node):
        print(f"  {label}: {source_path}:{node.lineno}")
        print(f"    {ast.unparse(node)}")

    for method_name, label in [
        ("_set_csrf_cookie", "秘密値の保存"),
        ("_get_secret", "秘密値の読み出し"),
    ]:
        method = methods.get(method_name)
        if method is None or type(use_sessions) is not bool:
            print(f"  {label}: 保存先に対応する処理を特定できません（要確認）")
            continue
        branches = [
            node for node in method.body
            if isinstance(node, ast.If)
            and ast.unparse(node.test) == "settings.CSRF_USE_SESSIONS"
        ]
        if len(branches) != 1:
            print(f"  {label}: 条件分岐の書き方に未対応（要確認）")
            continue
        statements = branches[0].body if use_sessions else branches[0].orelse
        candidates = []
        for statement in statements:
            for node in ast.walk(statement):
                if isinstance(node, ast.Assign):
                    targets = [ast.unparse(target) for target in node.targets]
                    if method_name == "_get_secret" and "csrf_secret" in targets:
                        # 欠落時のNone代入とは区別する。
                        if not isinstance(node.value, ast.Constant):
                            candidates.append(node)
                    if method_name == "_set_csrf_cookie" and use_sessions:
                        if "request.session[CSRF_SESSION_KEY]" in targets:
                            candidates.append(node)
                if isinstance(node, ast.Call) and method_name == "_set_csrf_cookie" and not use_sessions:
                    if ast.unparse(node.func) == "response.set_cookie":
                        candidates.append(node)
        if len(candidates) == 1:
            show(label, candidates[0])
        else:
            print(f"  {label}: 対応する処理を1件に特定できません（要確認）")

    method = methods.get("_check_token")
    calls = [] if method is None else [
        node for node in ast.walk(method)
        if isinstance(node, ast.Call)
    ]
    for function_name, label in [
        ("request.POST.get", "フォームからのトークン取得"),
        ("_does_token_match", "秘密値と送信トークンの照合"),
    ]:
        candidates = [node for node in calls if ast.unparse(node.func) == function_name]
        if len(candidates) == 1:
            show(label, candidates[0])
        else:
            print(f"  {label}: 対応する処理を1件に特定できません（要確認）")
