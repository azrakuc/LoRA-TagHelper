# 10. Wiki基準の単体辞書シード生成

## 目的

推奨生成器 `tools/build_wiki_tag_dictionary.py` は、Danbooru Wikiのタググループを分類・並び順の一次情報として使い、`tags.json` で一般タグ・投稿数・廃止状態を照合する。GUIやアプリ設定には依存せず、候補辞書とレビューJSONを単独で生成する。

投稿数順にタグを集めるだけの `tools/fetch_danbooru_tags.py` と `tools/build_seed_dictionary.py` は、広いタグ一覧が必要な場合の補助経路として残す。Wikiグループに基づく初期辞書作成では本書の手順を使う。

## 1. Wikiページとカテゴリの設定

取得元ページと出力カテゴリは `tools/tag_group_sources.json` で管理する。既定のページはAPIで存在を確認した以下のもの。

- `tag_group:hair_color` と `tag_group:hair_styles` → `hair`
- `tag_group:eyes_tags` → `eyes`
- `tag_group:body_parts` → `body_parts` と顔パーツ候補
- `tag_group:face_tags` → `expression` と顔パーツ候補
- `tag_group:attire` → `attire`

出力順は `hair`、`eyes`、`face`、`body_parts`、`attire`、`expression`、`other`。`face` は顔パーツ、`expression` は表情を表す。

ページ名はDanbooru Wikiの一覧とAPIで確認してから設定する。存在しないページは空扱いにせずエラーにする。既定の最小投稿数は500で、設定ファイルの `min_posts` または実行時の `--min-posts` で変更できる。

## 2. 取得と生成

まず少数の候補でdry-runし、カテゴリ件数と除外理由を確認する。

```powershell
python tools/build_wiki_tag_dictionary.py `
  --output output/tag_dictionary_seed.json `
  --min-posts 500 `
  --dry-run
```

内容が妥当なら `--dry-run` を外して保存する。

```powershell
python tools/build_wiki_tag_dictionary.py `
  --output output/tag_dictionary_seed.json `
  --min-posts 500
```

取得処理はWiki本文から `[[タグ名]]` のリンクを出現順に抽出する。タグ照会は100件単位の `search[name_comma]` で行い、APIリクエストの間に既定0.2秒待機する。`--delay`、`--timeout`、`--retries`、`--api-base` で調整できる。

## 3. 絞り込みと重複

- Wikiのリンク順をカテゴリ内の並び順にする
- タグ名を正規化した後、`tags.json` のcategoryが0、投稿数が閾値以上、`is_deprecated` が偽のタグだけ採用する
- 顔パーツは `face_tags` と `body_parts` の共通項に加え、設定に明記した顔部位タグから構成する。目タグページに含まれるタグは `eyes` を優先し、表情側から除く
- 上記の顔パーツに該当しない `face_tags` のタグを `expression` に分類する
- APIに存在しないリンク、非一般タグ、閾値未満、廃止タグはレビューJSONの件数に記録する
- 複数カテゴリに現れたタグは `sources` の先のカテゴリを優先し、重複一覧へ記録する
- Wikiページが取得できない場合は生成全体を失敗させ、誤って空辞書を出さない

ページとカテゴリの対応を調整する場合は、ソース配列の順番が重複タグの優先順位にもなる点に注意する。

## 4. 出力

- `--output`: `version`、`category_order`、カテゴリ別 `tags`、空の `aliases`、`other.position` を持つ候補辞書JSON
- 既定で `<名前>.review.json`: 取得ページ、採用件数、カテゴリ別件数、除外理由、カテゴリ重複

候補辞書は正式辞書ではなく、手動レビュー用の中間成果物である。投稿数閾値や取得元を調整し、内容を確認してから採用する。

## 5. 補助経路

タググループに載っていないタグの頻度一覧が必要な場合は、APIの人気タグ取得CLIを使う。

```powershell
python tools/fetch_danbooru_tags.py `
  --output data/danbooru_general_tags.json `
  --max-tags 10000 `
  --category 0
```

そのJSONは `tools/build_seed_dictionary.py` でレビュー候補にできるが、この経路ではWiki分類の網羅性・意味分類・並び順は得られない。自動的にカテゴリを推測せず、ベース辞書と一致しないタグは `other` に置いてレビュー対象とする。
