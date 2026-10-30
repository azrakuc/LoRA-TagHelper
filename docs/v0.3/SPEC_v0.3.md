# LoRA-TagHelper 仕様書 v0.3

## 1. 文書の目的

本書は、2026-10-29時点のLoRA-TagHelperの実装内容を、複数の開発環境で共有できる形にまとめる。v0.1の既存アプリ機能、v0.2で設計されたタグ整列・辞書運用、現在実装済みのJSON辞書連携とDanbooru Wiki由来の候補辞書生成を区別して記録する。

本書では、実装済みの挙動を「現行仕様」、設計済みだが未実装の機能を「今後の課題」とする。設計書に書かれているだけの機能を、現行アプリの機能として扱わない。

## 2. プロジェクト概要

- アプリ名: LoRA-TagHelper
- 目的: LoRA学習用画像と対応する`.txt`キャプションの確認、タグ整理、整列、保存
- 言語・GUI: Python / PySide6
- 起動ファイル: `lora-taghelper.py`
- アプリ本体: `lora_taghelper.py`
- 主なモジュール:
  - `core/`: タグ解析、データセット、設定、ソート、バックアップ、履歴
  - `ui/`: データセット、タグ確認、プレビュー、履歴、設定の画面
  - `tools/`: アプリから独立した辞書取得・生成スクリプト

アプリの通常処理はローカルで動作する。Danbooru APIへの通信は、単体辞書生成ツールを実行した場合に限る。

## 3. 設計原則

1. 保存確定までは画像や`.txt`の原本を直接更新しない。
2. 整列・編集結果はプレビューで確認してから保存する。
3. 保存前にバックアップを作り、変更をUndoできるようにする。
4. 外部由来の辞書は候補として扱い、人が確認してからアプリへ設定する。
5. JSON辞書が設定されている場合は、そのカテゴリ順とタグ分類をソートに使う。
6. JSON辞書を解除した場合は、既存の組み込み辞書・ユーザーカスタム辞書へ戻る。

## 4. 現行アプリ機能

### 4.1 データセットとタグ編集

- 画像フォルダーを読み込み、画像と同名の`.txt`を対応付ける。
- タグは`original_tags`と`current_tags`で保持し、変更状態を比較する。
- 自動削除タグと要確認タグを設定できる。
- タグごとの対象画像確認、タグの追加・削除、重複整理、キャプション編集に対応する。
- Undoで直前の一括変更を戻せる。
- 保存前に差分を確認し、保存時は元の`.txt`をバックアップしてから更新する。

### 4.2 ソート

プレビュー画面のオートソートは、先頭固定タグ数とカテゴリ順を受け取る。

- `fixed_tag_count`: 先頭から固定するタグ数。UIでは0〜20を指定する。
- 固定範囲のタグは順序を変えない。
- 残りのタグをカテゴリ別に分け、指定カテゴリ順で並べる。
- 同一カテゴリ内では入力時の相対順序を保つ。
- `other`カテゴリは常に末尾に置く。
- ソート結果はプレビューに反映し、保存確定後に`.txt`へ書き込む。

### 4.3 JSON辞書の設定と適用

設定画面の「タグ自動整列・辞書設定」タブからJSON辞書を選択できる。

- JSONファイルを選択すると、辞書を読み込み、カテゴリ数とタグ数を表示する。
- 保存時に辞書構造を検証する。読み込み不能な辞書は保存できない。
- JSON辞書使用中は旧手動グループ順・旧ユーザーカスタム辞書の編集を無効化する。
- JSON辞書使用中は旧手動設定の値を上書きしない。
- JSON辞書を解除すると、保存されている旧グループ順・旧カスタム辞書を再び使用する。
- 辞書が不正な場合、オートソートはUndo状態を積む前に停止してエラーを表示する。

設定ファイルには主に次の項目を保持する。

- `tag_dictionary_path`: 選択中のJSON辞書パス
- `tag_dictionary_mode`: `json`または`legacy`のモード情報
- `fixed_tag_count`: 先頭固定タグ数
- `tag_group_order`: 旧モードで使用するカテゴリ順
- `custom_tag_groups`: 旧モードのユーザーカスタム分類
- `other_position`: 予約設定。現行ソートでは常に`other`を最後に置く

ソート時は`tag_dictionary_path`が空でないかどうかでJSON辞書取得を選択する。`tag_dictionary_mode`は保存されるが、現行ソート経路の選択条件には使用しない。

### 4.4 辞書JSON形式

```json
{
  "version": 1,
  "updated_at": "2026-10-29T00:00:00Z",
  "category_order": ["hair", "eyes", "face", "body_parts", "attire", "expression", "other"],
  "categories": {
    "face": {
      "label": "顔パーツ",
      "tags": ["nose", "lips"]
    },
    "expression": {
      "label": "表情",
      "tags": ["smile", "angry"]
    },
    "other": {
      "label": "その他",
      "tags": [],
      "position": "keep"
    }
  },
  "aliases": {},
  "other": {
    "position": "keep"
  },
  "rules": {}
}
```

`category_order`は並び順、`categories.<id>.tags`はそのカテゴリに属するタグ一覧である。`aliases`は別名から正規タグへの対応を保持する。現行ローダーはカテゴリと別名をタグ分類へ展開する。

## 5. ソートの分類規則

タグは小文字化し、アンダースコアを空白に置き換えて照合する。

現行のタグ分類優先順位:

1. 設定JSON辞書から展開したタグ分類
2. 組み込みDanbooru辞書
3. ルールベースのprefix/suffix/contains/exact判定
4. いずれにも一致しない場合は`other`

JSON辞書にタグが登録されていない場合でも、組み込み辞書やルールベース判定で分類されることがある。したがって現行仕様は「JSON辞書にないタグを必ず`other`にする」動作ではない。

グループ順にない分類IDは`other`として扱う。ソート時は`other`を常に末尾へ追加するため、JSON内の`other.position`は現時点ではソート挙動を変更しない。

## 6. 単体辞書生成フロー

辞書生成はアプリ機能ではなく、`tools/`配下の独立CLIで行う。

### 6.1 推奨経路: Wikiグループを基準にする

実行スクリプト: `tools/build_wiki_tag_dictionary.py`

既定の取得元とカテゴリ対応は`tools/tag_group_sources.json`で設定する。

| 出力カテゴリ | Danbooru Wikiの取得元 |
| --- | --- |
| `hair` | `tag_group:hair_color`, `tag_group:hair_styles` |
| `eyes` | `tag_group:eyes_tags` |
| `body_parts` | `tag_group:body_parts` |
| `attire` | `tag_group:attire` |
| `expression` | `tag_group:face_tags` |
| `face` | 顔部位の派生カテゴリ |

顔部位の派生ルール:

- `face_tags`と`body_parts`のWikiリンクに共通するタグを顔パーツ候補とする。
- `eyes_tags`にも存在するタグは`eyes`側を優先し、顔パーツから除く。
- `eyelashes`、`forehead`、`forehead mark`、`beard`、`mustache`、`nose`、`lips`、`tongue`、`long tongue`、`fang`など、設定に明示された顔部位タグも候補に加える。
- 顔部位に振り分けられなかった`face_tags`は`expression`に残す。
- 廃止タグはDanbooru APIのメタデータに従って除外する。

取得タグは100件単位の`tags.json?search[name_comma]=...`で確認する。採用条件は一般タグ(category 0)、投稿数が`min_posts`以上、かつ廃止されていないこと。既定の`min_posts`は500。

実行例:

```powershell
python tools/build_wiki_tag_dictionary.py `
  --output output/tag_dictionary_seed.json `
  --min-posts 500 `
  --dry-run
```

dry-runでカテゴリ件数を確認し、保存する場合は`--dry-run`を外す。取得API間隔は既定0.2秒で、`--delay`、`--timeout`、`--retries`、`--api-base`を指定できる。

生成物:

- `--output`: アプリ互換の候補辞書JSON
- `<output名>.review.json`: Wikiページ別リンク数、採用数、除外理由、カテゴリ重複、派生カテゴリ情報

カテゴリが重複した場合は、`tag_group_sources.json`のカテゴリ順で先にあるカテゴリを優先する。Wikiページが見つからない場合は失敗し、空の辞書を正常結果として出さない。

### 6.2 補助経路: 投稿数順タグ一覧

`tools/fetch_danbooru_tags.py`は`tags.json`から投稿数順にタグを取得し、JSONへ保存する。既定は最大10,000件、一般タグ、1リクエスト最大1,000件、リクエスト間隔1秒。

```powershell
python tools/fetch_danbooru_tags.py `
  --output data/danbooru_general_tags.json `
  --max-tags 10000 `
  --category 0
```

`tools/build_seed_dictionary.py`はそのJSONとベース辞書を照合し、既知タグを既存カテゴリへ、新規タグを`other`のレビュー候補として出力する。この経路はWiki由来の意味分類や並び順を提供しない。

## 7. データ保護と保存

- ソートはメモリ上の`current_tags`に反映する。
- ソート前にUndo用状態を保存する。
- 保存画面でユーザーが確定した場合のみ`.txt`を書き換える。
- 保存前に既存テキストをバックアップする。
- 保存後も履歴・差分確認の既存フローを利用する。
- 候補辞書生成はアプリ設定や正式辞書を直接変更しない。

## 8. 現行実装の制約と今後の課題

以下はv0.2の設計に含まれるが、現行実装では完了していない。

- `trigger_start_index`、`trigger_count`、`trigger_mode`、`fixed_trigger_tags`による柔軟なトリガー領域指定。現在は`fixed_tag_count`で先頭件数を固定する。
- `other_position`の設定値による`other`配置変更。現行ソーターは常に末尾に置く。
- JSON辞書内で未登録のタグを必ず`other`へ限定するモード。現状は組み込み辞書とルールベース分類へフォールバックする。
- アプリ内でのJSON辞書タグ編集・変更履歴・差分監査。現在はJSONを外部編集し、設定画面から選択する運用。
- Danbooruのalias API取得、AIによる分類提案、APIからの継続自動更新。
- `attire`を`tops`、`bottoms`、`onepiece`などへ細分するルール。現在はWiki取得元をカテゴリへ直接割り当てる。
- 辞書更新後の自動リロード。設定画面でファイルを再選択し、再度保存する。

## 9. 主な実装ファイル

- `core/tag_sorter.py`: タグ分類、固定先頭、カテゴリ順ソート
- `core/tag_dictionary.py`: JSON辞書読み込み、カテゴリ順・タグ分類への変換
- `core/config_manager.py`: 設定値とJSON辞書へのアクセス
- `ui/views/settings_view.py`: JSON辞書の選択、検証、設定保存
- `ui/views/preview_view.py`: オートソート実行とプレビュー反映
- `tools/build_wiki_tag_dictionary.py`: Wiki分類を使った候補辞書生成
- `tools/tag_group_sources.json`: Wikiページ、カテゴリ、閾値、顔パーツ派生設定
- `tools/fetch_danbooru_tags.py`: 投稿数順タグ取得
- `tools/build_seed_dictionary.py`: 取得済みJSONからの補助候補辞書生成

## 10. v0.3の完了条件

- 設定画面で選んだJSON辞書のカテゴリ順とタグ分類がオートソート結果に反映される。
- JSON辞書が不正な場合、データを変更する前に処理を停止する。
- JSON辞書解除後に旧設定でソートできる。
- Wiki由来の候補辞書で顔パーツと表情が別カテゴリとして生成される。
- 候補辞書とレビュー情報がアプリ設定から独立して生成される。
- 既存のソート・保存・Undoの回帰テストが通る。
