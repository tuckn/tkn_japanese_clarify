# AGENTS.md

このリポジトリは、日本語の文章を外部のAIに整えさせるCLI `tkn-japanese-clarify` とSkill `clarify-japanese-writing` の正本を置く。全体は [README.md](README.md) を参照する。

- 公開リポジトリとして扱う。個人の絶対パス、ホスト名、実在の文書の中身、公開していないリポジトリの名前を、Gitで管理するファイルに書かない（commit messageも同じ）。例のパスは `C:\path\to\...` の形にする。
- 作者の環境だけの事柄（特定のAIアプリやモデルの名前など）を、新しく `SKILL.md`・`references/` に書き足さない。モデルの名前はCLIの設定に、組み込みの接続先は `src/tkn_japanese_clarify/resources/genai-profiles.yaml` に書く。特定のモデルを、既定や推奨として書かない。
- 組み込みの規約（`src/tkn_japanese_clarify/rules_profiles/default.md`）は、元の文章の部分ごとに全文を送るので、短く保つ。どの利用者にも通じる決まりだけを書き、作者だけの用語や、依頼文（`request-template.md`）が変えさせない構造の決まりを書かない。
- `SKILL.md` と `references/` には、手順と決まりだけを書く。決まりの理由は、Skillの `README.md` の「決まりの理由」に書く。Skillの手順や依存するものを変えたら、同じ `README.md` の図と表も直す。
- commit、回答の言語、作業の記録など、どの作業にも効く決まりは、このSkillに書かない（AIエージェントの指示書に書く）。
- 整える側への依頼（`src/tkn_japanese_clarify/resources/request-template.md`）の答えの形（JSONの `revised` と `questions`）を変えるときは、`src/tkn_japanese_clarify/provider.py` の `ANSWER_SCHEMA`、`check.py`、テストを合わせる。
- AIの呼び出しは、パッケージ `tkn-genai-bridge` に任せ、外部CLIの引数をここに書かない。足りない機能は、Bridgeのリポジトリで直し、`pyproject.toml` の固定先のcommitを更新する。
- 文書（README、CHANGELOG、Skill）は日本語で書く。ライセンスはMIT。Skillのフォルダだけを写して使う人のために、`skills/clarify-japanese-writing/LICENSE` に、直下の `LICENSE` と同じものを置く（テストで確かめる）。
- 各AIエージェントの置き場所にあるSkillは、このリポジトリからの写しである。写した先のSkillのフォルダを直接編集しない。ここで直してcommitしたら、配り直すかを本人に確かめる。
- `src/`・`tests/`・`pyproject.toml`・`uv.lock`・直下の `README.md`・`skills/clarify-japanese-writing/SKILL.md` のどれかを変えたら、`uv run python -m unittest discover -s tests` と `uv run ruff check .` を流す。テストでは一時ホームと偽の接続先（`tests/fake_provider.py`）を使い、実際の設定や整える側のCLIを使わない。
- CLIの引数・出力・設定の項目を変えたら、CLIの版を上げ、同じ変更で `SKILL.md` のFrontmatterの `requires-cli-tkn-japanese-clarify` の範囲も合わせる。
- 直下の `README.md` の設定項目、既定値、コマンドの例、YAMLの例は、`tests/test_readme.py` が実装と比べる。テストは見出しと表の1列目の見出しで場所を探すので、それらを変えたら、テストも合わせる。
- `src/` の外の、直下の `README.md` と `SKILL.md` 以外のMarkdownの文書（CHANGELOG、Skillの `README.md` など）だけの変更では、テストと `ruff` を流さない。その中身を見るテストはないためである。差分を読み、変えたコマンド・引数・リンクが実際と合うことを確かめる。文書を見るテストを足したら、この決まりも直す。
- テキストは、LF・BOMなしのUTF-8。
- 作業ファイルは `.local/`（Git管理外）に置く。
- 変更をcommitするときは、同じcommitで [CHANGELOG.md](CHANGELOG.md) に書く。pushは、本人に頼まれたときだけ行う。
