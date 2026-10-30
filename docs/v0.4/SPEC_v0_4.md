# LoRA-TagHelper 仕様書 v0.4

## 0. v0.3からの変更点

- 辞書生成フローに、Wiki由来の候補辞書を補正する後処理(§6.3)を追加した。
- 辞書JSONに、大分類とサブカテゴリの2階層構造(§4.4、§6.4)を追加した。アプリのソートは大分類の順で行う。
- 辞書が頻出タグを網羅していない問題の診断結果と対処を記録した(§6.3)。
- 今後の課題にサブカテゴリ順ソート、厳密モードなどを追加した(§8)。
- 実装・検証状況の区別を明記した(§11)。

v0.3の記述のうち、上記以外は変更しない。

## 1. 文書の目的

本書は、2026-10-30時点のLoRA-TagHelperの実装内容を、複数の開発環境で共有できる形にまとめる。v0.1の既存アプリ機能、v0.2で設計されたタグ整列・辞書運用、現在実装済みのJSON辞書連携とDanbooru Wiki由来の候補辞書生成、およびv0.4で追加した辞書補正ツールを区別して記録する。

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
  - `tools/`: アプリから独立した辞書取得・生成・補正スクリプト

アプリの通常処理はローカルで動作する。Danbooru APIへの通信は、単体辞書生成ツール(§6.1、§6.2)を実行した場合に限る。辞書補正ツール(§6.3)は通信しない。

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

JSON辞書に大分類とサブカテゴリがある場合(§4.4)も、現行ソートは大分類(`category_order`の要素)を単位に並べる。サブカテゴリ順は現行ソートには反映されない(§8)。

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

基本形式(v0.3から変更なし):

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

#### 4.4.1 サブカテゴリ付き辞書(v0.4で追加)

大分類のカテゴリに、任意キー`subcategories`を持たせる。

```json
{
  "category_order": ["subject", "appearance", "attire", "expression", "action", "scene", "other"],
  "categories": {
    "attire": {
      "label": "衣装",
      "tags": ["school uniform", "hat", "shirt", "skirt", "thighhighs", "shoes"],
      "subcategories": {
        "outfit":   {"label": "服(ワンピ・制服)", "tags": ["school uniform"]},
        "headwear": {"label": "頭部装飾",         "tags": ["hat"]},
        "tops":     {"label": "トップス",         "tags": ["shirt"]},
        "bottoms":  {"label": "ボトムス",         "tags": ["skirt"]},
        "legwear":  {"label": "レッグウェア",     "tags": ["thighhighs"]},
        "footwear": {"label": "履物",             "tags": ["shoes"]}
      }
    }
  }
}
```

- `tags`は、サブカテゴリを順に連結した平坦な配列とする。ソートが参照するのはこの配列のみ。
- `subcategories`は内訳の保持用で、現行ソートでは使用しない。
- 1つのタグは1つのサブカテゴリにだけ属する。タグが複数のカテゴリに重複して登録された辞書は、補正ツールが生成を中止する(§6.3)。
- `subcategories`キーを現行ローダーが無視するかは未検証(§11)。読み込みエラーになる場合は、サブカテゴリ無しの辞書を使う(§6.4)。

## 5. ソートの分類規則

タグは小文字化し、アンダースコアを空白に置き換えて照合する。

現行のタグ分類優先順位:

1. 設定JSON辞書から展開したタグ分類
2. 組み込みDanbooru辞書
3. ルールベースのprefix/suffix/contains/exact判定
4. いずれにも一致しない場合は`other`

JSON辞書にタグが登録されていない場合でも、組み込み辞書やルールベース判定で分類されることがある。したがって現行仕様は「JSON辞書にないタグを必ず`other`にする」動作ではない。このため、JSON辞書の網羅が薄いと、組み込み側の別の順序が混ざり、辞書どおりに並ばない原因になる(§6.3)。

照合は完全一致である。「色+名詞」の形のタグ(例: `white shirt`、`black thighhighs`)は、辞書に個別に登録されていなければ一致しない。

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

- `--output`: アプリ互換の候補辞書JSON(以下「シード辞書」)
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

### 6.3 辞書補正ツール(v0.4で追加)

実行スクリプト: `tools/refine_tag_dictionary.py`
設定ファイル: `tools/refine_overrides.json`

§6.1のシード辞書を入力にして、ソート向けに補正した辞書を出力する。Danbooruへは通信しない。Wiki取得処理(§6.1)は変更せず、その出力に対する後処理として動作する。

#### 6.3.1 補正の背景

2026-10-30時点のシード辞書(1,076タグ、6カテゴリ)で、次の問題を確認した。

1. 頻出タグが未登録だった。`1girl`、`solo`、`ponytail`、`bangs`、`large breasts`、`closed mouth`、`ribbon`、`bow`、`standing`などが辞書に無く、`other`か組み込み辞書に落ちた。原因は、Wikiページの見出しやリンク外の表記を取りこぼすこと、および完全一致照合である。
2. 「色+名詞」の形のタグが未登録だった(例: `white shirt`)。
3. 人数、ポーズ、構図、背景、持ち物を受けるカテゴリが無く、これらが`other`に集まった。
4. 誤分類があった。`looking at viewer`、`looking back`、`glasses`が`eyes`に、`portrait`、`profile`が`expression`に、`heart (organ)`が`body_parts`に入っていた。

#### 6.3.2 処理順

1. `remove`: 指定タグを辞書から削除する。
2. `move_by_regex`: 元カテゴリと正規表現を指定してタグを移動する(例: `looking ...`を`pose`へ)。
3. `attire_split`: シード辞書の`attire`を、正規表現の先頭一致順に`headwear`、`footwear`、`handwear`、`legwear`、`neckwear`、`bottoms`、`tops`、`outfit`へ振り分ける。どれにも一致しないものは`attire`(装飾品・その他衣装)に残す。
4. `force`: カテゴリごとの手動タグリストで上書きする。既存の分類より優先する。
5. 色バリアント展開: `variant_nouns`の各名詞に`variant_colors`の色を付けた`<色> <名詞>`を追加する。既に分類済みのタグは上書きしない。実在しないタグが含まれることがあるが、ソートには影響しない。
6. 検証: タグがカテゴリ間で重複していないこと、`groups`が`category_order`と整合することを確認する。違反した場合は出力せずに失敗する。

#### 6.3.3 詳細カテゴリ(サブカテゴリ)

補正後のサブカテゴリと、補正時の`category_order`:

`subject`, `hair`, `eyes`, `face`, `body_parts`, `outfit`, `headwear`, `neckwear`, `tops`, `bottoms`, `legwear`, `footwear`, `handwear`, `attire`, `expression`, `pose`, `object`, `composition`, `background`, `other`

`subject`は人数・被写体(`1girl`、`solo`など)、`outfit`は制服・ワンピース・水着など衣装全体、`attire`は装飾品・その他衣装、`pose`はポーズ・視線、`object`は持ち物・小物、`composition`は構図・画面指定、`background`は背景・環境を表す。

### 6.4 大分類への集約(v0.4で追加)

詳細カテゴリが多いため、補正ツールは`refine_overrides.json`の`groups`に従って大分類へ集約し、アプリ用辞書として出力する。

| 大分類ID | ラベル | サブカテゴリ |
| --- | --- | --- |
| `subject` | 人数・被写体 | `subject` |
| `appearance` | 外見(髪・目・顔・体) | `hair`, `eyes`, `face`, `body_parts` |
| `attire` | 衣装 | `outfit`, `headwear`, `neckwear`, `tops`, `bottoms`, `legwear`, `footwear`, `handwear`, `attire` |
| `expression` | 表情 | `expression` |
| `action` | ポーズ・持ち物 | `pose`, `object` |
| `scene` | 構図・背景 | `composition`, `background` |
| `other` | その他 | なし(常に末尾) |

アプリ用辞書の`category_order`は`subject`, `appearance`, `attire`, `expression`, `action`, `scene`, `other`となる。各大分類の`tags`はサブカテゴリ順に連結した配列で、`subcategories`に内訳を保持する(§4.4.1)。

`groups`を編集すれば大分類の組み替えができる。`groups`に載っていないサブカテゴリがある場合、または`category_order`と不整合な場合は、ツールが失敗する。

#### 6.4.1 実行方法

```powershell
python tools/refine_tag_dictionary.py `
  --input output/tag_dictionary_seed.json `
  --overrides tools/refine_overrides.json `
  --output output/tag_dictionary_refined.json `
  --detail-output output/tag_dictionary_detailed.json
```

- `--output`: アプリ用(大分類)辞書。設定画面で選択する。
- `--detail-output`: 大分類へ集約する前の詳細カテゴリ辞書(任意)。`subcategories`を持たない辞書として使える。

#### 6.4.2 出力規模(2026-10-30時点)

総タグ数2,907。大分類別のタグ数は、`subject` 24、`appearance` 573、`attire` 1,638、`expression` 142、`action` 262、`scene` 268。

## 7. データ保護と保存

- ソートはメモリ上の`current_tags`に反映する。
- ソート前にUndo用状態を保存する。
- 保存画面でユーザーが確定した場合のみ`.txt`を書き換える。
- 保存前に既存テキストをバックアップする。
- 保存後も履歴・差分確認の既存フローを利用する。
- 候補辞書生成・補正はアプリ設定や正式辞書を直接変更しない。

## 8. 現行実装の制約と今後の課題

以下はv0.2の設計に含まれるが、現行実装では完了していない。

- `trigger_start_index`、`trigger_count`、`trigger_mode`、`fixed_trigger_tags`による柔軟なトリガー領域指定。現在は`fixed_tag_count`で先頭件数を固定する。
- `other_position`の設定値による`other`配置変更。現行ソーターは常に末尾に置く。
- JSON辞書内で未登録のタグを必ず`other`へ限定するモード。現状は組み込み辞書とルールベース分類へフォールバックする。
- アプリ内でのJSON辞書タグ編集・変更履歴・差分監査。現在はJSONを外部編集し、設定画面から選択する運用。
- Danbooruのalias API取得、AIによる分類提案、APIからの継続自動更新。
- 辞書更新後の自動リロード。設定画面でファイルを再選択し、再度保存する。

v0.4で追加した今後の課題:

- **サブカテゴリ順のソート反映。** 現行ソートは大分類内で入力順を保つため、サブカテゴリ順(例: トップス→ボトムス→レッグウェア→履物)は反映されない。ソートキーを`(大分類の順位, 辞書の`tags`配列内の位置)`にすると、`tags`がサブカテゴリ順なので反映できる。`core/tag_sorter.py`の変更が必要。未実装。
- **厳密モード。** `tag_dictionary_path`設定時に、JSON辞書に無いタグを組み込み辞書へ落とさず`other`にするオプション(§5の網羅不足の影響を避ける)。未実装。
- **`subcategories`キーの互換確認。** 現行ローダーと設定画面の検証で問題なく読めるかの確認(§11)。
- **Wikiからの追加取得。** `tag_group:headwear`、`legwear`、`handwear`、`neck_and_neckwear`、`sleeves`、`eyewear`、`posture`、`hands`、`gestures`、`holding_tags`、`character_count`、`backgrounds`、`image_composition`を取得元に加える。現在の`force`による手動リストの置き換えを目指す。見出し表記のタグの取りこぼし(§6.3.1)への対応も要る。
- **`attire`のWiki由来細分。** 現在の細分は、既存タグへの正規表現による振り分け(§6.3.2)であり、Wikiの構造は使っていない。
- **`force`リストの実在確認。** 手動リストと色バリアントに、Danbooruに実在しないタグが含まれる可能性がある。投稿数APIでの確認と削除。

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
- `tools/refine_tag_dictionary.py`: シード辞書の補正と大分類への集約(v0.4)
- `tools/refine_overrides.json`: 削除・移動・手動タグリスト・服の細分・色バリアント・大分類(`groups`)の設定(v0.4)

## 10. v0.4の完了条件

v0.3の完了条件に加え、次を満たすこと。

- 設定画面で選んだJSON辞書のカテゴリ順とタグ分類がオートソート結果に反映される。
- JSON辞書が不正な場合、データを変更する前に処理を停止する。
- JSON辞書解除後に旧設定でソートできる。
- Wiki由来の候補辞書で顔パーツと表情が別カテゴリとして生成される。
- 候補辞書とレビュー情報がアプリ設定から独立して生成される。
- 既存のソート・保存・Undoの回帰テストが通る。
- 補正済み辞書(§6.4)を設定画面で読み込み、保存できる。
- 頻出タグ(`1girl`、`solo`、`bangs`、`white shirt`、`standing`、`simple background`など)が`other`に落ちずに、大分類の順で並ぶ。
- 補正ツールが、重複タグ・`groups`の不整合を検出して失敗する。

## 11. 検証状況(2026-10-30時点)

- 補正ツール(§6.3、§6.4)は、アップロードされたシード辞書に対して実行し、重複・整合の検証を通過した。
- ソート結果は、本書§4.2・§5の規則(完全一致、入力順維持、`other`末尾、先頭固定)を再現した簡易シミュレーションで確認した。代表的な23タグのキャプションで、未分類タグは0件、並びは大分類の順になった。
- 実アプリでの確認は未実施。次は未確認である: `subcategories`キーの読み込み互換、補正済み辞書での実際のオートソート結果、既存の回帰テスト。
- Danbooru APIへの通信を伴う処理(§6.1、§6.2)は、今回は実行していない。補正対象のシード辞書は、既存の生成結果(1,076タグ)を使った。
