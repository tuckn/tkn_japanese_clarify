# Changelog

## Unreleased

- 書き方の規約の既定（設定の見本と、`rules_files` を書かないときの値）から `markdown-style.md` を外し、`japanese-terms.md` だけにした（2026-12-23。本人の決定）。規約は、分けた部分ごとに全文を送るため、入力の多くを占める。`markdown-style.md` の主な内容は見出し・リストの構造の決まりで、整える側には構造を変えさせないので、ほとんど役に立たない。`rules_files` を自分の設定に書いている場合は、変わらない。`rules_dir` だけを書いていて、これまでどおり従わせたい場合は、`rules_files` に `markdown-style.md` を足すか、`--rule markdown-style.md` を付ける。

## 0.3.0 - 2026-12-22

ツール・Skill・リポジトリの名前を、`polish` から `clarify` に改めた（本人の決定）。このツールの主な働きは、省かれた主語・目的語を補い、背景を知らない人にも分かる文章にすることで、文章全体を洗練する意味の `polish` とは合わないため。文章の整え方と、引数・出力・設定の項目は変わらない。**前の名前では動かない。** 0.2.0以前の記録には、前の名前をそのまま残した。

| 対象 | 前の名前 | 新しい名前 |
| --- | --- | --- |
| リポジトリ・Pythonのパッケージ | `tkn_japanese_polish` | `tkn_japanese_clarify` |
| CLI | `tkn-japanese-polish` | `tkn-japanese-clarify` |
| Skill | `polish-japanese-writing` | `clarify-japanese-writing` |
| ユーザー設定 | `~/.tkn/japanese_polish/config.yaml` | `~/.tkn/japanese_clarify/config.yaml` |
| 実行したフォルダの設定 | `./.tkn/japanese_polish/config.yaml` | `./.tkn/japanese_clarify/config.yaml` |

前の版を使っていた場合は、次の順に移す。

1. `uv tool uninstall tkn-japanese-polish` で前のCLIを外し、このリポジトリのフォルダで `uv tool install .` を実行する。
2. 設定のフォルダの名前を、`japanese_polish` から `japanese_clarify` に変える。中身はそのまま使える。前の場所の設定は読まない（エラーにもならず、設定がないときと同じに動く）。
3. 配ったSkill `polish-japanese-writing` を消し、`clarify-japanese-writing` を配る。このSkillはCLI 0.3.0以上が要る（`requires-cli-tkn-japanese-clarify: ">=0.3.0,<0.4.0"`）。

## 0.2.0 - 2026-12-21

これまでの変更は、版の番号を0.1.0のまま変えずに入れていた。引数と設定の形が変わっているので、版を上げて見分けられるようにした。

- Skill `polish-japanese-writing` が前提にするCLIの版を、`SKILL.md` のFrontmatterの `metadata` に `requires-cli-tkn-japanese-polish: ">=0.2.0,<0.3.0"` と書いた（本人の決定）。AIエージェントは、使う前に `--version` で版を確かめる。CLIがない・下限より古い・設定の版か項目の誤りで止まるときは、設定を書き換えず、元の文章のまま進めて本人に伝える。上限以上なら、使ったうえで、Skillの写しが古いかもしれないと伝える。このSkillはCLI 0.2.0が要るので、CLIを先に入れ直してから、Skillを配り直す。
- 設定の `schema_version` の誤り・書き忘れか、知らない項目で止まったとき、結果に `config_errors` を加えた。理由（`code`）、設定ファイル（`path`）、知らない項目の名前（`key`）、読める版の範囲（`supported_schema_versions`）を、エラーの文を読み解かずに確かめられる。`errors` と終了コード（2）は変わらない。
- `config list` に `supported_schema_versions`（このCLIが読める設定の版の範囲。今は `>=2.0.0,<2.1.0`）を加えた。
- CLIの版がSkillの宣言の範囲に入ることを、テスト（`tests/test_skill.py`）で確かめるようにした。`AGENTS.md` のテストを流す決まりに、`SKILL.md` を加えた。
- 整える側のAIを、特定のモデルに限らない形にした（2026-12-21。本人の決定）。AIの呼び出しを、自作のコードから共通のパッケージ [Tkn GenAI Bridge](https://github.com/tuckn/tkn_genai_bridge) に替え、Codex、Claude Code、GitHub Copilot、Antigravity、Ollama、Azure OpenAIを、同じ書き方で選べるようにした。最初に選んだモデル以外でも、日本語の能力はそれほど低くないと分かったため。**前の設定とは互換性がない。**
  - 設定の形を `schema_version: "2.0.0"` にした。`default_provider` は `genai_profile` に、`providers` は `genai_profiles` に、`timeout_seconds` は接続先ごとの項目に変わった。`1.0.x` の設定は、直し方を示して止まる。移し方は、READMEの「前の形の設定から移す」にある。
  - 既定の接続先をなくした。文章の送り先は使う人が選ぶ。設定にも `--genai-profile` にもなければ、`run` は送る前に止まる。
  - 引数 `--provider` を `--genai-profile` に替え、`--reasoning-effort` を足した。
  - 整える側のAIに、利用者が外部CLIに書いた共通の指示書とSkillの一覧が渡らないようにした（Bridgeの修正による）。組み込みの `codex-default` は、そのためにCodexの隔離した呼び方（`cli.codex_isolated: true`）を使う。前の `agy`・`copilot` の呼び方では、外部CLIによっては、これらが渡っていた。
  - 書き方の規約は、どの接続先にも、全文を依頼文に貼って渡す。前の `agy` のように、規約のフォルダを読ませることはしない。
  - 整える側の答えを、目印の3行で区切る形からJSON（`revised`・`questions`）に変えた。`check --answer` が読むのも、この形のJSONになった。元の文章に `=====REVISED=====` などの行があっても、整えられる。問いは、箇条書きで `questions.md` に入る。
  - 結果のJSONから `conversationId` と、`--dry-run` の `command` をなくし、`genaiProfile` と、部分ごとの `responseModel` を足した。トークンの数などの記録は、部分のフォルダの `generation-*.json` に残す。
  - 外部CLIの引数を設定に書く機能（`command`・`input`・`response_key`・`conversation_id_key`）をなくした。
  - 依頼文を外部CLIの引数に入れなくなったので、Windowsの引数の長さの上限で止まることがなくなった。
  - 実行したフォルダの設定でできることを、接続先を名前で選ぶことと、既にある接続先の `model`・`reasoning_effort`・`timeout_seconds` を変えることに絞った。
  - Skill `polish-japanese-writing` を、上の変更に合わせた。新しいSkillは `--genai-profile` を使うので、CLIを先に入れ直し、設定を書き直してから、Skillを配り直す。
  - READMEなどで「プロバイダー」と呼んでいたものを、「接続先」と呼ぶことにした。
- 整える前の文章を「元の文章」、`agy`・`copilot` などの呼び出し先を「プロバイダー」と呼ぶように改めた（本人の決定）。前の「下書き」は、公開済みの文章には使えないように読め、「呼び方」は、名前の意味にも取れたため。README、Skillの文書、`AGENTS.md`、`--help`、エラーと注意の文言をそろえた。
  - 引数 `--draft` を `--source` に改めた。前の `--draft` も、同じ意味で使える。
  - 作業フォルダの中のファイル名 `draft.md`、結果のJSONのキー、整える側への依頼文は変えていない。
  - 新しいSkillは `--source` を使うので、CLIを先に入れ直してから、Skillを配り直す。
- `AGENTS.md` の、テストを流す決まりを、変えたファイルで分ける形に直した（本人の決定）。`src/`・`tests/`・`pyproject.toml`・`uv.lock` を変えたら流し、`src/` の外のMarkdownの文書だけの変更では流さない。前の「CLIかSkillの文書を変えたら」は、READMEだけの直しでも流すように読めたため。
- READMEの冒頭で、整える側を「別のAIモデル」と呼ぶのをやめた（本人の指摘）。元の文章を書いたのが人でも、どのAIでも使えるためである。READMEのタイトルを「日本語の文章を読みやすくする」に改め、`--help` の `run` の説明とパッケージの説明も「外部のAI」に合わせた。大事なのは、整える側が、文章の書かれた経緯を知らないことである。CLIの動きは変わらない。
- 下書きに、答えの目印（`=====REVISED=====`・`=====QUESTIONS=====`・`=====END=====`）と同じ文字だけの行があるとき、`run` が、送る前に行番号を示して止まるようにした（2026-12-20。`--dry-run` でも止まる）。前は、その行を答えの目印と取り違え、2回送っても整えられなかった。止まったら、その行を文中のコードにするなどして書き換える。
- READMEの全体を書き直した（2026-12-20。本人の依頼）。CLIの実装と同時に書いた説明は、1文に条件を詰め込んでいて、初めて読む人には追いにくかったため。前半の、目的から入る構成と実例は残した。「整える側のAIを用意する」「書き方の規約に従わせる」「整えられなかった部分を調べる」などの節を分け、設定の項目と結果の読み方を表にした。動作を確かめたのがWindowsだけであることも書いた。旧スクリプトからの移行の案内は、READMEから外した（下の項目にある）。CLIの動きは変わらない。
- READMEの前半を、目的（AIが書いた日本語の文章を読みやすくする）から入る構成に直した（2026-12-20。本人の指摘）。タイトルを改め、整える前・後の実例を足し、「使い方」を「インストールする → 文章を整える → 送る前に確かめる → 整えた文章を読み、仕上げる」の順にした。下書きとの比較は、読みやすくする途中で内容が変わらないための仕組みとして説明する。CLIの動きは変わらない。
- 下書きを依頼文に入れる呼び方（`input: inline`。組み込みでは `copilot`）でも、書き方の規約に従わせるようにした（2026-12-20。本人の決定）。`rules_dir` があれば、`rules_files` と `--rule` のファイルの中身を、依頼文の下書きの前に貼る。前は、この呼び方では規約を渡さなかった。同じモデルでも、呼び方によって言葉づかいが変わるのを避けるため。依頼文が規約の分だけ長くなる（2つの規約で、入力が約20,400から約25,100トークン）。規約のファイルがない・UTF-8でない・埋め込み用の目印の行を含むときは、送る前に止まる。
- Skill `polish-japanese-writing` を、CLIを前提にした手順に書き直した（2026-12-20。本人の決定）。作業したAIは、`run` で整えさせ、差分と問いを読んで直し、`check` でもう一度比べる。`SKILL.md` から、モデルと呼び方の名前、配るときに値を入れる目印（`{{model:…}}`・`{{path:…}}`）をなくした。CLIがないときは、下書きのまま進めて本人に伝える。
- 途中で続けられないエラー（下書きや依頼文が変わった、など）が起きたら、まだ始めていない部分を外部CLIへ送らないようにした。
- 見出しの直後（空行なし）に書いた、インデントのコードブロックも比べるようにした。
- 外部CLIを名前だけで指定した場合は、実行元と同じフォルダや相対パスをPATHの検索から除外し、同名の実行ファイルを誤って起動しないようにした。フォルダを明示した場合の扱いは従来どおり。
- 時間切れのときに、外部CLIの出力を引き継いだ子プロセスもまとめて停止するようにした。子プロセスの終了待ちで再試行が遅れる問題を修正した。
- 箇条書きの段落が字下げなしで続いたとき、その後の字下げした本文をコードと誤判定する問題を修正した。
- 実行したフォルダから自動で読む設定に `providers.<名前>.command` や `rules_dir` がある場合は停止する。外部コマンドと規約フォルダの指定はユーザー設定か `--config` で指定するファイルに移す。
- 外部CLIがログを残しても、新しいフォルダでその部分を再試行できるようにした。異常終了や時間切れで取得できた出力の末尾は試行ごとのログに残し、`attemptErrors` に保存先を示す。
- 箇条書き内の字下げした段落をコードと誤判定する問題と、`run`・`check` の引数に `config` があると引数エラーがJSONで出ない問題を修正した。
- 下書きの分割、依頼の作成、外部CLIの並列実行、比較、結合を `tkn-japanese-polish run` にまとめた。PowerShell 7で手順を組み立てる必要がなくなった。失敗した部分は1回だけ再試行し、一部だけ失敗したら、その部分を下書きのまま残して `review` で知らせる。
- `config init` と `config list` を追加した。`agy` と `copilot` を選べる。`~/.tkn/japanese_polish/config.yaml` などでモデルと呼び方を変更・追加できる。`--dry-run` で送信前の依頼とコマンドを確認できる。
- 依頼のひな形とSkill内のスクリプトをPythonパッケージに移した。旧スクリプトを使っていた場合はCLIをインストールし、処理全体には `run`、答えの取り出しや手直し後の比較には `check` を使う。出力先に同名ファイルがあれば上書きせずに止まる。
- 比較で見落としていたインデント付きコード、小数点で始まる数と指数表記、省略形式の参照リンク、字下げした見出し、区切りのない表の行、単一引用符・括弧で題を囲んだリンク、リンク先を次の行に書いた参照定義、空または末尾改行のないFrontmatterを扱えるようにした。文章の前後の空行も答えから取り出すときに保つ。

- リポジトリを作った（2026-12-20。本人の決定）。日本語の文章の下書きを別のモデルに整えさせるSkill `polish-japanese-writing` の正本を、リポジトリ `tkn-agent-harness` の `user/skills/polish-japanese-writing/` から、このリポジトリの `skills/polish-japanese-writing/` へ移した。テスト `tests/test_polish_japanese_writing.py` も移した。
  - 始めたときの中身：`SKILL.md`（下書きを書く、依頼を用意する、整えさせる、機械で比べる、読んで採る、本人に伝える手順）、`references/request-template.md`（整える側への依頼のひな形）、`scripts/check_polish.py`（答えを分け、下書きと比べる）、`scripts/split_draft.py`（長い下書きを分け、1つに戻す）。スクリプトは、Pythonの標準ライブラリだけで動く。
  - 理由：手順が特定のモデルによらず、ほかの人にも使えそうなため。この後、決定論的な処理をCLIへ移し、整える側のモデルと呼び方を設定ファイルで替えられるようにして、Antigravity CLIのない環境（GitHub Copilot CLIなど）でも使える形にし、準備ができたら公開する。
  - 影響：Skillの手順・依頼のひな形・スクリプトは、移す前と同じ（AIエージェントへ配る中身は変わらない）。Skillの `README.md`（配らない）は、`tkn-agent-harness` のファイルを指す所にリポジトリの名前を足し、移したことを書き足した。各AIエージェントへ配るのは、前と同じく `tkn-agent-harness` の `tools/deploy.py` で、このリポジトリのcloneから読む。Skillを直すときは、このリポジトリで直す。
  - `tkn-agent-harness` での、移す前の変更の履歴は、そのリポジトリのGitの履歴とCHANGELOGにある（このリポジトリには持ち込んでいない）。
