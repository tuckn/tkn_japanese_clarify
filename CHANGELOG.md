# Changelog

## Unreleased

- リポジトリを作った（2026-12-20。本人の決定）。日本語の文章の下書きを別のモデルに整えさせるSkill `polish-japanese-writing` の正本を、リポジトリ `tkn-agent-harness` の `user/skills/polish-japanese-writing/` から、このリポジトリの `skills/polish-japanese-writing/` へ移した。テスト `tests/test_polish_japanese_writing.py` も移した。
  - 始めたときの中身：`SKILL.md`（下書きを書く、依頼を用意する、整えさせる、機械で比べる、読んで採る、本人に伝える手順）、`references/request-template.md`（整える側への依頼のひな形）、`scripts/check_polish.py`（答えを分け、下書きと比べる）、`scripts/split_draft.py`（長い下書きを分け、1つに戻す）。スクリプトは、Pythonの標準ライブラリだけで動く。
  - 理由：手順が特定のモデルによらず、ほかの人にも使えそうなため。この後、決定論的な処理をCLIへ移し、整える側のモデルと呼び方を設定ファイルで替えられるようにして、Antigravity CLIのない環境（GitHub Copilot CLIなど）でも使える形にし、準備ができたら公開する。
  - 影響：Skillの手順・依頼のひな形・スクリプトは、移す前と同じ（AIエージェントへ配る中身は変わらない）。Skillの `README.md`（配らない）は、`tkn-agent-harness` のファイルを指す所にリポジトリの名前を足し、移したことを書き足した。各AIエージェントへ配るのは、前と同じく `tkn-agent-harness` の `tools/deploy.py` で、このリポジトリのcloneから読む。Skillを直すときは、このリポジトリで直す。
  - `tkn-agent-harness` での、移す前の変更の履歴は、そのリポジトリのGitの履歴とCHANGELOGにある（このリポジトリには持ち込んでいない）。
