# tkn_japanese_polish

AIエージェントが書いた日本語の文章の下書きを、作業の文脈を知らない別のモデルに整えさせるための、AIエージェント用のSkillを置くリポジトリです。

作業したAIエージェントは、何を決めて何をしたかを知っているので、主語や目的語を省いた、背景を知らない人には読みにくい文章を書きがちです。
このSkillでは、内容（事実、決定、構成）は作業したAIエージェントが書き、表現（省かれた主語・目的語を補う、読みやすさ、日本語の自然さ）だけを、別のモデルに整えさせます。

- 整える側には、作業の文脈を渡しません。後で文章を読む人も文脈を知らないので、整える側が意味を取れない所は、読み手にも分からない所として扱えます。整える側は、分からない所を推測で直さず、問いとして返します。
- 整える側が意味を変えていないことは、スクリプトが確かめます。コード、リンク、数値、見出しの数、表の行、Frontmatterを、下書きと比べます。言い換えは、作業したAIエージェントが差分を読んで確かめます。
- 整えた文章を採るかどうかは、作業したAIエージェントが決めます。

今は非公開です。公開できる形に整えている途中で、作者の環境を前提にした記述が残っています（下の「これから」）。

## 構成

| パス | 内容 |
| --- | --- |
| [skills/polish-japanese-writing/](skills/polish-japanese-writing/) | Skillの正本。`SKILL.md`（手順）、`references/request-template.md`（整える側への依頼のひな形）、`scripts/check_polish.py`（答えを分け、下書きと比べる）、`scripts/split_draft.py`（長い下書きを見出しの前で分け、1つに戻す） |
| [skills/polish-japanese-writing/README.md](skills/polish-japanese-writing/README.md) | Skillの決まりの経緯、処理の流れの図、依存するもの。AIエージェントへは配らない |
| [tests/](tests/) | スクリプトのテスト |
| [CHANGELOG.md](CHANGELOG.md) | 変更の記録 |

## 使う

作者の環境では、リポジトリ `tkn-agent-harness` の `tools/deploy.py` が、このリポジトリのcloneから各AIエージェントのSkillの置き場所へ配ります。
このリポジトリでSkillを直しても、配り直すまで、配った先の写しは前のままです。

今の `SKILL.md` は、そのまま写しても使えません。
`{{model:japanese_writing}}`（整える側のモデル）と `{{path:development_standards_repo}}`（書き方の規約のフォルダ）という、`tkn-agent-harness` が配るときに値を入れる目印が残っているためです。

2つのスクリプトは、Python 3.11以上の標準ライブラリだけで動きます。引数と結果は、各スクリプトの冒頭の説明と、[SKILL.md](skills/polish-japanese-writing/SKILL.md) にあります。

## テスト

```powershell
python -m unittest discover -s tests
```

## これから

- 手順のうち決定論的な部分（依頼の用意、分割、整える側の呼び出し、比較、結合）を、CLI `tkn-japanese-polish` にまとめる。
- 整える側のモデルと呼び方を、設定ファイル（`~/.tkn/japanese_polish/config.yaml`）で替えられるようにする。今は、Antigravity CLI（`agy`）に固定している。GitHub Copilot CLI（`copilot`）でも同じ依頼が動くことは、2026-12-20に確かめた。
- 書き方の規約のフォルダを設定の項目にし、`SKILL.md` から、配るときに値を入れる目印をなくす。
- 準備ができたら公開する。
