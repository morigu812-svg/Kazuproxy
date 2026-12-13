# Kazuproxy

RenderのStatic SiteとOracleを分離した、許可済みHTTPSサイトを閲覧するクラウドブラウザの試作版。iframeなし。PC-LINKとLINK BASE本体とは独立しています。

## Render（推奨：Static Site）

- GitHub: morigu812-svg/Kazuproxy
- Branch: main
- Root Directory: 空欄
- Build Command: `python3 build_static.py`
- Publish Directory: `public`
- Environment: `KAZUPROXY_API_URL` に Oracle の公開 HTTPS オリジン（パスなし）を設定。
- Blueprint: render.yaml も利用できます。
- API URL未設定でもビルドでき、画面は表示されますがログインは無効になります。設定後は再デプロイしてください。

Renderには公開HTML/CSS/JSと公開API URLのみ配置します。パスワード、内部トークン、鍵、Pythonソースは公開ディレクトリに入れません。利用者端末からOracleへのHTTPS通信が必要です。Renderは閲覧内容を中継しません。

## Oracle

専用の非特権Linuxユーザー・Python仮想環境・保守済みPlaywrightとChromium（サンドボックス有効）を使用してください。ネットワーク側の隔離とアクセス制御を構成・検証してから公開してください。

- 依存ライブラリ: `pip install -r requirements-oracle.txt`、承認済みの Chromium を導入してサンドボックスを有効にする。
- 起動: `python screencast_api.py`
- `KAZUPROXY_STATIC_ORIGIN`: 実際のRenderサイトのHTTPSオリジン（末尾スラッシュなし、完全一致）
- `BROWSER_PASSWORD`: 16文字以上の強い共有パスワード（Oracleのみに保管）
- `APPROVED_HOSTS`: 管理者から明示的に許可された正確なホスト名のリスト（初期値 example.org）
- `MAX_SESSIONS`: 1〜5、初期値5
- `PORT`: 初期値18083（ループバックのみ待受）

TLS入口では /api/login、/api/session、/api/action、/api/frame、/api/logout のPOST/OPTIONSだけを公開し、レート制限、ボディサイズ制限、タイムアウト、ログの秘密情報除外を設定。プライベート・ループバック・リンクローカル・メタデータ宛などへのChromiumの通信を独立したネットワーク制御で拒否し、リダイレクト・DNS再束縛も含めて検証してください。アプリ内のURL制御だけで公開しないでください。アクセスの許可されたサイトとネットワークでのみ使用してください。

認証・CORS・セッションはOracleで管理。許可されたRenderオリジンだけにCORS応答を返し、短寿命のランダムなセッショントークンで各操作を認証します。フロントではタブ単位のsessionStorage（利用不可ならメモリのみ）を使用し、第三者Cookieは不要です。ログアウト・5分間無操作・1時間経過でセッションを失効させます。

最大5つの独立したChromium BrowserContextでCookie、画面、閲覧履歴を分離します。CDP Screencastで描画イベントを受信し、各セッションの最新JPEGフレームだけ保持します。HTTPSの長時間待機型フレーム取得（最大4秒待機）と操作APIを分離し、変更のない画面の画像は再送しません。クライアントは約11fps以下を目標に取得します（実測ではなく90ms間隔の上限目安）。セッションごとに操作を直列化し、別の利用者の操作と画面受信は並行処理します。画面受信のみでは無操作期限を延長しません。非表示タブでは受信を停止します。CDPの接続口は外部公開せず、許可リストと認証を維持します。WebページのJavaScript、フォーム送信、ダウンロードは無効。Safari等のアドレスバーはRenderのままで、ページ内のアドレス欄に実際の閲覧先を表示します。1GB VMで5人同時の性能を保証するものではありません。

旧Web Service用のapp.pyと旧静的API static_api.py は互換・共通処理用に残しています。CDP版では screencast_api.py を起動してください。Renderの公開設定は変更不要です。

現時点は未デプロイの試作版。Oracleの旧サービス停止、TLS・ネットワーク隔離、5人同時の動作確認が別途必要です。

## Oracleでの公開前チェック

Python 3.11以上で依存ライブラリを入れ、サービスと同じ非特権ユーザーで実行します。Playwright付属のChromiumを使う場合は先に `python -m playwright install chromium --only-shell` を実行してください。OSのChromiumを使う場合は `CHROMIUM_EXECUTABLE` に実行ファイルの絶対パスを設定し、起動時にも同じ設定を使います。

```sh
MAX_SESSIONS=5 python check_cast.py
```

ローカル生成の5ページでタイトル、JPEGの受信、スクロール後の画像更新、6人目の拒否を確認します。成功すると PASS が表示されます。Renderからの通信や実サイトでの負荷は別途確認が必要です。

## Oracleのローカル起動

専用の一般ユーザー、Python 3.11以上とvenv、systemdユーザーセッション、Chromium用のOSライブラリがあるLinuxで `bash setup-oracle.sh` を実行します。Playwright版Chromiumを使用します。5画面の検査に成功するとユーザーサービスを起動し、ローカルのヘルスチェック後に自動起動を有効にします。ログアウト後も運用する場合は管理者が専用ユーザーのlinger設定を確認してください。

設定は `~/.local/share/kazuproxy-cdp/service.env` に初回のみ作成します。パスワードをチャットやGitに貼らないでください。初期の許可先は example.org のみです。設定変更後は `systemctl --user restart kazuproxy-cdp`、停止は `systemctl --user disable --now kazuproxy-cdp`。READYはローカル起動成功を示します。公開前に上記の隔離とTLS入口を別途構成してください。
