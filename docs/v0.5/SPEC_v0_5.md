# LoRA-TagHelper 仕様書 v0.5

## 0. v0.4からの変更点

- **サブカテゴリ順ソートの実装(§4.2、§5):** 辞書の大分類内 `tags` 配列の出現順（辞書インデックス）をバケット内のソートキーとして適用した。大分類内でサブカテゴリ順（例: `tops` → `bottoms` → `legwear` → `footwear` 等）にタグが自動整列される。
- **厳密モード（Strict Mode）の実装(§4.3、§5):** 設定画面に「JSON辞書にないタグを 'その他' に送る（厳密モード）」を追加した。有効時はJSON辞書に未登録のタグを組み込み辞書やルール判定へ落とさず、強制的に `other` に集約する。
- **`subcategories` キーの互換性確立(§4.4.1、§11):** サブカテゴリ情報を含む辞書を正常にロード・検証・整列できることを確認した。
- **単体テストスイートの拡充(§9、§11):** 辞書インデックス抽出、サブカテゴリ順整列、厳密モード、従来互換回帰を検証する15件のテスト（`tests/test_sort_update.py`）を追加し、既存テストを含む全25件の通過を確認した。
- 今後の課題からサブカテゴリ順ソート、厳密モード、`subcategories` 読み込み互換を完了分として除外・整理した(§8)。

v0.4の記述のうち、上記以外は変更しない。

## 1. 文書の目的

本書は、2026-10-30時点のLoRA-TagHelperの実装内容を、複数の開発環境で共有できる形にまとめる。v0.1の既存アプリ機能、v0.2で設計されたタグ整列・辞書運用、v0.3のJSON辞書連携とDanbooru Wiki由来の候補辞書生成、v0.4で追加した辞書補正ツール、およびv0.5で実装したサブカテゴリ順ソート・厳密モードを記録する。

本書では、実装済みの挙動を「現行仕様」、設計済みだが未実装の機能を「今後の課題」とする。

## 2. プロジェクト概要

- アプリ名: LoRA-TagHelper
- 目的: LoRA学習用画像と対応する`.txt`キャプションの確認、タグ整理、整列、保存
- 言語・GUI: Python / PySide6
- 起動ファイル: `lora-taghelper.py`
- アプリ本体: `lora_taghelper.py`
- 主なモジュール:
  - `core/`: タグ解析、データセット、設定、ソート、辞書ローダー、バックアップ、履歴
  - `ui/`: データセット、タグ確認、プレビュー、履歴、設定の画面
  - `tools/`: アプリから独立した辞書取得・生成・補正スクリプト

アプリの通常処理はローカルで動作する。Danbooru APIへの通信は、単体辞書生成ツール(§6.1、§6.2)を実行した場合に限る。辞書補正ツール(§6.3)およびアプリ本体は通信しない。

## 3. 設計原則

1. 保存確定までは画像や`.txt`の原本を直接更新しない。
2. 整列・編集結果はプレビューで確認してから保存する。
3. 保存前にバックアップを作り、変更をUndoできるようにする。
4. 外部由来の辞書は候補として扱い、人が確認してからアプリへ設定する。
5. JSON辞書が設定されている場合は、そのカテゴリ順、大分類、サブカテゴリ順をソートに使う。
6. JSON辞書を解除した場合は、既存の組み込み辞書・ユーザーカスタム辞書へ戻る。
7. 新機能追加時も、既存設定ファイルや従来ソート動作との後方互換性を維持する。

## 4. 現行アプリ機能

### 4.1 データセットとタグ編集

- 画像フォルダーを読み込み、画像と同名の`.txt`を対応付ける。
- タグは`original_tags`と`current_tags`で保持し、変更状態を比較する。
- 自動削除タグと要確認タグを設定できる。
- タグごとの対象画像確認、タグの追加・削除、重複整理、キャプション編集に対応する。
- Undoで直前の一括変更を戻せる。
- 保存前に差分を確認し、保存時は元の`.txt`をバックアップしてから更新する。

### 4.2 ソート

プレビュー画面のオートソートは、先頭固定タグ数、個別位置指定、カテゴリ順、辞書インデックス、厳密モード設定を受け取って実行する。

- `fixed_positions`: タグの個別位置指定（1始まりの絶対位置）。先頭固定やカテゴリ順より優先される。
- `fixed_tag_count`: 先頭から固定するタグ数。UIでは0〜20を指定する。固定範囲のタグは順序を変えない。
- 残りのタグをカテゴリ別にバケット分類し、指定カテゴリ順（`effective_order`、末尾は常に`other`）で並べる。
- **大分類内の整列順（v0.5新仕様）:**
  - JSON辞書のインデックス（`tag_dict_index`）が存在する場合、各大分類バケット内を辞書の出現順（サブカテゴリ順）で昇順ソートする。
  - 辞書未登録タグは辞書登録タグの後ろ（`float('inf')` 扱い）に配置される。
  - 同じ辞書インデックスを持つタグ同士、および未登録タグ同士は、**入力時の相対順序を維持する（安定ソート）**。
  - JSON辞書未設定時（従来モード）は、従来通りバケット内の全タグが入力時の相対順序を維持する。
- `other` カテゴリは常に末尾に置く。
- ソート結果はプレビューに反映し、保存確定後に`.txt`へ書き込む。

### 4.3 JSON辞書の設定と適用

設定画面の「タグ自動整列・辞書設定」タブからJSON辞書を選択できる。

- JSONファイルを選択すると、辞書を読み込み、カテゴリ数とタグ数を表示する。
- 保存時に辞書構造を検証する。読み込み不能な辞書は保存できない。
- JSON辞書使用中は旧手動グループ順・旧ユーザーカスタム辞書の編集を無効化する。
- JSON辞書使用中は旧手動設定の値を上書きしない。
- JSON辞書を解除すると、保存されている旧グループ順・旧カスタム辞書を再び使用する。
- **厳密モード設定（v0.5新仕様）:**
  - チェックボックス「JSON辞書にないタグを 'その他' に送る（厳密モード）」を備える。
  - JSON辞書パスが空のときはグレーアウト（無効化）される。
- 辞書が不正な場合、オートソートはUndo状態を積む前に停止してエラーを表示する。

設定ファイル（`config.json`）の主要項目:

- `tag_dictionary_path`: 選択中のJSON辞書パス
- `tag_dictionary_mode`: `json`または`legacy`のモード情報
- `fixed_tag_count`: 先頭固定タグ数
- `fixed_tag_positions`: タグごとの個別位置指定マップ
- `sort_strict_mode`: 厳密モードの有効/無効（真偽値、v0.5追加、省略時 `false`）
- `tag_group_order`: 旧モードで使用するカテゴリ順
- `tag_dictionary_group_order`: JSON辞書使用時のカテゴリ順
- `custom_tag_groups`: 旧モードのユーザーカスタム分類
- `other_position`: 予約設定（現行ソートでは常に末尾）

### 4.4 辞書JSON形式

基本形式:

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

`category_order` は大分類の並び順、`categories.<id>.tags` はその大分類に属するタグ一覧（サブカテゴリ順に連結）。`aliases` は別名から正規タグへの対応を保持する。

#### 4.4.1 サブカテゴリ付き辞書

大分類のカテゴリに、任意キー `subcategories` を持たせる。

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

- `tags` はサブカテゴリを順に連結した平坦な配列である。
- `build_tag_dict_index()` は各大分類の `tags` 配列内における出現インデックス（0始まり）を生成し、ソートエンジンに渡す。
- `subcategories` キーは内訳の保持用であり、存在していてもローダーや検証処理を阻害しない。
- 1つのタグは1つのサブカテゴリにのみ属する。重複登録は補正ツールが防止する。

## 5. ソートの分類・整列規則

タグは小文字化し、アンダースコアを空白に置き換えて照合する。

### 5.1 分類優先順位（`TagSorter.get_tag_group`）

モードによって以下の2系統の動作を行う。

#### ① 通常モード（`strict_mode=False`、デフォルト）
1. 設定JSON辞書から展開したカスタム辞書（完全一致）
2. 組み込みDanbooru辞書（完全一致）
3. ルールベースのprefix/suffix/contains/exact判定
4. いずれにも一致しない場合は `other`

#### ② 厳密モード（`strict_mode=True`）
1. 設定JSON辞書から展開したカスタム辞書（完全一致）
2. **辞書に登録されていないタグは、組み込み辞書やルールベース判定を行わず即座に `other` とする。**
   - ※辞書未登録タグが組み込み辞書の旧分類（`clothing`, `face_hair` 等）に拾われて順序が乱れるのを完全に防止する。

### 5.2 バケット内整列規則（`TagSorter.sort_caption_tags`）

各大分類バケットに振り分けられたタグは、以下の基準で整列される。

1. **辞書インデックス（`dict_index`）の昇順:**
   - 辞書に定義された出現順（サブカテゴリ順: 例: `tops` → `bottoms` → `footwear`）に従って並ぶ。
2. **未登録タグの後置:**
   - 辞書に存在しないタグは `float('inf')` 扱いとなり、辞書登録タグ群の末尾にまとめられる。
3. **相対順序の維持（安定ソート）:**
   - 同じ辞書インデックスを持つタグ同士（同一サブカテゴリ内やエイリアス）、および未登録タグ同士は、元のキャプションでの出現順を維持する。

### 5.3 照合ルール

- 照合は完全一致である。「色+名詞」のタグ（例: `white shirt`、`black thighhighs`）は、辞書に個別に登録されている必要がある（補正ツール §6.3 が自動展開して収録済み）。
- グループ順にない分類IDは `other` として扱う。
- `other` は常に全カテゴリの末尾に配置される。

## 6. 単体辞書生成フロー

辞書生成はアプリ機能ではなく、`tools/` 配下の独立CLIで行う。

### 6.1 推奨経路: Wikiグループを基準にする

実行スクリプト: `tools/build_wiki_tag_dictionary.py`  
既定の取得元とカテゴリ対応: `tools/tag_group_sources.json`

| 出力カテゴリ | Danbooru Wikiの取得元 |
| --- | --- |
| `hair` | `tag_group:hair_color`, `tag_group:hair_styles` |
| `eyes` | `tag_group:eyes_tags` |
| `body_parts` | `tag_group:body_parts` |
| `attire` | `tag_group:attire` |
| `expression` | `tag_group:face_tags` |
| `face` | 顔部位の派生カテゴリ |

採用条件: 一般タグ (category 0)、投稿数が `min_posts`（既定500）以上、かつ非廃止タグ。

### 6.2 補助経路: 投稿数順タグ一覧

- `tools/fetch_danbooru_tags.py`: 投稿数順にタグを取得してJSONに保存。
- `tools/build_seed_dictionary.py`: ベース辞書と照合してシード辞書を生成。

### 6.3 辞書補正ツール

実行スクリプト: `tools/refine_tag_dictionary.py`  
設定ファイル: `tools/refine_overrides.json`

シード辞書に対して以下の後処理を通信なしで行う:
1. `remove`: 不要タグの削除
2. `move_by_regex`: 正規表現によるカテゴリ間移動
3. `attire_split`: 衣装タグを正規表現で詳細サブカテゴリ（`headwear`, `footwear`, `handwear`, `legwear`, `neckwear`, `bottoms`, `tops`, `outfit`, `attire`）へ分割
4. `force`: 頻出タグ（`1girl`, `solo`, `bangs`, `standing` 等）の手動強制登録
5. 色バリアント展開: `variant_colors` × `variant_nouns` による「色+名詞」タグ（例: `white shirt`）の自動登録
6. 重複・整合性の検証

### 6.4 大分類への集約

補正ツールは `refine_overrides.json` の `groups` に従い、20の詳細サブカテゴリを7つの大分類へ集約して出力する。

| 大分類ID | ラベル | 内包サブカテゴリ |
| --- | --- | --- |
| `subject` | 人数・被写体 | `subject` |
| `appearance` | 外見(髪・目・顔・体) | `hair`, `eyes`, `face`, `body_parts` |
| `attire` | 衣装 | `outfit`, `headwear`, `neckwear`, `tops`, `bottoms`, `legwear`, `footwear`, `handwear`, `attire` |
| `expression` | 表情 | `expression` |
| `action` | ポーズ・持ち物 | `pose`, `object` |
| `scene` | 構図・背景 | `composition`, `background` |
| `other` | その他 | なし（常に末尾） |

アプリ用辞書: `output/tag_dictionary_refined.json`（総タグ数約2,907件）

## 7. データ保護と保存

- ソートはメモリ上の `current_tags` に反映する。
- ソート実行前にUndo用状態を `BackupManager` へ保存する。
- 保存画面でユーザーが「確定して保存」をクリックした場合のみ `.txt` を上書きする。
- 保存前に既存テキストを `.lora_taghelper_backups/` へ退避する。
- 保存後も履歴・差分確認の既存フローを利用できる。

## 8. 現行実装の制約と今後の課題

以下は設計検討中または将来の課題として継続管理する。

- `trigger_start_index`、`trigger_count`、`trigger_mode`、`fixed_trigger_tags` による柔軟なトリガー領域指定（現在は `fixed_tag_count` と `fixed_positions` で対応）。
- `other_position` 設定値による `other` 配置変更（現在は末尾固定）。
- アプリ内でのJSON辞書タグ編集・変更履歴・差分監査。
- Danbooruのalias API取得、AIによる分類提案、APIからの継続自動更新。
- 辞書更新後の自動リロード（現在は設定画面でファイルを再選択して保存）。
- Wikiからの追加取得（`tag_group:headwear`, `posture`, `backgrounds` 等を取得元に加え、手動 `force` リストを減らす）。
- `attire` のWiki構造成分に基づく細分化。
- `force` リスト・色バリアントの実在タグAPI確認。

## 9. 主な実装ファイル

- `core/tag_sorter.py`: タグ分類、固定先頭/個別位置固定、サブカテゴリ順バケットソート、厳密モード
- `core/tag_dictionary.py`: JSON辞書読み込み、カテゴリ順・タグ分類・辞書インデックス（`build_tag_dict_index`）生成
- `core/config_manager.py`: 設定値・JSON辞書・厳密モード（`sort_strict_mode`）へのアクセス
- `ui/views/settings_view.py`: JSON辞書の選択、検証、厳密モードチェックボックス、設定保存
- `ui/views/preview_view.py`: オートソート実行（辞書インデックス・厳密モード連携）とプレビュー反映
- `tests/test_tag_sorter.py`: 基本ソート機能の単体テスト
- `tests/test_tag_dictionary_loader.py`: 辞書ローダーの単体テスト
- `tests/test_sort_update.py`: v0.5追加のサブカテゴリ順ソート・厳密モード・辞書インデックス抽出の単体テスト（15件）
- `tools/build_wiki_tag_dictionary.py`: Wiki分類を使った候補辞書生成
- `tools/refine_tag_dictionary.py`: シード辞書の補正と大分類への集約
- `tools/refine_overrides.json`: 補正定義ファイル

## 10. v0.5の完了条件

v0.4の完了条件に加え、次を満たすこと。

- 設定画面でJSON辞書を設定した場合、各大分類内でサブカテゴリ順（辞書の `tags` 配列順）にタグが整列される。
- 辞書未登録タグが、同じ大分類内の辞書登録タグの後ろに配置される。
- 同じサブカテゴリ内、および未登録タグ同士の入力時相対順序が維持される（安定ソート）。
- 設定画面で「厳密モード」を有効化した場合、JSON辞書にないタグが組み込み辞書へフォールバックせず `other` に集約される。
- 設定画面で厳密モードの設定が保存され、次回起動時およびオートソート実行時に正しく反映される。
- JSON辞書未設定時は、厳密モードチェックボックスが無効化され、従来のソート動作（入力順維持・組み込み辞書フォールバック）が維持される。
- `subcategories` キーを持つ辞書をロードしてもエラーにならず正常に動作する。
- 全25件の単体テスト（`test_tag_sorter.py`, `test_tag_dictionary_loader.py`, `test_sort_update.py`）が通過する。

## 11. 検証状況(2026-10-30時点)

- **単体テスト:** `tests/test_sort_update.py`（15件）、`tests/test_tag_sorter.py`（7件）、`tests/test_tag_dictionary_loader.py`（3件）の全25件を実行し、全てパスすることを確認済み。
- **サブカテゴリ順整列:** 逆順で入力された衣装タグ（`[shoes, skirt, shirt]`）が、大分類 `attire` 内で正しく `[shirt, skirt, shoes]`（tops → bottoms → footwear）に整列されることを単体テストで確認済み。
- **厳密モード:** 辞書未登録タグ（例: `smile` 等）が、通常時はフォールバック分類され、厳密モード有効時は確実に `other` へ送られることをテストで確認済み。
- **後方互換性:** `tag_dict_index=None` または JSON辞書未指定時の入力順維持、先頭固定（`fixed_count`）および個別位置指定（`fixed_positions`）のオーバーライドが壊れていないことを回帰テストで確認済み。
- **構文検証:** 変更した全モジュール（`tag_dictionary.py`, `tag_sorter.py`, `config_manager.py`, `settings_view.py`, `preview_view.py`）について `py_compile` による構文チェックをパス済み。

