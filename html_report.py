"""Render the existing analysis evidence as a standalone, escaped HTML report."""
from html import escape
import re

MARKER = "<!-- csrf-tracer-report -->"
ROUTES_HEADING = "URL → 関数ビュー → フォームのテンプレート（静的な候補）:"


def evidence_block(text):
    return '<pre>' + escape(text.strip()) + '</pre>'


def render_html(report):
    common, separator, routes = report.partition(ROUTES_HEADING)
    sections = []
    # Only unindented headings mark sections; evidence remains verbatim.
    pattern = r"(?m)^(乱数生成の呼び出し先[^\n]*|プロジェクト:[^\n]*|MIDDLEWARE:[^\n]*|CSRF秘密値の保存先の設定:[^\n]*|Django標準実装の根拠[^\n]*|テンプレート内の csrf_token タグ:)\n"
    pieces = re.split(pattern, common)
    sections.append('<details><summary>Django標準の生成関数</summary>' + evidence_block(pieces[0]) + '</details>')
    for index in range(1, len(pieces), 2):
        sections.append('<section><h2>' + escape(pieces[index]) + '</h2>' + evidence_block(pieces[index + 1]) + '</section>')
    cards = []
    if separator:
        # Include warnings before the first route must not be dropped.
        chunks = re.split(r"(?m)(?=^  URL /)", routes)
        for chunk in chunks:
            if not chunk.strip():
                continue
            lines = chunk.strip().splitlines()
            title = lines[0]
            uncertain = "要確認" in chunk or "未確認" in chunk
            badge = '<span class="badge">要確認・未確認の記載あり</span>' if uncertain else ''
            cards.append('<article><h3>' + escape(title) + '</h3>' + badge + evidence_block('\n'.join(lines[1:]) if title.startswith('URL /') else chunk) + '</article>')
    route_section = '<section><h2>URLごとの追跡結果</h2>' + ''.join(cards) + '</section>' if separator else ''
    return """<!doctype html>
""" + MARKER + """
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>CSRF Tracer 解析レポート</title>
<style>
:root{font-family:system-ui,sans-serif;color:#182638;background:#f3f5f8;line-height:1.7}
body{max-width:1100px;margin:auto;padding:28px 18px}h1{margin-bottom:4px}h2{font-size:1.15rem}h3{font-size:1rem}
section,details{background:white;border:1px solid #dbe1e8;border-radius:10px;padding:18px;margin:18px 0}
article{border-top:1px solid #dbe1e8;padding:12px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:0.85rem/1.8 Consolas,monospace}
.notice{border-left:4px solid #4269a1;padding:12px 16px;background:#e8eff9}.badge{display:inline-block;background:#fff0cf;color:#684900;border-radius:5px;padding:3px 9px;font-size:.85rem}summary{cursor:pointer;font-weight:600}
@media print{body{background:white;padding:0}section,details{break-inside:avoid}}
</style></head><body><header><h1>CSRF Tracer</h1><p>CSRFの生成・保存・出力・照合に関するコードの根拠</p></header>
<p class="notice">静的解析の候補を表示しています。標準実装のコード位置は、各URLで検証が実行される証明ではありません。「要確認」「未確認」は脆弱性の確定を意味しません。</p>
""" + route_section + ''.join(sections) + '<details><summary>解析結果の全文</summary>' + evidence_block(report) + '</details></body></html>\n'
