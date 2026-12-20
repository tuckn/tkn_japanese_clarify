# Tkn Japanese Polish — AIが書いた日本語の文章を、別のモデルで読みやすくする

作業したAIエージェントや人が書いた文章は、書いた本人には通じても、背景を知らない人には読みにくいことがあります。経緯を知っているので、主語や目的語を省き、「これ」「前者」で済ませてしまうためです。

`tkn-japanese-polish` は、日本語のMarkdownを、その経緯を知らない別のモデルに渡し、読みやすい文章に直してもらうCLIです。省かれた主語・目的語を補い、長すぎる文や不自然な言い回しを直します。

次は、実際に整えた例です（2026-12-20、GitHub Copilot CLIの `gemini-4-neon`）。

| | 文章 |
| --- | --- |
| 整える前 | 正本を直したら、まず差を確かめる。`python tools/deploy.py --dry-run --diff` で出る。問題なければ配る。 |
| 整えた後 | 正本を修正したら、まず正本と配備先の差を確かめる。`python tools/deploy.py --dry-run --diff` を実行すると、正本と配備先の差が表示される。差に問題がなければ、正本を配備先へ配備する。 |

読みやすくする途中で内容が変わらないよう、次の仕組みがあります。

- **内容は足させない。** 補う言葉は、文章の中から読み取れるものに限ります。読み取れない所は直さず、「ここが分からない」という問いとして返してもらいます。問いは、読み手にも分かりにくい所の一覧として使えます。
- **変わっては困るものを、機械で比べる。** コード、リンク、数値、見出し、表、Frontmatterが元の文章と同じかを比べ、違いがあれば結果に示します。
- **元のファイルには書き込まない。** 整えた文章は、別のファイルに作ります。採るかどうかは、書いた人やAIエージェントが決めます。

このREADMEでは、整える前の文章を「下書き」、整える側のAIのCLIとモデルの組を「呼び方」と呼びます。

初めて使うときは「使い方」の「文章を整える」まで進めてください。送る前の確認、整えた文章の仕上げ、モデルの変更、呼び方の追加、結果の詳しい読み方は、その後にまとめました。

## 使い方

### インストールする

Python 3.11以上とuvを使います。このリポジトリのルートで次を実行します。

```shell
uv tool install .
tkn-japanese-polish --version
tkn-japanese-polish --help
```

コマンド名と [pyproject.toml](pyproject.toml) の版が表示されればインストールできています。開発中はインストールを省き、このリポジトリで `uv run tkn-japanese-polish` としても実行できます。

文章を整えるには、選んだ呼び方の外部CLIをPATHに置き、利用できるアカウントで認証しておきます。設定の確認、依頼のプレビュー、`check` は外部CLIなしで使えます。

| 呼び方 | 外部CLI | 初期モデル | 下書きと答え |
| --- | --- | --- | --- |
| `agy`（既定） | Antigravity CLI | `gemini-4-neon-high` | 作業用のファイルを読み、JSONの `response` と `conversation_id` を返す |
| `copilot` | GitHub Copilot CLI | `gemini-4-neon` | 依頼文に下書きを含め、標準出力のテキストを受け取る |

`agy` を使うなら設定ファイルは不要です。`copilot` を普段使うなら、`tkn-japanese-polish config init` で表示されたファイルの `default_provider` を `copilot` に変えます。1回だけ選ぶには `run` に `--provider copilot` を付けます。

### 文章を整える

整えたい文章 `draft.md` があるフォルダで、次を実行します。読み手と目的、文書の種類、変えてはいけない用語は、文書に合わせて置き換えます。用語がなければ `--terms "なし"` を指定します。

**実行すると、文章が、選んだ呼び方の外部のAIサービスへ送られます。** 送ってよい文章かを先に確かめてください。送る内容と費用を先に見たいときは、次の「送る前に、送信先と依頼文を確かめる」を先に行います。

```shell
tkn-japanese-polish run --draft draft.md --audience "初めて使う人が導入手順を知る" --document-type "READMEの章" --terms "CLI, uv" --work-dir ./polish-01
```

1,500字ほどの文章で1〜3分かかります。長い文章は、見出しの前で分けて同時に整え、元の順に戻します。終わると、まだないフォルダ `polish-01` が作られ、その中に次の2つができます。`draft.md` は変わりません。

| ファイル | 内容 |
| --- | --- |
| `polish-01/revised.md` | 読みやすく整えた文章 |
| `polish-01/questions.md` | 整える側が意味を取れなかった所の問い。なければ「なし」 |

標準出力には、結果のJSONが出ます。`status` が `ok` なら、コードやリンクなどは元の文章と同じです。`review` なら違いか、整えられなかった部分があり、`error` なら整えられていません（[処理と結果の読み方](#処理と結果の読み方)）。

`--work-dir` を省くと、OSの一時領域に実行専用のフォルダを作り、その場所をJSONの `workDir` に示します。どちらの場合も、後から読めるよう、実行後もフォルダを残します。もう一度実行するときは別の名前を使い、要らなくなった写しは削除してください。

### 送る前に、送信先と依頼文を確かめる

```shell
tkn-japanese-polish config list
tkn-japanese-polish run --draft draft.md --audience "初めて使う人が導入手順を知る" --document-type "READMEの章" --terms "CLI, uv" --dry-run
```

`config list` は、今の呼び方とモデル、各値の設定元を示します。`--dry-run` は送信もファイル作成もせず、各部分の `request`（依頼文）と `command`（実行するコマンド）を表示します。既定の作業フォルダは `<work-dir>` と仮表示します。下書きを依頼文に含める呼び方では、下書きも表示されます。

**送信前に呼び方とモデルを確認してください。** 実行したフォルダの設定では、既存の呼び方を選んだり、モデルを替えたりできます。実行コマンドの定義や規約フォルダの指定はできません。ユーザー設定と `--config` には信頼できる設定だけを使ってください。規約フォルダを許可すると、その中のほかのファイルも外部CLIから読める場合があります。送信内容、外部サービスの利用条件と費用も確認してください。

### 整えた文章を読み、仕上げる

整えた文章をそのまま使う前に、意味が変わっていないかを読んで確かめます。機械の比較は、言い換えによる意味の変化までは見ないためです。

1. JSONの `status` と `failedParts` を確かめます。`review` なら各部分の結果も調べます。
2. `questions.md` を読み、下書きと `revised.md` の差分を確認します。特に補った主語や目的語、否定、限定、固有名詞を確認します。必要な修正は `revised.md` に入れます。
3. 最後に修正後の文章をもう一度比較します。

```shell
tkn-japanese-polish check --draft draft.md --revised ./polish-01/revised.md
```

AIエージェントにこの手順を任せるときは、[Skill `polish-japanese-writing`](skills/polish-japanese-writing/) を使います。

## コマンド一覧

| コマンド | 動作 |
| --- | --- |
| `config init [--dry-run]` | [見本](src/tkn_japanese_polish/resources/config.example.yaml)をユーザー設定に作成。見本と同じなら `unchanged`、違えば上書きせず終了コード2。プレビューでは作成しない |
| `config list [--json]` | [設定](#設定)と設定元を表示。`run` と同じ設定の上書きも試せる |
| `run --draft FILE --audience TEXT --document-type TEXT --terms TEXT` | [依頼と比較](#処理と結果の読み方)を実行。`--dry-run` でプレビュー、`--work-dir DIR` で新規フォルダを指定 |
| `check --draft FILE --revised FILE` | 仕上げた文章を比較。ファイルは作成しない |
| `check --draft FILE --answer FILE --out-dir DIR` | 保存してある答えを分けて比較。下書きとは別のフォルダに文章と問いを新規保存 |

`check --answer` はテキスト、またはJSONの文字列 `response`・`result` を受け付けます。`=====REVISED=====`、`=====QUESTIONS=====`、`=====END=====` がこの順で1行ずつ必要です。前置きは無視し、目印の欠落・重複、空の文章、出力ファイルの衝突はエラーにします。

`run` と `check` の標準出力は常にUTF-8のJSON 1件です。`config` は通常は一覧、`--json` でJSONを出します。進捗や診断は標準エラーに出します。`-q` でエラーだけ、`-v` で診断も表示します。

## 設定

設定は次の順で重ね、後の指定を優先します。

1. パッケージの既定値
2. `~/.tkn/japanese_polish/config.yaml`
3. `./.tkn/japanese_polish/config.yaml`（実行したフォルダ。2と同じなら1回だけ）
4. `--config FILE`
5. `run` または `config list` の個別オプション

実行したフォルダから自動で読む設定（3）には、`default_provider`、`providers.<名前>.model`、`max_chars` などを指定できます。`providers.<名前>.command` と `rules_dir` があれば、空欄でも、後の設定で上書きしても、読み込み時にエラーになります。新しい呼び方を追加するときも、コマンドや規約フォルダを変更するときも、該当する項目はユーザー設定（2）か `--config` で指定するファイル（4）に置いてください。

設定ごとに検証してから重ねます。自動で探す設定はなくても使えます。明示したファイルがない場合、未知の項目、重複キー、型の違い、未対応の版はエラーです。各ファイルに `schema_version: "1.0.0"` が必要です。同じ1.0系の新しいパッチ版も読めます。`config list --json` の `loaded` に読み込んだパスと版、`sources` に各値の設定元が入ります。パスの `~` はホーム、相対パスはコマンドを実行したフォルダを基準にします。

| 項目 | オプション | 初期値と意味 |
| --- | --- | --- |
| `default_provider` | `--provider` | `agy`。今回選んだ名前は `provider` |
| `providers.<名前>.model` | `--model` | 選んだ呼び方のモデル。今回使う値は `model` |
| `max_chars` | `--max-chars` | 3,000字。節を分ける目安 |
| `jobs` | `--jobs` | 最大4部分を並行処理 |
| `timeout_seconds` | `--timeout-seconds` | 1回につき600秒 |
| `rules_dir` | — | 空欄。規約を置いたフォルダ |
| `rules_files` | `--rule` | `japanese-terms.md` と `markdown-style.md`。オプションは追加分のファイル名を1つずつ指定 |
| `providers` | — | [組み込みの呼び方](src/tkn_japanese_polish/resources/providers.yaml)。名前ごと、項目ごとに統合。リストは丸ごと置換 |

数値は正の整数です。`rules_dir` が未設定か存在しなければ規約の行と追加引数を省きます。フォルダがあるのに指定ファイルがなければ送信前に止まります。`input: file` の呼び方には規約のフォルダを見せ、`input: inline` の呼び方には、規約のファイルの中身を依頼文に貼って渡します（ファイルを読む権限は与えません）。どちらの呼び方でも、同じ規約に従わせるためです。貼る分だけ依頼文が長くなり、分けた部分ごとに送られます。

### モデルを替える、呼び方を足す

次のユーザー設定の例では `copilot` のモデルだけを上書きし、別の呼び方 `example` も追加します。モデル名と `example-cli` の引数は使うCLIに合わせてください。設定内容や引数が表示されるため、秘密情報は入れないでください。

```yaml
schema_version: "1.0.0"
default_provider: copilot
rules_dir: 'C:\path\to\rules'
providers:
  copilot:
    model: example-model
  example:
    model: another-model
    input: file
    command: [example-cli, --model, "{model}", --prompt, "{prompt}", "?--add-dir", "?{rules_dir}"]
    response_key: answer
    conversation_id_key: session
```

- `command` はシェルを通さずに実行する引数のリストです。先頭は実行ファイルです。Windowsでは `.exe` を使います。引数に `{model}` と `{prompt}` が必要です。`{work_dir}` はその部分専用のフォルダです。先頭に `?` を付けた引数は、規約を使うときだけ `?` を外して渡します。`{rules_dir}` はこの引数内で使えます。
- 実行ファイル名だけを指定すると、起動前にPATHを順に調べ、見つけたファイルを絶対パスで起動します。実行元と同じフォルダ、空の項目、相対パスは検索から除外します。見つからない場合は、PATHに信頼できるフォルダを絶対パスで追加するか、`command` でフォルダを含むパスを指定してください。明示した相対パスは実行元を基準にします。`--dry-run` は実行ファイルの検索を省きます。
- `input: file` は `request.md` を読む指示を、`input: inline` は、規約（あれば）と下書きを入れた依頼全文を `{prompt}` に入れます。Windowsで引用符を含めて32,767 UTF-16コード単位以上になる場合は送信前に停止します。`--max-chars` を下げるか、長い節をあらかじめ分けるか、貼る規約を減らしてください。
- `response_key` は標準出力のJSONから答えを取るキーです。省略すると標準出力をそのまま読みます。JSONの場合は `conversation_id_key` も設定できます。継承したキーを解除するには空欄にします。外部CLIの出力はUTF-8を想定します。

## 処理と結果の読み方

各部分のフォルダに `draft.md` と [ひな形](src/tkn_japanese_polish/resources/request-template.md)を埋めた `request.md` だけを置き、そこから外部CLIを呼びます。見出しの直前だけで分け、目安を超えた節はそのまま残します。各部分の答えを比較し、元の順に戻して全体でも比較します。部分の欠落や下書きの変更を検出したら結合を止めます。

| `status` | 終了コード | 次に確認すること |
| --- | --- | --- |
| `ok` | 0 | 機械比較で問題なし。問いや言い換えの意味は別に確認する。プレビューの場合は依頼内容だけを示す |
| `review` | 0 | 差異、警告、部分ごとの取り違えの疑い、または整えられなかった部分を確認する |
| `error` | 2 | `errors` を読む。全部分が失敗した場合は結合結果を作らない |

- `draft` は作業用の写し、`workDir` は実行フォルダ、`revised` と `questions` は結果ファイルの絶対パスです。`hasQuestions` は問いの有無を表します。
- `differences` はコード、リンク、数値、見出しの階層と数、表の行と列、Frontmatterの違いを `missing` と `added` で示します。`warnings` は長さの比 `lengthRatio` が0.7～1.3を外れた場合や、改行・BOMなどの注意点です。Markdownの全構文や文章の意味を保証するものではありません。
- `parts` は入力順です。呼び出しや答えの形式に問題があれば同じ呼び方とモデルで1回だけ再試行します。追加の費用がかかる場合があります。`attempts` は回数、`attemptErrors` は試行時のエラーです。2回とも失敗した部分は `status: error`、`fallback: true` とし、`failedParts` に名前を記録します。他に成功した部分があれば、失敗した部分は下書きのまま戻します。
- `provider`、`model`、`elapsedSeconds` は呼び方、指定したモデル、所要秒数です。会話IDが取れれば `parts[].conversationId` に入り、1部分なら全体の `conversationId` にも入ります。

### 外部CLIの失敗を調べる

`timeout_seconds` は試行ごとの制限です。時間切れになると、標準出力や標準エラーを引き継いだ子プロセスも含めて、その試行の処理を停止します。Windowsではジョブオブジェクト、POSIXでは同じプロセスグループに属するプロセスが対象です。

外部CLIが終了コード0以外で終わった場合や時間切れになった場合、取得できた標準エラーと標準出力の末尾をそれぞれ最大2,048バイト分、その試行のフォルダの `failure-*.log` に保存します。`parts[].attemptErrors` にログのパスがあれば、認証や利用制限などの詳しい理由をそこで確認できます。ログには下書きや秘密情報が含まれることがあるため、共有する前に内容を確認してください。

再試行では `retry/partNN/` に下書きと依頼文だけを用意します。初回のログは元のフォルダに残ります。外部CLIが下書きの写しや依頼文を変更した場合は処理を止めます。

## 更新と開発

このリポジトリを更新した後、ルートで `uv tool install --reinstall .` を実行します。旧スクリプトを直接呼んでいた場合は `run` と `check` に移行してください。AIエージェント用の [Skill](skills/polish-japanese-writing/) とCLIは別々に配布します。Skillの配布先を直接編集せず、このリポジトリの正本を更新します。[Skillの設計と経緯](skills/polish-japanese-writing/README.md)と[変更履歴](CHANGELOG.md)も参照してください。

```shell
uv run python -m unittest discover -s tests
uv run ruff check .
uv build
```

テストは一時ホームとローカルの偽のCLIを使います。実際の外部サービスの認証、モデルの提供状況、応答品質は検証対象に含めません。
