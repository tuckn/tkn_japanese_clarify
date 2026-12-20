---
name: polish-japanese-writing
description: 自分が書いた日本語の文章（READMEの章、説明資料、共有用の文書、ノートの本文など、人が読むまとまった文章）の下書きを、文脈を知らない読み手として{{model:japanese_writing:label}}（{{model:japanese_writing:app}}）に整えさせ、意味が変わっていないことを確かめてから採る。本人が「Geminiで整えて」「日本語を整えて」「読みやすくして」と頼んだときに使う。ほかの人が読むまとまった文章を新しく書いたときは、整えるかを本人に提案する。チャットの回答、ActionのLogの行、CHANGELOGの項目、commit message、コードのコメント、短い直しには使わない。文章を一から書かせること、翻訳、内容の見直し（事実の確認やレビュー）にも使わない。
---

# 日本語の文章を整える

自分が書いた下書きを、{{model:japanese_writing:label}} に整えさせる。役割は次のように分ける。

| 役割 | 担当 |
| --- | --- |
| 内容（事実、決定、構成）を書く | 自分（作業したAI） |
| 表現（省かれた主語・目的語を補う、読みやすさ、日本語の自然さ）を整える | {{model:japanese_writing:label}}。作業の文脈は渡さない |
| 整えた文章を採るかを決める | 自分 |

整える側に作業の文脈を渡さないのは、後でその文章を読む人も、文脈を知らないためである。整える側が読んで意味が取れない所は、読み手にも分からない所として扱う。

## 使うとき

- 本人が頼んだとき。
- ほかの人が読むまとまった文章（目安：見出しを持つ、数段落以上）を新しく書いたとき。この場合は、整えるかを本人に提案し、本人が頼んだら使う。
- 下書きは、整える会社（Google）へ送られる。社外秘や送信してはいけない内容を含む文章には使わない。迷うときは、本人に確かめる。

## 手順

### 1. 下書きを書く

下書きは、いつもどおり自分で書く。事実・数値・用語・構成は、この時点で決める。整える側に内容を足させない。

### 2. 依頼を用意する

この実行だけの一時フォルダ（アプリが指定するscratchのフォルダ、なければOS標準一時領域に作る実行専用のフォルダ。下の `<work>`）に、次の2つを置く。

- `draft.md`：下書きの写し。文書の一部だけを整えるときは、その部分だけを写す。
- `request.md`：[references/request-template.md](references/request-template.md) を写し、`<…>` を埋めたもの。読み手と目的、文書の種類、変えてはいけない用語を書く。作業の経緯は書かない。

### 3. 整えさせる

`<work>` をカレントフォルダにして起動する（作業フォルダの中で起動すると、相手がほかのファイルを読んで文脈を得てしまう）。例はPowerShell。

```powershell
Set-Location '<work>'
agy -p '依頼は request.md にある。読んで、そのとおりに答える。' `
  --model {{model:japanese_writing}} --mode plan --sandbox `
  --add-dir '{{path:development_standards_repo}}\docs' --output-format json `
  > '<work>\answer.json' 2> '<work>\answer.log'
```

- `--mode plan` は、ファイルを書けず、コマンドも実行できないモードである。答えは、JSONの `response` に入る。
- `--add-dir` は、依頼が指す書き方の規約（共通規約の `docs`）を読ませるために付ける。そのフォルダがなければ外し、`request.md` の規約の行を消す。
- 1,500字ほどの文章で2〜3分かかる。3,000字を超える文書は、下の「長い文書を分ける」に従う。
- 依頼では、改行の位置を変えないように頼んでいる。相手が改行の入れ方（1文ごとの改行など）まで変えてきたら、その変更は採らない。

#### 長い文書を分ける

見出しの前で分けて、同時に整えさせる。`request.md` の「文書の種類」には、文書の一部であることも書く。

```powershell
$scripts = '<このSkillのフォルダ>\scripts'
uv run "$scripts\split_draft.py" split --draft '<work>\draft.md' --request '<work>\request.md' --out-dir '<work>\parts'
Get-ChildItem '<work>\parts' -Directory | ForEach-Object -ThrottleLimit 4 -Parallel {
  Set-Location $_.FullName
  agy -p '依頼は request.md にある。読んで、そのとおりに答える。' `
    --model {{model:japanese_writing}} --mode plan --sandbox `
    --add-dir '{{path:development_standards_repo}}\docs' --output-format json `
    > "$($_.FullName)\answer.json" 2> "$($_.FullName)\answer.log"
  uv run "$using:scripts\check_polish.py" --draft "$($_.FullName)\draft.md" --answer "$($_.FullName)\answer.json" --out-dir "$($_.FullName)\out"
}
```

- `split` は、`<work>\parts\part01`・`part02`…に、`draft.md` と `request.md` を置く。1つの大きさの目安は3,000字で、`--max-chars` で変えられる。1つの節がそれより長くても、節の途中では分けない。
- 手順4の比較は、上の例の中で部分ごとに済む。手順5の1・2は、部分ごとに行い、直しは各部分の `out\revised.md` に入れる。
- 全部の部分を直し終えたら、1つに戻す。答えのない部分や、なくなった部分があると、`join` は止まる。`join` は、部分ごとに下書きと比べた結果（`parts`）も出す。`review` の部分は、手順4の表のとおりに見る（部分の取り違えは、ここで分かる。1つに戻した後の比較では分からない）。整えられなかった部分は、`draft.md` を `out\revised.md` に写してから戻し、本人に伝える。

```powershell
uv run "$scripts\split_draft.py" join --dir '<work>\parts' --out '<work>\final.md'
```

### 4. 機械で比べる

```powershell
uv run '<このSkillのフォルダ>\scripts\check_polish.py' --draft '<work>\draft.md' --answer '<work>\answer.json' --out-dir '<work>\out'
```

`uv` がなければ `python` で流す（標準ライブラリだけで動く）。`<work>\out` に `revised.md`（整えた文章。改行コードとBOMは下書きに合わせる）と `questions.md`（意味が取れなかった所）が書かれ、結果のJSONが出る。

| `status` | 意味 | すること |
| --- | --- | --- |
| `ok` | Frontmatter・コード・リンク・数値・見出しの数・表の行が、下書きと同じ | 手順5へ進む |
| `review` | 上のどれかが違う（`differences`）、または長さが大きく変わった（`warnings`） | 違いを1件ずつ見る。意図しない違いは、その所を下書きに戻す |
| `error`（終了コード2） | 答えの形が違う（目印の行がない、空など） | 手順3をやり直す。2回続いたら、整えずに終える |

### 5. 読んで採る

1. `draft.md` と `out\revised.md` の差分を読む（`git diff --no-index` など）。機械では比べられない、言い換えによる意味の変化を確かめる。相手が補った主語・目的語は、自分の文脈に照らして正しいかを1つずつ確かめる（下書きの中の言葉から補うので、取り違えることがある）。限定の言葉（「〜だけ」「〜のとき」）、主語、否定、用語が変わった所は、下書きに戻す。
2. `questions.md` を読む。問いは、下書きの分かりにくい所と、相手が主語・目的語を補えなかった所である。自分が文脈を使って答えを決め、その所を自分で書き直す。答えを決められない問い（本人の意図が要るもの）は、本人に確かめる。
3. 反映する前に、仕上げた文章を、もう一度機械で比べる。手順4の比較は相手の答えだけが対象で、その後の自分の書き直しは見ていないためである。`--revised` には、1・2の直しを入れた `out\revised.md`（分けたときは、`join` で戻した `final.md`）を渡す。

    ```powershell
    uv run '<このSkillのフォルダ>\scripts\check_polish.py' --draft '<work>\draft.md' --revised '<work>\out\revised.md'
    ```

    結果の見方は、手順4の表と同じである。`missing`（下書きにあって、なくなったもの）は、1件ずつ理由を言えなければ戻す。`added` は、問いへの答えで足したものだけであることを確かめる。
4. 採った文章を、元の場所へ反映する。元のファイルの改行コードと文字コードを変えない。
5. 直した量が多いとき（問いへの答えで文章を大きく書き足したとき）だけ、もう1回、手順2から行う。整えるのは合計2回までにする。

### 6. 本人に伝える

- 整えた文書、採った・戻した所の概要、問いとそれへの答えを短く伝える。
- 整えた相手のモデルと、`answer.json` の `conversation_id` を添える。

## 使えないとき

`agy` がない、サインインしていない、モデルが使えない、答えが返らないときは、止めずに下書きのまま進め、整えていないことと理由を本人に伝える。別のモデルに整えさせない。
