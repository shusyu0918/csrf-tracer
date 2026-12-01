"""設定の直接代入と、テンプレートに書かれたCSRFタグを静的に調べる。"""

import ast
import os
from pathlib import Path
import re
import tokenize

from middleware_scan import show_middleware_evidence
from coverage_scan import show_coverage
from wrapper_scan import show_wrapper_output, imported_function


def read_python(path):
    with tokenize.open(path) as source_file:
        return ast.parse(source_file.read(), filename=str(path))


def read_literal_setting(tree, name):
    """単純な直接代入だけを解釈し、条件分岐・追記・importは未解決とする。"""
    assignments = []
    direct_targets = set()
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id == name:
                assignments.append(statement)
                direct_targets.add(id(target))

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == name:
            if isinstance(node.ctx, (ast.Store, ast.Del)) and id(node) not in direct_targets:
                return None, node.lineno, "unresolved"
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                if node.func.value.id == name:
                    return None, node.lineno, "unresolved"
        if isinstance(node, ast.ImportFrom):
            if any(alias.name in (name, "*") for alias in node.names):
                return None, node.lineno, "unresolved"

    if not assignments:
        return None, None, "absent"
    statement = assignments[-1]
    try:
        value = ast.literal_eval(statement.value)
    except (ValueError, TypeError, SyntaxError):
        return None, statement.lineno, "unresolved"
    return value, statement.lineno, "literal"


def scan_project(project, django_source):
    project = project.resolve()
    if not project.is_dir():
        raise ValueError(f"プロジェクトフォルダが見つかりません: {project}")

    paths = []
    for directory, folders, files in os.walk(project):
        folders[:] = sorted(
            folder for folder in folders
            if folder not in {".venv", "venv", ".git", "__pycache__", "node_modules"}
            and not (Path(directory) / folder).is_symlink()
        )
        paths.extend(Path(directory) / name for name in sorted(files))
    settings_paths = [path for path in paths if path.name == "settings.py"]
    if len(settings_paths) != 1:
        raise ValueError(
            f"settings.py が {len(settings_paths)} 件あります。"
            " settings.py が1件のサンプルアプリのフォルダを指定してください。"
        )

    settings_path = settings_paths[0]
    tree = read_python(settings_path)
    relative_settings = settings_path.relative_to(project)
    print(f"\nプロジェクト: {project}")
    print("設定とコードを静的に調べます。実行時の変更や分岐の成立は未確認です。")

    middleware, line, status = read_literal_setting(tree, "MIDDLEWARE")
    if status == "literal" and isinstance(middleware, (list, tuple)):
        if all(isinstance(item, str) for item in middleware):
            print(f"\nMIDDLEWARE: {relative_settings}:{line}")
            for name in [
                "django.middleware.csrf.CsrfViewMiddleware",
                "django.contrib.sessions.middleware.SessionMiddleware",
            ]:
                result = "登録あり" if name in middleware else "登録なし"
                print(f"  {name}: {result}")
        else:
            print("\nMIDDLEWARE: 要確認（文字列の一覧ではありません）")
    else:
        print(f"\nMIDDLEWARE: 要確認（直接代入の一覧を確認できません。{relative_settings}）")

    middleware_status, middleware_line = status, line
    use_sessions, line, status = read_literal_setting(tree, "CSRF_USE_SESSIONS")
    origin = f"{relative_settings}:{line}"
    if status == "absent":
        defaults_path = django_source.parent.parent / "conf" / "global_settings.py"
        default_tree = read_python(defaults_path)
        use_sessions, line, status = read_literal_setting(default_tree, "CSRF_USE_SESSIONS")
        origin = f"{defaults_path}:{line}（Djangoの既定値。プロジェクトでの直接指定なし）"

    if status == "literal" and type(use_sessions) is bool:
        storage = "セッション" if use_sessions else "Cookie"
        print(f"\nCSRF秘密値の保存先の設定: {storage}")
        print(f"  CSRF_USE_SESSIONS = {use_sessions}")
        print(f"  根拠: {origin}")
    else:
        print(f"\nCSRF秘密値の保存先: 要確認（設定値を確定できません。{origin}）")

    effective_use_sessions = use_sessions if status == "literal" and type(use_sessions) is bool else None
    show_middleware_evidence(django_source, effective_use_sessions)

    print("\nテンプレート内の csrf_token タグ:")
    found = False
    template_hits = {}
    template_sources = {}
    for path in paths:
        if path.suffix.lower() != ".html" or "templates" not in path.relative_to(project).parts:
            continue
        source = path.read_text(encoding="utf-8-sig")
        # Djangoコメントを空白に置き換え、元の行番号を保持する。
        source = re.sub(
            r"{#.*?#}|{%\s*comment\b.*?%}.*?{%\s*endcomment\s*%}",
            lambda match: re.sub(r"[^\n]", " ", match.group()),
            source,
            flags=re.DOTALL,
        )
        template_sources[path] = source
        template_hits[path] = []
        for match in re.finditer(r"{%\s*csrf_token\s*%}", source):
            number = source.count("\n", 0, match.start()) + 1
            print(f"  {path.relative_to(project)}:{number}")
            template_hits.setdefault(path, []).append(number)
            found = True
    if not found:
        print("  csrf_tokenタグなし（独自の入力欄はURLごとの出力候補を参照）")

    scan_routes(project, tree, template_hits, template_sources, django_source,
                (middleware, middleware_status, effective_use_sessions,
                 f"{relative_settings}:{middleware_line}"))


def classify_csrf_decorator(function, module_tree):
    """直接importした単独のcsrf_exemptだけを認識する。"""
    if not function.decorator_list:
        return "no_decorators"
    if len(function.decorator_list) != 1:
        return "unresolved"
    decorator = function.decorator_list[0]
    if not isinstance(decorator, ast.Name):
        return "unresolved"
    bindings = []
    for node in module_tree.body:
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    return "unresolved"
                if (alias.asname or alias.name) == decorator.id:
                    bindings.append((node.module, node.level, alias.name))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == decorator.id:
                return "unresolved"
    if any(
        isinstance(node, ast.Name) and node.id == decorator.id
        and isinstance(node.ctx, (ast.Store, ast.Del))
        for node in ast.walk(module_tree)
    ):
        return "unresolved"
    if bindings == [("django.views.decorators.csrf", 0, "csrf_exempt")]:
        return "exempt"
    return "unresolved"


def iter_url_routes(project, module, prefix="", ancestors=(), chain=()):
    """Follow literal include module names without importing project code."""
    if module in ancestors or len(ancestors) >= 20:
        print(f"  URL /{prefix}: includeの循環参照または深さ上限（要確認）: {module}")
        return
    if not module or not all(part.isidentifier() for part in module.split(".")):
        print(f"  URL設定のモジュール名に未対応（要確認）: {module}")
        return
    url_path = project.joinpath(*module.split(".")).with_suffix(".py")
    try:
        if not url_path.resolve().is_relative_to(project.resolve()):
            raise ValueError("URL設定がプロジェクト外です")
        url_tree = read_python(url_path)
    except (OSError, SyntaxError, UnicodeError, LookupError, ValueError) as error:
        print(f"  URL設定を読み取れません（要確認）: {module}: {error}")
        return
    lists = [node.value for node in url_tree.body if isinstance(node, ast.Assign)
             and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
             and node.targets[0].id == "urlpatterns"]
    writes = [node for node in ast.walk(url_tree) if isinstance(node, ast.Name)
              and node.id == "urlpatterns" and isinstance(node.ctx, (ast.Store, ast.Del))]
    mutations = [node for node in ast.walk(url_tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Attribute)
                 and isinstance(node.func.value, ast.Name) and node.func.value.id == "urlpatterns"]
    if len(lists) != 1 or len(writes) != 1 or mutations or not isinstance(lists[0], (ast.List, ast.Tuple)):
        print(f"  {module}: urlpatternsの直接代入リストを確認できません（要確認）")
        return
    for route in lists[0].elts:
        location = f"{url_path.relative_to(project)}:{route.lineno}"
        if not (isinstance(route, ast.Call) and isinstance(route.func, ast.Name)
                and imported_function(url_tree, route.func.id, module) == ("django.urls", "path")
                and len(route.args) >= 2 and isinstance(route.args[0], ast.Constant)
                and isinstance(route.args[0].value, str)):
            print(f"  {location}: URL登録の書き方に未対応（要確認）")
            continue
        pattern, view = route.args[:2]
        full_pattern = prefix + pattern.value
        if isinstance(view, ast.Call):
            if not (isinstance(view.func, ast.Name)
                    and imported_function(url_tree, view.func.id, module) == ("django.urls", "include")
                    and len(view.args) == 1 and isinstance(view.args[0], ast.Constant)
                    and isinstance(view.args[0].value, str)
                    and all(item.arg == "namespace" and isinstance(item.value, ast.Constant)
                            and isinstance(item.value.value, str) for item in view.keywords)):
                print(f"  URL /{full_pattern}（{location}）: includeの指定方法に未対応（要確認）")
                continue
            child = view.args[0].value
            yield from iter_url_routes(project, child, full_pattern, ancestors + (module,),
                                       chain + ((location, child),))
            continue
        binding = imported_function(url_tree, view.id, module) if isinstance(view, ast.Name) else None
        yield full_pattern, view, binding, location, chain


def scan_routes(project, settings_tree, template_hits, template_sources, django_source, coverage=None):
    """直接importした関数ビューとrenderの文字列引数を対応付ける。"""
    print("\nURL → 関数ビュー → フォームのテンプレート（静的な候補）:")
    module, _, status = read_literal_setting(settings_tree, "ROOT_URLCONF")
    if status != "literal" or not isinstance(module, str):
        print("  ROOT_URLCONFを確定できません（要確認）")
        return
    if not all(part.isidentifier() for part in module.split(".")):
        print("  ROOT_URLCONFのモジュール名に未対応です（要確認）")
        return
    for pattern, view, binding, location, chain in iter_url_routes(project, module):
        print(f"\n  URL /{pattern}（{location}）")
        for include_location, included_module in chain:
            print(f"    → include {included_module}（{include_location}）")
        if binding is None:
            print("    ビューの指定方法に未対応（要確認）")
            print("    CSRF検証の整理: 判定不能（ビューを解決できません）")
            continue
        view_module, view_name = binding
        if not view_module or not all(part.isidentifier() for part in view_module.split(".")):
            print("    ビューのモジュール名に未対応（要確認）")
            continue
        view_path = project.joinpath(*view_module.split(".")).with_suffix(".py")
        if not view_path.is_file():
            print(f"    ビューのファイルが見つかりません（要確認）: {view_module}")
            continue
        view_tree = read_python(view_path)
        functions = [
            node for node in view_tree.body
            if isinstance(node, ast.FunctionDef) and node.name == view_name
        ]
        if len(functions) != 1:
            print("    関数ビューの定義を特定できません（要確認）")
            continue
        function = functions[0]
        print(f"    → {view_module}.{view_name}（{view_path.relative_to(project)}:{function.lineno}）")
        decorator_status = classify_csrf_decorator(function, view_tree)
        if decorator_status == "exempt":
            line = function.decorator_list[0].lineno
            print(f"    → csrf_exempt指定あり（{view_path.relative_to(project)}:{line}）")
            print("      標準CSRFミドルウェアでの検証を免除する指定です。")
        elif decorator_status == "no_decorators":
            print("    → 関数定義にデコレータなし（実行時の免除属性の変更は未確認）")
        else:
            print("    → デコレータの効果は要確認（独自処理や重ね掛けなどに未対応）")
        if coverage is not None:
            middleware, middleware_status, use_sessions, settings_location = coverage
            show_coverage(middleware, middleware_status, decorator_status, view_tree, use_sessions,
                          settings_location, f"{view_path.relative_to(project)}:{function.lineno}")
        render_names = {
            alias.asname or alias.name
            for statement in view_tree.body
            if isinstance(statement, ast.ImportFrom)
            and statement.level == 0 and statement.module == "django.shortcuts"
            for alias in statement.names if alias.name == "render"
        }
        renders = [
            call for call in ast.walk(function)
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
            and call.func.id in render_names
        ]
        if not renders:
            print("    → 直接呼び出すrenderを確認できません（要確認）")
        for call in sorted(renders, key=lambda node: node.lineno):
            template = call.args[1] if len(call.args) >= 2 else next(
                (item.value for item in call.keywords if item.arg == "template_name"), None
            )
            if not isinstance(template, ast.Constant) or not isinstance(template.value, str):
                print(f"    → renderのテンプレート名が動的です（要確認）: {call.lineno}行目")
                continue
            print(f"    → render（{view_path.relative_to(project)}:{call.lineno}）: {template.value}")
            candidates = [
                path for path in template_hits
                if any(
                    tuple(path.relative_to(project).parts[index + 1:]) == tuple(template.value.split("/"))
                    for index, part in enumerate(path.relative_to(project).parts) if part == "templates"
                )
            ]
            if len(candidates) != 1:
                print("    → テンプレート候補を1件に特定できません（要確認）")
                continue
            for line in template_hits[candidates[0]]:
                print(f"    → csrf_token（{candidates[0].relative_to(project)}:{line}）")
            show_wrapper_output(
                project, view_module, view_path, view_tree, function, call,
                candidates[0], template_sources[candidates[0]], django_source,
            )
