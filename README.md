# CSRF Tracer

DjangoのCSRFトークンが、どこで作られて、どこに保存され、送信後にどう確認されるのかを調べるツールです。

CSRFを勉強していて、トークンの中身だけでなく、コードの中でどう処理されているのかも知りたいと思い、作り始めました。

## できること

Djangoプロジェクトを指定すると、次のような内容を表示します。

- トークンの生成に関係する関数
- 秘密値をCookieとセッションのどちらに保存する設定か
- URLからビュー、フォームにつながる処理
- Django標準のトークン取得・照合処理
- `csrf_exempt` による検証の免除指定

結果にはファイル名と行番号も出るので、元のコードを確認できます。簡単な変数代入や、自分で作った関数を1つ経由する処理にも対応しています。

追いきれない処理は「要確認」や「判定不能」と表示します。これだけでアプリが安全かどうかを判断するものではありません。

## 動かし方

WindowsのPowerShellで、ダウンロードしたフォルダを開いて実行します。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 .\trace_csrf.py --project .\sample_site
```

`sample_site` は動作確認用のアプリです。別のプロジェクトを調べる場合は、`--project` の後ろを変更します。

HTMLで結果を見る場合はこちらです。

```powershell
.\.venv\Scripts\python.exe -X utf8 .\trace_csrf.py --project .\sample_site --html .\csrf-report.html
Start-Process .\csrf-report.html
```

確認した環境は、Windows 11・Python 3.14.5・Django 5.2.19です。別のバージョンではまだ確認していません。

## 動作確認

Cookie保存、セッション保存、検証を免除した場合など、設定やコードを変えたサンプルで確認しています。

コードを解析した結果だけでなく、実際にフォームを送信したときの応答とも比較しています。

テストは次のコマンドで実行できます。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -s tests -v
```

詳しい確認内容は [VALIDATION.md](VALIDATION.md) にまとめています。

## まだ対応していないこと

今は、`settings.py` が1つの構成や、関数で書かれたビューなどに対象を絞っています。

クラスベースビュー、複雑な条件分岐、何段も関数を経由する処理などは追えません。また、静的解析なので、実行時に設定や処理が変わる場合も判断しきれません。

外部の実運用プロジェクトでの検証はまだできていないため、今後確認していきたいです。

同梱のサンプルはローカルでの動作確認用です。秘密鍵は公開用のダミー値なので、本番環境には使わないでください。
