# Kazuproxy

RenderとOracleを分離した、本人専用・許可済みWebサイトの閲覧用クラウドブラウザの試作版です。iframe不使用。PC-LINKおよびLINK BASE本体とは独立したプロジェクトです。

## 構成
Renderは認証と画面表示、Oracleはサンドボックス付きChromiumで承認済みHTTPSサイトの読み取り専用描画を担当します。初期許可先はexample.orgです。WebページのJavaScript、フォーム送信、ダウンロードは無効。URLは画面内の専用アドレス欄に表示され、Safari等の本物のURLはRenderのままです。

## デプロイ前の要件
RenderではPython Web Service、起動コマンド `python app.py`、ヘルスチェック `/health` を使用。BROWSER_MODE=render、BROWSER_PASSWORD（16文字以上）、ORACLE_BROWSER_TOKEN（ランダムな32文字以上）、ORACLE_BROWSER_URL（信頼済みHTTPS接続先）を設定。秘密情報はコミットしないこと。

Oracleでは専用の非特権ユーザーとChromiumのサンドボックスを利用し、保守されているPlaywrightをPython仮想環境に導入。BROWSER_MODE=oracle、ORACLE_BROWSER_TOKEN、APPROVED_HOSTS（管理者から明示的に許可された正確なホスト名）、PORT=18083を設定。Oracle側はローカルホストで待ち受ける。公開前に認証付きTLS入口と、プライベート・ループバック・リンクローカル・メタデータ宛のアクセスを防ぐ独立したネットワーク制御を用意し、リダイレクトも含めて検証する。アプリ内のURL制御だけで公開しないこと。

現時点は未デプロイの試作版。旧KazuPCやOracle版LINK BASE APIの停止、既存サービスへの影響確認、実機検証は別途必要です。
