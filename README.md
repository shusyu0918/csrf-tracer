# CSRF Tracer 0.1.0

DjangoのCSRFトークンについて、生成・保存・フォームへの出力・照合に関係するコードの位置を調べる、対応範囲を限定した初版のコマンドラインツールです。

CSRFトークンがどこで作られ、送信後にどこで確かめられるのかを知りたくて作り始めました。結果には、設定値や関数名だけでなく、確認したファイルと行番号も出します。

## 実行環境

確認済みの組み合わせはWindows、Python 3.14.5、Django 5.2.19です。Djangoの内部実装に依存するため、別バージョンでの動作は未確認です。

新しい環境で動かす場合は、このREADMEがあるフォルダで以下を実行します。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 .\trace_csrf.py --project .\sample_site
```

すでに作成済みのPython環境を使う場合は、コマンド先頭の `.\.venv\Scripts\python.exe` を、その環境のPythonのパスに置き換えます。

## 結果を保存する

```powershell
.\.venv\Scripts\python.exe -X utf8 .\trace_csrf.py --project .\sample_site --output .\csrf-report.txt
notepad .\csrf-report.txt
```

同じ出力先を指定するとレポートを更新します。解析に失敗した場合は、以前のレポートを保持します。

## 現在調べられること

- Django標準CSRF関数の定義と、同じファイル内の直接呼び出し。
- `_get_new_csrf_string()` から、別ファイルの `get_random_string()` と `secrets.choice()` への呼び出し。
- `CSRF_USE_SESSIONS` の直接指定、または指定がない場合のDjango既定値。
- 保存先の設定に対応する、標準ミドルウェアの保存・読み出し・照合コード。
- `templates` 配下のHTMLにある `{% csrf_token %}`。Djangoコメント内のタグは除外します。
- URL設定の `path()` から、直接importした関数ビューと、文字列で指定された `render()` のテンプレートへの対応。
- 関数定義に付けた、直接importによる単独の `@csrf_exempt`。import時の別名にも対応します。
- フォームの `csrfmiddlewaretoken` 入力欄に渡す変数から、`render()` のコンテキスト辞書、別ファイルの独自関数、Djangoの `get_token()` への経路。独自関数は、request引数を渡してreturnする1段の形（分岐や上書きのない単純な変数への一時保存を含む）に対応します。

解析はPythonの構文木を使います。プロジェクトの設定ファイルやビューをimportして実行する処理は含めていません。

## 比較用サンプル

| フォルダ | 設定 | CSRFトークンなしのPOST |
| --- | --- | --- |
| `sample_site` | 秘密値をCookieに保存 | 403 |
| `samples/session_site` | 秘密値をセッションに保存 | 403 |
| `samples/exempt_site` | Cookie保存、`@csrf_exempt` 指定 | 200 |
| `samples/wrapped_site` | 別ファイルの独自関数で `get_token()` を呼び、結果をフォームに渡す | 403 |

`samples/variable_site` は、ビューと独自関数の両方でトークンを変数に一時保存するサンプルです。代入元のファイルと行番号も出力します。

解析対象を切り替えるときは、`--project` を変更します。

```powershell
.\.venv\Scripts\python.exe -X utf8 .\trace_csrf.py --project .\samples\session_site
.\.venv\Scripts\python.exe -X utf8 .\trace_csrf.py --project .\samples\exempt_site
.\.venv\Scripts\python.exe -X utf8 .\trace_csrf.py --project .\samples\wrapped_site
```

## まとめて動作を確認する

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -s tests -v
```

6サンプルの静的解析結果と、Djangoのテストクライアントで取得した実際の応答を比較します。フォームの表示、正しいトークンでの送信、トークン欠落・不正時の応答、Cookieとセッションの保存先を確認します。レポート保存とエラー時の保持も確認します。独自関数の別名・相対importと、未対応の関数で結果を確定しないこともテストします。

このテストは自作サンプルを別プロセスで実行し、各プロセス内にメモリ上のDBを作ります。Webサーバーの起動は不要です。

## 今の制限

- 指定フォルダ内の `settings.py` が1件である構成が対象です。分割設定には未対応です。
- 自動検出するDjangoは、ツールを実行したPython環境のものです。対象プロジェクトが実際に使う環境と合っているかは利用者が確認します。
- ソースを明示する場合は、位置引数で `django/middleware/csrf.py` を渡せます。
- 管理画面の `admin.site.urls`、クラスベースビュー、動的なテンプレート名、独自デコレータや重ね掛けには未対応です。
- 実行時の属性変更、任意の動的設定、import名の上書きなどを網羅的に解決する機能はありません。
- URLとテンプレートの対応はコード上の候補です。分岐が実際に成立するかや、テンプレートローダーがどのファイルを選ぶかまでは確認していません。
- 独自関数の追跡は、文字列のテンプレート変数、`render()` に直接渡した辞書、直接from-importした関数を1つ経由する形が対象です。変数の再代入・条件分岐を通る代入、複数段の呼び出し、クラスや独自デコレータを通る場合は要確認です。
- URLごとの検証の整理は静的な候補です。実行時の変更や別モジュールからの属性変更、任意の独自ミドルウェアを含めた検証実行の保証はしません。
- トークン文字列からの生成アルゴリズムの推定、独自関数を含む汎用的なデータフロー解析、アプリ全体の脆弱性判定は未実装です。

`要確認` の出力には、追加で人がコードを読む必要があります。確認済みの結果は上記の自作サンプルに基づきます。

## ファイル構成

| ファイル | 担当する処理 |
| --- | --- |
| `trace_csrf.py` | コマンド受付、生成関数の追跡、レポート保存 |
| `project_scan.py` | 設定、テンプレート、URL、デコレータの解析 |
| `middleware_scan.py` | 標準ミドルウェアの保存・読み出し・照合コードの抽出 |
| `wrapper_scan.py` | フォームの変数から1段の独自関数経由で `get_token()` を探す |
| `tests/test_samples.py` | サンプルとの照合、保存機能のテスト |
| `tests/test_wrappers.py` | 独自関数の追跡と未対応ケースのテスト |

## トークンを上書きした比較用サンプル

`samples/overwritten_site` は生成後の変数を固定文字列で上書きする、意図的に壊したフォームです。解析では代入元を確定せず「要確認」と表示します。これは脆弱性を確定した意味ではありません。実行テストでは、このフォームの値を送っても403になることを確認します。

## 分割したURL設定

`path("contact/", include("token_demo.urls"))` のようにモジュール名を文字列で指定する `include()` に対応しています。入れ子の接頭辞を連結し、include元と登録先の行番号を表示します。直接from-importしたpath/includeの別名と、関数ビューの相対importにも対応します。循環参照、欠落ファイル、動的な指定は「要確認」です。タプル・リストを渡すinclude、re_path、パッケージの__init__.pyを使うURL設定には未対応です。解析時にプロジェクトのコードは実行しません。

`samples/included_site` の `/contact/` で、分割URLから変数・独自関数経由のget_tokenまでを確認できます。

## HTMLレポート

`--html csrf-report.html` を付けると、ブラウザで開けるレポートを保存します。URLごとの追跡結果、プロジェクトの保存設定、標準実装の根拠を分け、解析の全文も保持します。標準実装の位置は各URLでの検証適用を証明しません。外部通信やJavaScriptは使いません。既存のテンプレートを保護するため、このツールが生成したレポート以外の既存HTMLは上書きしません。

```powershell
.\.venv\Scripts\python.exe -X utf8 .\trace_csrf.py --project .\samples\included_site --html .\csrf-report.html
Start-Process .\csrf-report.html
```

## 初版の完成範囲

0.1.0は、上記の限定した書き方を対象にしたCSRF実装調査ツールです。XSS・URLパーサー差分・複合リスク解析は将来構想で、初版には含みません。

各URLについて、MIDDLEWAREとビューの根拠行を添えて次を表示します。

| 表示 | 意味 |
| --- | --- |
| 検証の適用候補 | 評価対象の標準ミドルウェア構成でCSRF登録あり、認識範囲に免除指定なし。実行保証ではありません |
| 免除指定 | 単独のcsrf_exempt。別の防御の有無は未確認 |
| 標準ミドルウェア登録なし | 標準の登録がない。脆弱性の確定ではありません |
| 判定不能 | 動的設定、未評価ミドルウェア、独自デコレータ、免除属性の書き換え、セッション順序の不備、未対応ビューなど |

GET等の安全なメソッドは標準CSRFトークン照合の対象外です。フォームのトークンを表示できることと、POSTを検証することを区別します。

既存サンプルに加え、一時コピーでミドルウェア削除・動的設定・属性変更・独自デコレータを作り、静的結果と実際のPOST応答を照合します。静的解析自体はアプリを実行しません。自動テストだけが自作サンプルを実行します。外部の実運用プロジェクトでの評価や、一般的な誤検知率・検知漏れ率の測定は未実施です。

確認記録は `VALIDATION.md`に保存しています。

## サンプルについて

同梱アプリはローカル検証専用です。SECRET_KEYは公開ダミー値で、DEBUGも有効です。本番環境への配置は想定していません。
