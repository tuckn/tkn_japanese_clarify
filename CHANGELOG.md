# Changelog

## Unreleased

公開に向けて、ライセンスと文書を整えた。CLIの動き、引数、設定は変わらない。

- ライセンスをMITにした。`LICENSE` を、リポジトリの直下とSkillのフォルダに置いた。Skillのフォルダだけを写して使うときは、一緒に写す。
- READMEのインストールと更新の手順を、GitHubから直接入れる形にした。Skillの入れ方とライセンスの節を足した。
- READMEを、AIエージェントに頼む人が先に読む順（できること、Skillの使い方、CLIの説明、導入と更新）に組み直した。CLIを直接動かす手順は「CLIの説明」に、結果の読み方は「保存構造・処理の詳細」に移した。頼み方の例、頼んだ後に起きること、設定ごとに変わること、作業フォルダに残るものの説明を足した。AIエージェントが、採った文章を元のファイルに反映することも書いた。
- READMEの文章を、このリポジトリのSkillで整えた。省かれていた主語や目的語を補い、整えられなかったときの進め方や `max_chars` の働きなど、あいまいだった説明を書き直した。手順と設定の内容は変わらない。
- READMEの設定項目、既定値、コマンドの例、YAMLの例が実装と一致することを、テストで確かめるようにした（`tests/test_readme.py`）。食い違うとテストが失敗する。
- Skillの説明（`description`）の、使わない場面の「ActionのLogの行」を、どの利用者にも通じる「作業記録の短い行」に直した。
- README・CHANGELOG・`AGENTS.md`・Skillの `README.md` から、作者の環境だけの事情を外した。Skillの `README.md` の決まりの経緯は、使う人に要る理由だけにまとめた。

## 0.5.1 - 2026-12-23

Frontmatterを接続先へ送らないようにした。整える対象ではないのに、ファイルのパスやIDなどが外部へ渡っていたため。0.5.0では、参照用の文章として、ほかの部分にも付いて送られていた。

- `title` と `description` があれば、その2つだけを、主語や用語を読み取るための参考情報として依頼文に入れる。`--context` のファイルのFrontmatterも同じに扱い、元の文章にない方をそこから補う。
- 整えた文章には、元の文章のFrontmatterをそのまま付ける。整える側がFrontmatterを変えることはなくなった。
- FrontmatterをYAMLとして読めないときは、警告を出し、`title` と `description` も送らない。
- `max_chars`・`context_max_chars` の文字数に、Frontmatterを数えなくなった。
- `title`・`description` の文（20文字以上）が、整えた文章にそのまま入ったときも、`warnings` に出す。
- Skillが求めるCLIの版を `>=0.5.1,<0.6.0` にした。CLIとSkillの両方を新しくする。

## 0.5.0 - 2026-12-23

長い文章を分けて整えるとき、各部分に文書のほかの部分を参照用として付けて送るようにした。前は各部分の文章だけを送っていたので、別の節にある主語や用語が分からず、省略が残る、同じものの呼び方が節ごとに分かれる、答えが文書の中にある問いが返る、ということがあった。

- 参照用の文章は読むだけで、整えさせない。前の部分の整えた結果ではなく、元の文章を渡す。部分どうしを今までどおり同時に整えられ、前の部分の誤りが次に伝わらないため。
- 設定の項目 `context_max_chars`（既定は12000）と、オプション `--context-max-chars` を足した。上限を超える文書では、近い節と冒頭を優先し、ほかの節は、入るだけ見出しと本文を送る。0にすると、前と同じく送らない。
- **3,000字を超える文章では、送る量が増える。** 前の量に戻すときは、`context_max_chars: 0` と書く。
- `run --context <ファイル>` を足した。文書の一部だけを整えるときに、文書全体を参照用に渡せる。
- 参照用の文章の文が、整えた文章にそのまま入っていたら、`warnings` に出し、`review` にする。
- `parts` に、付けた参照用の文章の文字数 `contextChars` を足した。
- 依頼文の区切りの目印に `=====CONTEXT=====`・`=====END_CONTEXT=====`・`=====DRAFT_POSITION=====` を足した。元の文章か規約にこの目印だけの行があると、送る前に止まる。
- 設定の形を `schema_version: "3.1.0"` にした。`3.0.x` の設定は、直さずに読める。
- Skillが求めるCLIの版を `>=0.5.0,<0.6.0` にし、文書の一部を整えるときに `--context` を使う手順にした。CLIとSkillの両方を新しくする。

## 0.4.0 - 2026-12-23

整える側のAIに従わせる書き方の規約を、名前を付けた組（プロファイル）で選べるようにした。規約は、分けた部分ごとに全文を送るので、入力の多くを占めていた。短い規約を既定にし、要らないときは省けるようにして、送る量を減らすため。**前の設定とは互換性がない。**

- 設定の形を `schema_version: "3.0.0"` にした。`rules_dir` と `rules_files` をなくし、使う組の名前 `rules_profile` と、組の一覧 `rules_profiles.<名前>.files`（ファイルのパスの一覧）に替えた。`2.0.x` 以前の設定は、エラーで止まる。
- 短い規約 `default.md`（約760字）をCLIに入れ、既定にした。前は、`rules_dir` を書かなければ規約なしだったが、今は何も書かなくても、この規約に従わせる。`rules_profiles.default` を書くと、自分のファイルに差し替わる。
- `--rules-profile <名前>`（その回だけ別の組を使う）と、`--no-rules`（規約を送らない）を足した。いつも送らないときは、設定に `rules_profile: null` と書く。
- `--rule` の値を、`rules_dir` の中のファイル名から、ファイルのパスに変えた。
- 実行したフォルダの設定（`./.tkn/japanese_clarify/config.yaml`）にも、規約のファイルのパスを書けるようにした。前は、`rules_dir` を書くと止まった。
- `config list` の `rules_files` は、実際に送るファイルの絶対パスの一覧になった。
- 規約のファイルが見つからないときは、いつも送る前に止まる。前は、`rules_dir` のフォルダがないと、黙って規約なしで進んだ。
- `1.0.x` の設定への移し方の案内を、エラーとREADMEから除いた。
- Skillが求めるCLIの版を `>=0.4.0,<0.5.0` にした。CLIとSkillの両方を新しくする。

## 0.3.0 - 2026-12-22

ツール・Skill・リポジトリの名前を、`polish` から `clarify` に改めた。このツールの主な働きは、省かれた主語・目的語を補い、背景を知らない人にも分かる文章にすることで、文章全体を洗練する意味の `polish` とは合わないため。文章の整え方と、引数・出力・設定の項目は変わらない。**前の名前では動かない。** 0.2.0以前の記録には、前の名前をそのまま残した。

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
3. 写したSkill `polish-japanese-writing` を消し、`clarify-japanese-writing` を写す。このSkillはCLI 0.3.0以上が要る（`requires-cli-tkn-japanese-clarify: ">=0.3.0,<0.4.0"`）。

## 0.2.0 - 2026-12-21

整える側のAIを、特定のモデルに限らない形にした。**0.1.0の設定とは互換性がない。**

### 接続先と設定

- AIの呼び出しを、共通のパッケージ [Tkn GenAI Bridge](https://github.com/tuckn/tkn_genai_bridge) に替えた。Codex、Claude Code、GitHub Copilot、Antigravity、Ollama、Azure OpenAIを、同じ書き方で選べる。
- 設定の形を `schema_version: "2.0.0"` にした。`default_provider` は `genai_profile` に、`providers` は `genai_profiles` に、`timeout_seconds` は接続先ごとの項目に変わった。外部CLIの引数を設定に書く機能はなくした。
- 既定の接続先をなくした。文章の送り先は使う人が選ぶ。設定にも `--genai-profile` にもなければ、`run` は送る前に止まる。
- 引数 `--provider` を `--genai-profile` に替え、`--reasoning-effort` を足した。
- 整える側のAIに、利用者が外部CLIに書いた共通の指示書とSkillの一覧が渡らないようにした。
- 実行したフォルダの設定でできることを、接続先を名前で選ぶことと、既にある接続先の `model`・`reasoning_effort`・`timeout_seconds` を変えることに絞った。
- 設定の `schema_version` の誤り・書き忘れか、知らない項目で止まったとき、結果に `config_errors` を加えた。`config list` には、読める設定の版の範囲 `supported_schema_versions` を加えた。

### 依頼と結果

- 書き方の規約は、どの接続先にも、全文を依頼文に貼って渡す。
- 整える側の答えを、目印の行で区切る形からJSON（`revised`・`questions`）に変えた。`check --answer` が読むのも、この形のJSONになった。
- 結果のJSONから `conversationId` と、`--dry-run` の `command` をなくし、`genaiProfile` と、部分ごとの `responseModel` を足した。トークンの数などの記録は、部分のフォルダの `generation-*.json` に残る。
- 依頼文を外部CLIの引数に入れなくなったので、Windowsの引数の長さの上限で止まることがなくなった。
- 引数 `--draft` を `--source` に改めた。公開済みの文章も整えられるためである。前の `--draft` も、同じ意味で使える。

### Skill

- Skillが前提にするCLIの版を、`SKILL.md` のFrontmatterの `metadata` に書いた。AIエージェントは、使う前に `--version` で版を確かめる。CLIがない・下限より古い・設定の誤りで止まるときは、設定を書き換えず、元の文章のまま進めて本人に伝える。

## 0.1.0 - 2026-12-20

- CLI `tkn-japanese-polish` を作った。元の文章の分割、依頼の作成、外部CLIの並列実行、比較、結合を `run` で行い、手直しした文章の比較を `check` で行う。失敗した部分は1回だけ再試行し、一部だけ失敗したら、その部分を元の文章のまま残して `review` で知らせる。
- `config init` と `config list` で、設定を作り、確かめられる。`--dry-run` で、送信前の依頼を確かめられる。
- 比較では、Frontmatter、コード（インデントのコードブロックを含む）、リンク、数値、見出し、表の行の違いを調べる。
- AIエージェントがこのCLIで文章を整えるときの手順を、Skill `polish-japanese-writing` として置いた。
