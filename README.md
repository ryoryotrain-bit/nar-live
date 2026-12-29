# 地方競馬 ライブビューアー（全15場対応・毎日自動更新）

スマホブラウザでブックマーク1タップから使える、地方競馬（NAR）全15場の公式YouTubeライブを
まとめて見られる静的1ページです。GitHub Pages（無料・https）で公開し、GitHub Actions が
毎日 `data/today.json` を自動更新します。

## できること

- 当日開催している場の**タブ**（当日開催場だけ自動表示）＋ **16:9 の YouTube 埋め込みプレーヤー（上部カードにsticky固定）**
  - 上部カードのヘッダー：場名（LIVE赤ドット）＋ **SPAT4 ↗**（白系ボタン）＋ **YouTube ↗** ＋ サブ配信チップ＋「映像を隠す」トグル
  - 1行サブタイトル：`4R 12:10 レース名・あと1分`（選択中レースのカウントダウンに連動）
  - 映像の直下に **1R〜12R のレース切替チップ**（発走済みは薄め＋取り消し線、次レース／選択中は黄色系ハイライト）。タップすると下のインライン出馬表が切り替わり、映像はその場のまま途切れない
- **インラインL3指数出馬表（映像の下・デフォルト表示）**：
  - ヘッダーに `出馬表 {場} {R}R {レース名}` ＋ 距離/発走/頭数 ＋「次レース」バッジ ＋「予想隊列」開閉 ＋「コンパクト表 ⇔ カード詳細」切替
  - **コンパクト縦表**（枠・馬番・馬名＋性齢・騎手/斤量・総合・追走・L3）。3指数トップはライト `#A00000`／ダークは明るい赤 `#ff6b6b`。行タップで過去走・調子・偏差値・オッズ・補正内訳をアコーディオン展開
  - 予想隊列（ハナ・好位・中団・後方＋想定ペース）はボタンでいつでも展開。カード詳細に切り替えると従来の馬カード表示
  - 下部タブ「この場の出馬表 ⇔ 全場タイムテーブル」で、従来の全レース一覧（これからのみ・発走時刻順・★気になる・L3出馬表ボタンの全画面シート）もそのまま使える
- **「次に発走するレース」の秒単位カウントダウン**（JST）
- **自動切替（発走3分前）トグル**（デフォルトOFF・localStorage保存）
- **サブ配信チップ**（大井「ウマきゅん」、園田「HUK CAMPUS LIVE」、高知「ヨルノヲケイバ」など）
- **「これからのみ」** と **「★気になるのみ」** の絞り込み（★は行ごとの ☆ で登録、localStorage保存）
- **「映像を隠す／表示」**（プレーヤーを畳んでレース一覧を広く見る）
- 常設の **赤い「YouTubeアプリで開く」ボタン** ＋ **「公式 地方競馬ライブ」ボタン**（動画なし・配信前・埋め込み不可のときも安心）
- **SPAT4 直リンクボタン**（上部ツールバー・フッター・出馬表ビュー内。`https://www.spat4.jp/`）
- **L3指数出馬表ビューア**：データがあるレース行に「L3 出馬表」ボタン。タップするとそのページのまま全画面シートで
  スマホ縦画面に最適化したL3指数出馬表（馬番・馬名・騎手・斤量・性齢・枠色・人気/単勝・総合指数＋素点/補正・
  追走指数・Best3/L3・偏差値・調子・脚質・予想隊列（ハナ/好位/中団/後方）・想定ペース・過去走）を開く。
  3指数トップ（総合＝指数の大数字／追走＝「追」バッジ／L3＝小数字）は深い赤 **`#A00000`** で強調。
  馬番順⇔指数順の切替、前後のレース移動、データ鮮度ラベル、東京大賞典などの注記つき。
- **合言葉ロック（AES-256-GCM / Web Crypto API）**：`data/auth.json` が `enabled: true` のとき、起動時に
  合言葉ゲートを表示。正しい合言葉のときだけブラウザ内で復号して表示する（「この端末に記憶」で localStorage 保存、
  ツールバーの「🔒 ロック」で解除情報を消して再ロック）
- 更新時刻表示（ヘッダー・フッター）、5分ごとに `today.json` を自動再確認
- スマホ縦（375〜430px）で横スクロールなし、ライト/ダーク自動対応

## ディレクトリ構成

```
（リポジトリのルートにこの中身をそのまま置く）
├── index.html                        # ビルド不要の静的1ページ（data/today.json を fetch）
├── data/
│   ├── today.json                    # 当日の開催場・全レース・YouTube配信情報（自動生成）
│   ├── updated_at                    # 最終更新時刻（ISO 8601 / JST）
│   ├── auth.json                     # 合言葉ロックの有効フラグ（enabled:false=平文公開）
│   ├── today.enc.json                # （ロック有効時のみ）today.json の暗号文
│   └── l3/
│       ├── 2026-12-29.json           # L3指数出馬表ビューア用データ（CSVから変換）
│       └── 2026-12-29.enc.json       # （ロック有効時のみ）暗号文
├── scripts/
│   ├── update_today.py               # 毎朝自動実行する更新スクリプト（Python標準ライブラリのみ）
│   ├── build_l3_json.py              # L3指数出馬表CSV → data/l3/{date}.json 変換＋today.jsonにhas_l3付与
│   ├── encrypt_data.py               # 合言葉ロック暗号化／復号（AES-256-GCM / PBKDF2 100,000回）
│   └── manual_streams.example.json   # 緊急時の手動指定サンプル（任意）
├── .github/workflows/update.yml      # GitHub Actions（07:30 / 10:30 / 14:35 JST ＋ 手動実行）
├── .nojekyll                         # GitHub Pages で Jekyll 処理をスキップ（空ファイル）
└── README.md
```

## セットアップ（GitHub Pages 公開まで）

1. GitHub で新しいリポジトリを作る（無料プランの Pages は**公開リポジトリ**で利用可）。
   - このページに出るのは地方競馬の**公開情報だけ**（レース名・発走時刻・公式YouTubeの公開動画）です。個人情報は含みません。
2. このディレクトリの中身（`index.html`, `data/`, `scripts/`, `.github/`, `README.md`）を
   リポジトリのルート（`main` ブランチ）にそのまま push する。
   ```
   git init
   git add -A
   git commit -m "初回コミット"
   git branch -M main
   git remote add origin https://github.com/<ユーザー名>/<リポジトリ名>.git
   git push -u origin main
   ```
3. リポジトリの **Settings → Pages → Build and deployment → Source: Deploy from a branch**
   で `main` / `/ (root)` を選んで Save。
4. 数十秒〜数分後、`https://<ユーザー名>.github.io/<リポジトリ名>/` で公開される。
   スマホで開いてブックマーク（ホーム画面に追加）すれば毎日1タップで使える。
5. **Actions の書き込み権限**：`Settings → Actions → General → Workflow permissions` が
   「Read and write permissions」になっていることを確認（ワークフロー側にも `permissions: contents: write` を指定済み）。
   自動コミットの push が 403 で失敗する場合はここを確認する。

## 自動更新のしかた

`.github/workflows/update.yml` が次の時刻（JST）に `python3 scripts/update_today.py` を実行し、
`data/today.json` か `data/updated_at` に変更があれば自動コミット＆pushします。

| JST | UTC (cron) | 目的 |
|---|---|---|
| 07:30 | `30 22 * * *` | 朝いちばん：当日の開催場・全R・予約済み配信IDの取得 |
| 10:30 | `30 1 * * *` | 午前開催のライブID確定・状態更新（LIVE / 予定） |
| 14:35 | `35 5 * * *` | 昼開催・ナイター開始前のライブID確定 |

- ※ GitHub Actions の cron は混雑時に数分〜10分ほど遅れることがあります。
- ※ ページは開いている間 **5分ごとに `today.json` を再取得**するので、更新されると自動で反映されます。
- **手動更新**：GitHub の Actions タブ → 「Update NAR live data (today.json)」→ Run workflow。
  ローカルなら `python3 scripts/update_today.py`（その日の JST 日付で更新）。
  日付を指定するときは `python3 scripts/update_today.py --date 2026-12-29`。

## `scripts/update_today.py` の仕組み

- **標準ライブラリのみ**（`urllib` / `zipfile` / `csv` / `json`）。追加インストール不要。
- **レース情報**：地方競馬全国協会 `keiba.go.jp` の月別レース情報CSV（ZIP）を取得し、当日（JST）の
  全レース（発走時刻・レース名・距離・頭数・競走種類）を抜き出す。
  競馬場名の表記は「帯広ば」→「帯広」に正規化。
- **ライブ配信**：地方競馬 全15場の公式YouTubeチャンネル辞書を持ち、当日開催している場の
  チャンネルの `/streams` ページ（＋必要なら `/live`）から当日の配信を検出する。
  - タイトルの日付表記（`2026/12/29`・`2026年12月29日`・`12月29日`・`12/29`・`R8.12.29` など）で当日分を判定
  - いま「視聴中（LIVE）」の配信はタイトルに日付がなくても当日扱い
  - `/streams` 上位30件に無い場合（名古屋など将来の予約が大量にあるチャンネル）は `/live` から補完
  - 状態：`live`（LIVE中）/ `upcoming`（配信予定・`start_time` 付き）/ `none`（配信なし・終了後は `ended: true`）
  - メイン配信とサブ配信（トーク番組など）はタイトルのキーワードで振り分け
- **フォールバック**：どこか1場の取得が失敗しても全体は落ちない。
  - その場は**前回の `today.json`（同じ日付）**の結果を引き継ぐ（`carried_over: true`）
  - それも無ければ `status: "none"` として公式ライブリンクだけ残す
  - `scripts/manual_streams.json`（任意、形式は `manual_streams.example.json` 参照）に
    手動指定があれば最優先で採用する

### 取得した配信が自動検出されないとき（緊急時の逃げ道）

YouTube側の表示変更や bot 判定で自動検出が空になった場合は、`scripts/manual_streams.json` に
その日・その場の `video_id` を書いてコミットすれば、次の実行（または手動 Run workflow）から反映されます。

```json
{
  "2026-12-29": {
    "大井": { "video_id": "xxxxxxx", "title": "動画タイトル", "status": "live" }
  }
}
```

## 公式YouTubeチャンネル辞書（15場）

| 場 | チャンネルID | 備考 |
|---|---|---|
| 帯広 | `UCyjlxPcoYAbpwlr5wjUA_5g` | ばんえい十勝【公式】 |
| 門別 | `UC6tQosgNJOmZUGmtkSvI6zA` | 【公式】ホッカイドウ競馬チャンネル |
| 盛岡・水沢 | `UCVMhQ20_Y0vseUV7doOotwg` | 岩手競馬（盛岡・水沢で共通） |
| 浦和 | `UCdtB0m4BIjadiqV3C0Vi9SQ` | 浦和競馬【公式】 |
| 船橋 | `UCfnIcvhLkVVCTd86yemmGnQ` | 船橋競馬場 |
| 大井 | `UCPSZn8iMXln9o89SpmeJ6wg` | TCK 東京シティ競馬【公式】 |
| 川崎 | `UCF7v-dGy_jQ_7bOi7oab2PA` | 【公式】川崎競馬 |
| 金沢 | `UCMRX5ABMJWPR6aWlyZYeKog` | 金沢競馬【公式チャンネル】 |
| 笠松 | `UCmPuLUWCwfAW99ezdCj6ayQ` | 笠松けいばレース映像配信チャンネル |
| 名古屋 | `UCuAGB0_QDb68etl8v-JcSzA` | 金シャチけいば情報 |
| 園田・姫路 | `UCo3pBlg2U4Bu-n7UefYI45g` | 兵庫アーバン競馬(HUK)園田競馬場•姫路競馬場（共通） |
| 高知 | `UCwGgMN7UlYobxOzIpknGo-A` | 高知けいば |
| 佐賀 | `UCzsYglP_Q86IKATJ0cU-XDw` | sagakeiba official |

※ チャンネルIDは `scripts/update_today.py` の `TRACK_DEFS` で変更できます。

## `data/today.json` の主な項目

```
date            "2026-12-29"            対象日（JST）
date_label      "12/29（火）"
updated_at      "11:43"                 最終更新（JST）
generated_at    ISO 8601（JST）
track_order     ["水沢","園田", ...]     当日開催場（第1Rが早い順）
total_races     71
tracks          { 場名: { racing, slug, channel_id, channel_name, channel_url,
                         streams_url, live_url, official_live_url,
                         video_id, title, status, ended, start_time, viewers,
                         sub_streams: [{label, video_id, title, status, ended, start_time}],
                         has_l3, l3_races: [1..12],
                         races: [{id, track, r, time, mins, name, dist, surface, heads, kind, has_l3}] } }
l3              { has_l3, date, file: "l3/2026-12-29.json", generated_at, tracks: { 場名: {races, freshness, built} } }
                ※今日は 大井・高知・水沢・園田 の48Rに has_l3 が付く（build_l3_json.py が付与）
```

## L3指数出馬表（`scripts/build_l3_json.py`）

`keiba/nar_l3/` にある `{日付}_{場}_*L3指数出馬表.csv`（例: `2026-12-29_大井_全12R_L3指数出馬表.csv`）を読み、
`data/l3/{日付}.json` を作って `data/today.json` に `has_l3` フラグ（tracks[t].has_l3 / races[].has_l3 / l3 メタ）を付けます。

```bash
python3 scripts/build_l3_json.py --date 2026-12-29
# → data/l3/2026-12-29.json と data/today.json の has_l3 を更新
```

- データ鮮度ラベル（場ごとの「12/27確定分まで反映（12/28の結果は未反映）」等）とレース注記は
  `build_l3_json.py` の `DAY_META` にまとめてあります（新しい日付を追加するときはここに書く）。
- 予想隊列（ハナ・好位・中団・後方）と想定ペースは `nar_l3/formation.py` と同じ判定ロジックを移植して計算。
- 3指数トップの印（`top_idx` / `top_follow` / `top_l3`）は実測値のある馬だけが対象（JRA仮評価・指数なしは除外、同値タイは全部）。
- `update_today.py` は同じ日付の前回 `today.json` から `l3` / `has_l3` を引き継ぐので、
  07:30/10:30/14:35 の自動更新でフラグが消えることはありません。
- 新しい日のCSVを作ったら、その日のぶんを `build_l3_json.py --date YYYY-MM-DD` で変換してコミットします。

## 合言葉ロック（`scripts/encrypt_data.py`）

`data/auth.json` の `enabled` が合言葉ゲートのON/OFFです。

- **平文公開（いまの状態）**：`data/auth.json` は `{"schema":1,"enabled":false,...}`。ゲートは出ません。
- **ロックを有効にする**（合言葉を決めたあと）:
  ```bash
  NAR_LIVE_PASSCODE='合言葉' python3 scripts/encrypt_data.py
  # → data/today.enc.json・data/l3/*.enc.json を作成し、auth.json を enabled:true に。平文 today.json / l3/*.json は削除
  ```
- **平文に戻す**（開発・確認用）:
  ```bash
  NAR_LIVE_PASSCODE='合言葉' python3 scripts/encrypt_data.py --decrypt
  # → 平文を復元し、encファイルを削除、auth.json を enabled:false に戻す
  ```
- **状態確認**：`python3 scripts/encrypt_data.py --status`
- 暗号仕様：PBKDF2-HMAC-SHA256（100,000回、salt 16byte）→ AES-256-GCM（IV 12byte、AAD に `today.enc.json` 等の相対パス）。
  合言葉はサーバーに送信されず、ブラウザの Web Crypto API で復号します（https または localhost で動作）。
- 「この端末に記憶する」をチェックすると、導出した鍵だけを localStorage（`narlive_key_v1`）に保存します。
  ツールバーの「🔒 ロック」で保存鍵を削除して再ロックできます。
- **GitHub Actions でロックを維持する**：リポジトリの Secrets に `NAR_LIVE_PASSCODE` を登録すると、
  ワークフローが「既存 enc を復号 → update_today.py → 再暗号化」を順に行い、暗号文だけをコミットします
  （Secret 未登録なら従来どおり平文のままです）。

## 注意事項

- 発走時刻・レース名・頭数は地方競馬全国協会の発表値（CSV）由来です。変更・取消は主催者公式で確認してください。
- 配信はタイムラグがあります。馬券購入は余裕をもって。
- 場や時間帯によっては公式YouTubeライブがまだ作成されていない／配信されないことがあります（その場合は「配信なし」表示＋公式ライブへのリンク）。
- YouTube 側の仕様変更や bot 判定で自動検出が空になることがあります。その場合も画面は壊れず、赤い「YouTubeアプリで開く」ボタンから各チャンネルのライブページを開けます。
- ローカルで `index.html` を直接開く（`file://`）と YouTube 側の制限で埋め込みが「エラー153」になることがあります。**GitHub Pages（https）経由**で開いてください。ローカル確認は `python3 -m http.server 8000` でディレクトリを配信して `http://localhost:8000/` を開くのが確実です。
