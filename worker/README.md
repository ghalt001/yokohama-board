# 端末間の時刻共有(Cloudflare)セットアップ

「終日/未定」に手入力した時刻を、PC・スマホなど別の端末とも共有するための小さな保存先です。
無料枠(1日10万リクエスト)で足ります。設定しなくてもボードは動き、その場合は端末ごとの保存になります。

画面の文言は Cloudflare の更新で多少変わることがあります。見当たらないときは近い名前の項目を探してください。

## 1. アカウントを作る
https://dash.cloudflare.com/sign-up からメールアドレスで登録します(クレジットカードは不要)。メール認証をしてください。

## 2. 保存用の入れ物(KV)を作る
1. 左のメニュー **Storage & databases → KV**(または **Workers KV**)を開き、**Create** / **Create a namespace**。
2. 名前に `yokohama-board-times` と入れて作成します。

## 3. Worker を作る
1. 左のメニュー **Workers & Pages → Create** → **Start with Hello World!** を選びます。
2. 名前を `yokohama-board` にして **Deploy**。
3. 完了画面の **Edit code** を押し、左のファイル(`worker.js`)の中身を **すべて消して**、このフォルダの `worker.mjs` の内容を貼り付け、右上の **Deploy** を押します。

## 4. 入れ物と合言葉を設定する
作った Worker の **Settings**(設定)を開きます。

1. **Bindings → Add → KV namespace**: Variable name は `BOARD_KV`(この通りに)、KV namespace は手順2で作ったものを選んで保存。
2. **Variables and secrets → Add**: Type は **Secret**、Variable name は `API_TOKEN`、Value は **32文字以上のランダムな英数字**(パスワード管理ツールなどで生成)。保存して、**Deploy** します。
   ※この値は次の手順でも使うので、メモしておいてください。

## 5. GitHub に2つ登録する
リポジトリの **Settings → Secrets and variables → Actions → New repository secret** で2つ追加します。

| Name | Secret |
|---|---|
| `SYNC_URL` | Worker の URL(例 `https://yokohama-board.あなたの名前.workers.dev`)。Worker の画面に表示されています。末尾の `/` は不要 |
| `SYNC_TOKEN` | 手順4の `API_TOKEN` と同じ値 |

## 6. 反映する
**Actions → daily-board → Run workflow**(date欄は空)。完了後にボードを開くと、日付の右に「同期: OK」と出ます。
「同期: できませんでした」と出る場合は、`SYNC_URL` / `SYNC_TOKEN` の値と、Worker 側の `BOARD_KV` / `API_TOKEN` の設定を確認してください(手入力した内容はその端末には保存されています)。

## 仕組みと注意
- 保存するのは「イベント名・開始/終了時刻・更新時刻」だけです。日付ごとに保存し、3日で自動的に消えます。
- 合言葉(`API_TOKEN`)を知っているページしか読み書きできません。合言葉は、パスコードで暗号化されたボードの中にだけ入っています。
- 同じイベントを複数の端末で変えた場合は、最後に変えたものが有効になります。
- 他の端末の変更は、ページを開き直す(または別のアプリから戻ってくる)と反映されます。
- ブラウザからの利用先は `https://ghalt001.github.io` に限定しています(別のユーザー名やサイトで使う場合は `worker.mjs` 冒頭の `ALLOWED_ORIGIN` を変更)。
