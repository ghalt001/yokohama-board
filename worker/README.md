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

---

# 毎朝の自動実行を Cloudflare から起動する(GitHub の予約実行が遅れる対策)

GitHub の予約実行は数時間(最大で十数時間)遅れることがあります。そこで、時刻どおりに動く Cloudflare から
GitHub に「ボードを更新して」と指示を送ります(手動で Run workflow を押すのと同じ扱いで、すぐ始まります)。
GitHub 側の従来の予約は、念のためそのまま残します。

## A. GitHub のトークンを作る(このリポジトリの実行権限だけ)
1. GitHub 右上のアイコン → **Settings** → 左メニューの一番下 **Developer settings** → **Personal access tokens** → **Fine-grained tokens** → **Generate new token**。
2. **Token name**: `yokohama-board-trigger`。**Expiration**: 最長(365日)。
3. **Repository access**: **Only select repositories** → `ghalt001/yokohama-board` だけを選びます。
4. **Permissions → Repository permissions → Actions** を **Read and write** にします(ほかは触りません)。
5. **Generate token** を押し、表示された `github_pat_…` をコピーします(この画面を閉じると二度と見られません)。

## B. Cloudflare に登録する
1. Worker の **Settings → Variables and secrets → Add**: Type **Secret**、Variable name `GH_TOKEN`、Value は手順Aのトークン。保存します。
2. **Edit code** で `worker.js` の中身を、この `worker.mjs`(更新版)の内容にすべて置き換え、**Deploy**。
3. Worker の **Settings → Trigger Events**(または **Triggers**)→ **Cron Triggers → Add** で次の2つを追加します(UTC表記で、日本時間の 3:10 と 4:40 に当たります)。
   - `10 18 * * *`
   - `40 19 * * *`

## C. 動いているかの確認
- 翌朝、GitHub の **Actions** に「Manually run by …」の実行が 3:10 ごろに出ていれば成功です(予約実行ではなく手動と同じ表示になります)。
- 2回目(4:40)は予備です。同じ内容でもう一度更新するだけで害はありません。

## トークンの期限が近づいたときのサイン
- ボードの一番上に、**期限の14日前から赤い枠**で「自動更新用のGitHubトークンの期限が近づいています(あとN日)」と出ます。
- 期限が切れた後や、起動の指示が失敗しているときも「自動更新の起動に失敗しています」と出ます。
- GitHub からも、期限が近づくと登録メールアドレス宛に通知メールが届きます。
- 作り直しは、手順A でトークンを新しく作り、手順B-1 の `GH_TOKEN` の値を新しいものに置き換えるだけです(Cron の設定は変更不要)。

## 取得代行(/proxy)と前回分の控え(/cache)

横浜武道館のサイトは GitHub のサーバーからのアクセスを 403 で断るため、次の順に取得します。

1. GitHub から直接取得
2. だめなら、この Worker の `/proxy` に取得を代行させる(許可しているのは `worker.mjs` の `PROXY_HOSTS` のサイトだけ)
3. それもだめなら、取れた日に `/cache` に保存しておいた前回分を使う(ボードに「前回分を表示しています」と警告が出る)

追加の設定は不要です(`API_TOKEN` と KV をそのまま使います)。`worker.mjs` を更新したら Cloudflare で Edit code → 貼り替え → Deploy してください。

## 武道館: PC から取得して送る(tools/push_budokan.ps1)

GitHub も Cloudflare も、武道館のサイトに 403 で断られることが分かりました(クラウド事業者のIPを断っていると思われます)。
そのため、日本の家庭用回線の Windows PC から武道館のページを取り、Worker の `/cache` に送ります。
ボードは、直接取れなかったとき、この控えを使います(控えが36時間より古いときだけ、画面に警告を出します)。

1. `tools` フォルダの `push_budokan.ps1` と `register_task.ps1` を、PC の同じフォルダに置く。
2. PowerShell で `setx BOARD_URL "https://yokohama-board.halt-c19.workers.dev"` と `setx BOARD_TOKEN "(API_TOKEN と同じ合言葉)"` を実行し、PowerShell を開き直す。
3. `powershell -ExecutionPolicy Bypass -File push_budokan.ps1` で1回試す(OK と出れば成功。ボードの作り直しも依頼される)。
4. `powershell -ExecutionPolicy Bypass -File register_task.ps1` で、毎日2:30とログオン時の自動実行を登録する。

ログは `%LOCALAPPDATA%\yokohama-board\push.log`。`/dispatch`(POST)は、送ったあとにボードを作り直させるための入口です。
