"""フォームのコンテキストから、1段の独自関数経由のget_token呼び出しを探す。"""

import ast
from html.parser import HTMLParser
import re
import tokenize


class TokenInputParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag != "input" or attributes.get("name") != "csrfmiddlewaretoken":
            return
        value = attributes.get("value", "")
        match = re.fullmatch(r"\s*{{\s*([A-Za-z_]\w*)\s*}}\s*", value)
        self.fields.append((match.group(1) if match else None, self.getpos()[0]))

    handle_startendtag = handle_starttag


def imported_function(tree, name, current_module):
    """直接from-importを解決する。名前の上書きがある場合は未解決にする。"""
    bindings = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, (ast.Store, ast.Del)):
            return None
        if isinstance(node, ast.arg) and node.arg == name:
            return None
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            return None
        if isinstance(node, ast.Import):
            if any((alias.asname or alias.name.split(".")[0]) == name for alias in node.names):
                return None
        if isinstance(node, ast.ImportFrom):
            if any(alias.name == "*" for alias in node.names):
                return None
            for alias in node.names:
                if (alias.asname or alias.name) == name:
                    # 条件付きや関数内importは扱わない。
                    if node not in tree.body or not node.module:
                        return None
                    module = node.module
                    if node.level:
                        package = current_module.split(".")[:-1]
                        keep = len(package) - node.level + 1
                        if keep <= 0:
                            return None
                        module = ".".join(package[:keep] + module.split("."))
                    bindings.append((module, alias.name))
    return bindings[0] if len(bindings) == 1 else None


def forwards_request(call, argument):
    return (
        isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
        and len(call.args) == 1 and not call.keywords
        and isinstance(call.args[0], ast.Name) and call.args[0].id == argument
    )


def resolve_local_value(value, function, use_line):
    """Resolve single assignments in the function's straight-line body only."""
    steps = []
    seen = set()
    while isinstance(value, ast.Name):
        name = value.id
        if name in seen:
            return None, steps
        seen.add(name)
        writes = [node for node in ast.walk(function)
                  if isinstance(node, ast.Name) and node.id == name
                  and isinstance(node.ctx, (ast.Store, ast.Del))]
        assignments = [node for node in function.body
                       if isinstance(node, ast.Assign) and len(node.targets) == 1
                       and isinstance(node.targets[0], ast.Name)
                       and node.targets[0].id == name and node.lineno < use_line]
        # Imported names, parameters and nested definitions aren't local aliases.
        if any(isinstance(node, ast.arg) and node.arg == name
               or isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name
               or isinstance(node, ast.alias) and (node.asname or node.name.split('.')[0]) == name
               for node in ast.walk(function)):
            return None, steps
        if len(writes) != 1 or len(assignments) != 1:
            return None, steps
        assignment = assignments[0]
        steps.append(assignment)
        value, use_line = assignment.value, assignment.lineno
    return value, steps


def unchanged_argument(function, name):
    return not any(
        isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, (ast.Store, ast.Del))
        or isinstance(node, ast.alias) and (node.asname or node.name.split('.')[0]) == name
        or isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name
        for statement in function.body for node in ast.walk(statement)
    )


def show_wrapper_output(project, view_module, view_path, view_tree, function, render_call, template_path, template_source, django_source):
    parser = TokenInputParser()
    parser.feed(template_source)
    if not parser.fields:
        return
    context = render_call.args[2] if len(render_call.args) >= 3 else next(
        (item.value for item in render_call.keywords if item.arg == "context"), None
    )
    view_args = function.args.posonlyargs + function.args.args

    for variable, line in parser.fields:
        print(f"    独自トークンの出力候補: {template_path.relative_to(project)}:{line}")
        if variable is None or not isinstance(context, ast.Dict) or not view_args:
            print("      要確認: 単純なテンプレート変数とrenderの辞書指定に対応しています。")
            continue
        values = [
            value for key, value in zip(context.keys, context.values)
            if isinstance(key, ast.Constant) and key.value == variable
        ]
        if any(key is None for key in context.keys) or len(values) != 1:
            print(f"      要確認: {variable} のコンテキスト値を1件に特定できません。")
            continue
        call, view_steps = resolve_local_value(values[0], function, render_call.lineno)
        if call is None:
            print("      要確認: 変数の再代入・条件分岐などにより、代入元を一意に追跡できません。")
            continue
        if not unchanged_argument(function, view_args[0].arg) or not forwards_request(call, view_args[0].arg):
            print("      要確認: requestをそのまま渡す関数呼び出しに未対応の形です。")
            continue
        binding = imported_function(view_tree, call.func.id, view_module)
        if binding is None:
            print("      要確認: 独自関数のimportを特定できません。")
            continue
        module, name = binding
        if not all(part.isidentifier() for part in module.split(".")):
            print("      要確認: 独自関数のモジュール名に未対応です。")
            continue
        helper_path = project.joinpath(*module.split(".")).with_suffix(".py")
        try:
            if not helper_path.resolve().is_relative_to(project.resolve()):
                raise ValueError("プロジェクト外の独自関数です")
            with tokenize.open(helper_path) as source_file:
                helper_tree = ast.parse(source_file.read(), filename=str(helper_path))
            helpers = [node for node in helper_tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
            if len(helpers) != 1:
                raise ValueError("独自関数の定義を1件に特定できません")
            helper = helpers[0]
            args = helper.args.posonlyargs + helper.args.args
            body = helper.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                body = body[1:]
            if helper.decorator_list or len(args) != 1 or helper.args.vararg or helper.args.kwarg or helper.args.kwonlyargs:
                raise ValueError("デコレータなし・引数1個の独自関数に対応しています")
            if not body or not isinstance(body[-1], ast.Return) or any(not isinstance(node, ast.Assign) for node in body[:-1]):
                raise ValueError("Only straight-line assignments followed by return are supported")
            token_call, helper_steps = resolve_local_value(body[-1].value, helper, body[-1].lineno)
            if not unchanged_argument(helper, args[0].arg) or not forwards_request(token_call, args[0].arg):
                raise ValueError("独自関数が直接returnでrequestを渡す形に対応しています")
            if imported_function(helper_tree, token_call.func.id, module) != ("django.middleware.csrf", "get_token"):
                raise ValueError("Djangoのget_tokenへの直接importを確認できません")
            with tokenize.open(django_source) as source_file:
                django_tree = ast.parse(source_file.read(), filename=str(django_source))
            targets = [node for node in django_tree.body if isinstance(node, ast.FunctionDef) and node.name == "get_token"]
            if len(targets) != 1:
                raise ValueError("Djangoのget_tokenの定義を1件に特定できません")
        except (OSError, SyntaxError, UnicodeError, LookupError, ValueError) as error:
            print(f"      要確認: {error}")
            continue
        for step in view_steps:
            print(f"      変数代入: {ast.unparse(step)}（{view_path.relative_to(project)}:{step.lineno}）")
        print(f"      コンテキスト {variable} → {ast.unparse(call)}（{view_path.relative_to(project)}:{call.lineno}）")
        print(f"      → {module}.{name}（{helper_path.relative_to(project)}:{helper.lineno}）")
        for step in helper_steps:
            print(f"      変数代入: {ast.unparse(step)}（{helper_path.relative_to(project)}:{step.lineno}）")
        print(f"      → {ast.unparse(token_call)}（{helper_path.relative_to(project)}:{token_call.lineno}）")
        print(f"      → django.middleware.csrf.get_token（{django_source}:{targets[0].lineno}）")
