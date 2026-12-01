"""DjangoのCSRF実装から、関数の位置と直接の呼び出しを表示する。"""

import argparse
import ast
from contextlib import redirect_stdout
from importlib.util import find_spec
import io
import os
from pathlib import Path
import tempfile

from project_scan import read_python, scan_project
from html_report import MARKER, render_html


TARGET_FUNCTIONS = (
    "get_token",
    "_add_new_csrf_cookie",
    "_get_new_csrf_string",
    "_mask_cipher_secret",
    "_unmask_cipher_token",
    "_does_token_match",
)


def show_random_source(source_path, tree, functions):
    """CSRFの生成関数から、直接importされたDjangoの乱数関数を探す。"""
    print("\n乱数生成の呼び出し先（直接importに対応）:")
    generator = functions.get("_get_new_csrf_string")
    if generator is None:
        print("  生成関数が見つかりません（要確認）")
        return
    imports = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                imports[alias.asname or alias.name] = (node.module, alias.name, node.lineno)
    calls = [
        node for node in ast.walk(generator)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and imports.get(node.func.id, ())[:2] == ("django.utils.crypto", "get_random_string")
    ]
    if len(calls) != 1:
        print("  get_random_stringへの直接呼び出しを特定できません（要確認）")
        return
    call = calls[0]
    module, function_name, import_line = imports[call.func.id]
    print(f"  _get_new_csrf_string: {source_path}:{generator.lineno}")
    print(f"    → {ast.unparse(call)}（{source_path}:{call.lineno}）")
    print(f"    importの根拠: {source_path}:{import_line}")

    if call.args and isinstance(call.args[0], ast.Name):
        length_name = call.args[0].id
        values = [
            node for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == length_name for target in node.targets)
        ]
        if len(values) == 1 and isinstance(values[0].value, ast.Constant):
            length = values[0].value.value
            if type(length) is int and length > 0:
                print(f"    長さの定数: {length_name} = {length}（{source_path}:{values[0].lineno}）")

    # middleware/csrf.pyと同じインストール先のdjango/utils/crypto.pyを読む。
    helper_path = source_path.parent.parent.parent.joinpath(*module.split(".")).with_suffix(".py")
    try:
        helper_tree = read_python(helper_path)
    except (OSError, SyntaxError, UnicodeError, LookupError) as error:
        print(f"  import先を読み取れません（要確認）: {error}")
        return
    helpers = [
        node for node in helper_tree.body
        if isinstance(node, ast.FunctionDef) and node.name == function_name
    ]
    if len(helpers) != 1:
        print("  import先の関数定義を特定できません（要確認）")
        return
    helper = helpers[0]
    print(f"    → {module}.{function_name}（{helper_path}:{helper.lineno}）")
    secrets_aliases = {
        alias.asname or alias.name
        for statement in helper_tree.body if isinstance(statement, ast.Import)
        for alias in statement.names if alias.name == "secrets"
    }
    choices = [
        node for node in ast.walk(helper)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id in secrets_aliases and node.func.attr == "choice"
    ]
    if len(choices) != 1:
        print("    → secrets.choiceの呼び出しを特定できません（要確認）")
        return
    choice = choices[0]
    print(f"    → {ast.unparse(choice)}（{helper_path}:{choice.lineno}）")
    print("  ここまでの関数・import・呼び出しを確認しました。独自の生成処理は要確認です。")


def analyze(source_path, project):
    tree = read_python(source_path)

    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    print("CSRF Tracer 0.1.0 — 対応範囲を限定した初版")
    version_path = source_path.parent.parent / "__init__.py"
    version_tree = read_python(version_path)
    versions = [node.value for node in version_tree.body if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "VERSION" for target in node.targets)]
    try:
        version = ast.literal_eval(versions[0]) if len(versions) == 1 else None
        label = ".".join(str(item) for item in version[:3]) if isinstance(version, tuple) else "未確定"
    except (ValueError, TypeError, SyntaxError):
        label = "未確定"
    print(f"解析するDjangoソースのバージョン: {label}（{version_path}）")
    print("対象アプリの実行環境との一致は利用者が確認してください。")
    print(f"解析対象: {source_path}")
    print("関数定義と、同じファイル内の関数への直接呼び出しを表示します。")
    missing = []

    for name in TARGET_FUNCTIONS:
        function = functions.get(name)
        if function is None:
            missing.append(name)
            print(f"\n{name}: 定義を確認できません")
            continue

        print(f"\n{name}: 定義 {function.lineno}行目")
        calls = sorted(
            (
                node
                for node in ast.walk(function)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in functions
            ),
            key=lambda node: (node.lineno, node.col_offset),
        )
        for call in calls:
            called_name = call.func.id
            print(
                f"  {call.lineno}行目で {called_name}() を呼び出す"
                f"（定義 {functions[called_name].lineno}行目）"
            )
        if not calls:
            print("  同じファイル内の関数への直接呼び出しはありません")

    if missing:
        raise ValueError("想定した関数の一部が見つかりません。対象ファイルを確認してください。")

    show_random_source(source_path, tree, functions)

    if project is not None:
        scan_project(project, source_path)


def save_report(path, contents):
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(contents)
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version="CSRF Tracer 0.1.0")
    parser.add_argument(
        "source", nargs="?", type=Path,
        help="Djangoのmiddleware/csrf.py。省略すると実行中のPython環境から探します",
    )
    parser.add_argument("--project", type=Path, help="settings.pyを1件含むサンプルアプリのフォルダ")
    parser.add_argument("--output", type=Path, help="解析結果をUTF-8のテキストファイルに保存")
    parser.add_argument("--html", type=Path, help="ブラウザで開けるHTMLレポートを保存")
    args = parser.parse_args()

    try:
        source_path = args.source
        if source_path is None:
            spec = find_spec("django")
            if spec is None or not spec.origin:
                raise ValueError("このPython環境にDjangoが見つかりません。Djangoを入れたPythonで実行してください。")
            source_path = Path(spec.origin).parent / "middleware" / "csrf.py"
        source_path = source_path.resolve()
        if args.output is not None:
            output_path = args.output.resolve()
            if output_path == source_path or output_path.suffix.lower() in {".py", ".html"}:
                raise ValueError("出力先にはコードを上書きしないテキストファイル名を指定してください。")

        if args.html is not None:
            html_path = args.html.resolve()
            if html_path.suffix.lower() != ".html" or html_path == source_path:
                raise ValueError("HTMLの出力先には.htmlファイルを指定してください。")
            if html_path.exists() and MARKER not in html_path.read_text(encoding="utf-8")[:100]:
                raise ValueError("既存のHTMLは上書きできません。別のファイル名を指定してください。")

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            analyze(source_path, args.project)
        report = buffer.getvalue()
        if args.output is not None:
            save_report(output_path, report)
        if args.html is not None:
            save_report(html_path, render_html(report))
        print(report, end="")
        if args.output is not None:
            print(f"\n保存しました: {output_path}")
        if args.html is not None:
            print(f"HTMLを保存しました: {html_path}")
    except (OSError, SyntaxError, UnicodeError, LookupError, ValueError) as error:
        parser.exit(1, f"解析または保存に失敗しました: {error}\n")


if __name__ == "__main__":
    main()
