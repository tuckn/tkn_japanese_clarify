# AGENTS.md

このリポジトリは、日本語の文章の下書きを別のモデルに整えさせるSkill `polish-japanese-writing` の正本を置く。全体は [README.md](README.md) を参照する。

- 公開する予定がある（今は非公開）。個人の絶対パス、ホスト名、実在の文書の中身を、Gitで管理するファイルに書かない。例のパスは `C:\path\to\...` の形にする。
- 作者の環境だけの事柄（特定のAIアプリやモデルの名前、privateのリポジトリの場所）を、新しく `SKILL.md`・`references/` に書き足さない。依存を減らす途中のため。今ある `{{model:…}}`・`{{path:…}}` は、リポジトリ `tkn-agent-harness` が配るときに値を入れる目印で、設定ファイルへ移すまで残す。
- `SKILL.md` と `references/` には、手順と決まりだけを書く。決まりの日付と理由は、Skillの `README.md` の「決まりの経緯」に書く。Skillの手順や依存するものを変えたら、同じ `README.md` の図と表も直す。
- commit、回答の言語、作業の記録など、どの作業にも効く決まりは、このSkillに書かない（AIエージェントの指示書に書く）。
- 整える側への依頼（`references/request-template.md`）の答えの形（3つの目印の行）を変えるときは、`scripts/check_polish.py` とテストを合わせる。
- 各AIエージェントの置き場所へ配るのは、リポジトリ `tkn-agent-harness` の `tools/deploy.py` である。配った先のSkillのフォルダを直接編集しない。ここで直してcommitしたら、配り直すかを本人に確かめる。
- スクリプトかSkillの文書を変えたら、`python -m unittest discover -s tests` を流す。
- テキストは、LF・BOMなしのUTF-8。
- 作業ファイルは `.local/`（Git管理外）に置く。
- 変更をcommitするときは、同じcommitで [CHANGELOG.md](CHANGELOG.md) に書く。pushは、本人に頼まれたときだけ行う。
