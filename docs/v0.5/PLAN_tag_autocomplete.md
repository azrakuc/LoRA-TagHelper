# タグ入力補助（オートコンプリート）機能 実装計画書

**対象バージョン:** v0.6 新機能  
**作成日:** 2026-10-31  
**ステータス:** 実装済み（Phase 1〜3）。Phase 4の動作確認は未実施。

---

## 1. 目的と概要

LoRA学習用キャプション編集において、Danbooru形式のタグ入力を支援する。ユーザーが入力欄に**3文字以上**入力した時点で、マッチするDanbooruタグ候補を予測ポップアップ（ドロップダウン）として表示し、Tab/Enterキーやクリックで自動補完する機能を実装する。

### 採用する辞書データ
ユーザーが所持・導入する **`danbooru-machine-jp.csv`**（約10万件のDanbooruタグ＋日本語訳対応データ）をメインデータソースとして使用する。

---

## 2. ユーザー指示への対応方針

### ① GitHub 管理外とする
- `danbooru-machine-jp.csv` および辞書CSVファイルは容量が大きいため、**リポジトリにはコミットせず `.gitignore` の対象**とする。
- アプリは `output/danbooru-machine-jp.csv` を自動で読み込み、CSV不在時は組み込み辞書と設定中JSON辞書でフォールバックする。
- 利用者は各自でCSVファイルを配置して利用する運用とする。

### ② タグの絞り込み（type / 投稿数）の扱い
- **結論: 複雑な絞り込み設定は一切不要で、そのまま読み込むだけで最適に動作する。**
- `danbooru-machine-jp.csv` は最初からDanbooruの頻出タグ順（`1girl`, `solo`, `long_hair`, `breasts`, `smile`...）で並んでいるため、複雑な条件判定を行わなくても上位の人気タグが自然に優先表示される。

### ③ ポップアップの外観スタイリング（ダークテーマ対応）
- 既存のアプリデザイン（`ui/style.py` のダークテーマ）に完全一致したカスタムスタイルを適用する。
- 補完候補には **「英語タグ名（スペース区切り）」に加えて「日本語訳」を薄い文字色で併記** し、意味を確認しながら入力できるようにする。

---

## 3. データフォーマットと読み込み仕様

### 3.1 CSV構造 (`danbooru-machine-jp.csv`)
2カラム・カンマ区切り（UTF-8）:
```csv
1girl,一人の女の子
solo,一人の女の子
highres,高画質
long_hair,ロングヘア
breasts,胸
looking_at_viewer,鑑賞者を見る
blush,赤面
smile,笑顔
```

### 3.2 内部インデックス化
- **表記変換**: タグ名のアンダースコア（`_`）はスペース（` `）に変換して保持（アプリ標準のキャプション形式に統一）。
- **日本語訳の保持**: タグ名に対応する日本語訳をペアで保持。
- **候補表示形式**: ポップアップ内では `long hair  — ロングヘア` のように見やすく表示。
- **確定時の挿入形式**: 決定時は英語タグ（`long hair, `）のみを入力欄へ挿入。
- **メモリ・速度対策**: 先頭30,000〜50,000件程度（または全件）をインデックス化。Pythonのリスト・辞書処理により、10万件あってもミリ秒単位で高速検索可能。

---

## 4. 要件仕様

### 4.1 発火条件とマッチング規則
- **発火閾値**: 入力中のタグが**3文字以上**（`len >= 3`）の場合にサジェストを表示する（3文字未満は非表示）。
- **正規化照合**: アンダースコア・スペース、大文字・小文字を統一して照合（`core/tag_dictionary.normalize_tag()` を流用）。
- **マッチング方式**: **前方一致（Prefix Match）**。
  - 例: `shi` → `shirt`, `short hair`, `shine`
- **日本語入力での検索対応（オプション拡張）**:
  - `ろ yaml` や `えがお` 等の日本語入力でも英語タグ候補を引けるように設計を考慮。
- **候補件数**: 最大12〜15件を表示（スクロール可能）。

### 4.2 カンマ区切り（複数タグ連続入力）への対応
- 入力欄全体ではなく**「現在カーソルが存在する最新のトークン（最後のカンマ以降の文字列）」**を補完対象とする。
  - 例: `1girl, solo, blu|` → `blu` を対象にサジェストを表示。
- 確定時は現在トークンを選択された英語タグに置換し、末尾に `, ` を自動付加して直ちに次のタグ入力へ移行。

### 4.3 キーボード / マウス操作
- `↓` / `↑`: 候補リストの上下移動。
- `Tab` / `Enter`: 選択中候補の確定・補完。
- `Esc`: ポップアップを閉じる。
- マウスクリック: 候補の確定・補完。
- **Enter キー競合防止**: ポップアップ表示中に Enter を押した場合は「補完確定」のみを行い、画面側の「タグ追加処理（`returnPressed`）」が誤発火しないようイベントを制御する。

---

## 5. UIスタイリング設計（ダークテーマ）

ポップアップ（`QListView` / `QCompleter`）に以下のダークテーマスタイルを適用:

```css
QListView {
    background-color: #18181b;
    border: 1px solid #3f3f46;
    border-radius: 6px;
    padding: 4px;
    color: #f4f4f5;
    font-size: 12px;
    outline: none;
}
QListView::item {
    padding: 5px 8px;
    border-radius: 4px;
}
QListView::item:hover {
    background-color: #27272a;
    color: #ffffff;
}
QListView::item:selected {
    background-color: #2563eb;
    color: #ffffff;
}
```

---

## 6. 対象入力フォーム

| 優先度 | 画面 | 対象ウィジェット | 役割 |
|---|---|---|---|
| **Phase 3A** | **タグ確認画面 (`tag_check_view.py`)** | `self.txt_add_tag` (`QLineEdit`) | 選択した画像群にタグを一括追加する入力欄 |
| **Phase 3B** | **設定画面 (`settings_view.py`)** | `TagListEditor.txt_new_tag` (`QLineEdit`) | 削除タグ、要チェックタグ、カスタム辞書へのタグ追加欄 |
| **将来拡張** | **キャプション編集欄** | `QTextEdit`（複数行欄） | 必要に応じて個別編集テキストエリアへ展開 |

---

## 7. アーキテクチャ設計

### 7.1 クラス構成
```
LoRA-TagHelper/
├── core/
│   └── tag_suggester.py               # [新規] CSV読み込み、インデックス構築、高速検索
├── ui/
│   └── widgets/
│       └── tag_autocomplete_line_edit.py  # [新規] カンマ区切り対応 QLineEdit（QCompleter内蔵）
├── tests/
│   └── test_tag_suggester.py          # [新規] 単体テスト
```

### 7.2 依存関係と初期化
- `TagCheckView` や `TagListEditor` は `ConfigManager` を直接持たないため、`TagAutocompleteLineEdit.set_suggester(suggester)` メソッドにより、`MainWindow` または親Viewから後付けでサジェスターを注入する設計とする。

---

## 8. 実装ロードマップ

```
Phase 1: コアロジック実装 (完了: core/tag_suggester.py)
  ├─ danbooru-machine-jp.csv の読み込み（アンダースコア→スペース変換、日本語訳保持）
  ├─ CSV不在時のフォールバック処理（BUILTIN_TAG_DICT + JSON辞書タグ）
  ├─ 前方一致検索メソッドの実装（3文字以上判定）
  └─ tests/test_tag_suggester.py による単体テスト

Phase 2: UIコンポーネント実装 (完了: ui/widgets/tag_autocomplete_line_edit.py)
  ├─ QLineEdit のサブクラス化
  ├─ カンマ区切りトークンの抽出と QCompleter 連携
  ├─ ポップアップのダークテーマスタイリング適用
  └─ Enter キー・Tab キー・Esc キーのイベント制御（誤送信防止）

Phase 3: 画面への組み込み (完了)
  ├─ ui/views/tag_check_view.py (txt_add_tag の置き換え)
  ├─ ui/views/settings_view.py (TagListEditor の入力欄の置き換え)
  └─ ui/main_window.py (TagSuggester の生成と各入力欄への注入)

Phase 4: 検証と Git 設定
  ├─ [完了] .gitignore にCSVファイルの除外設定を追加
  ├─ [未実施] 3文字判定・日本語表示・Enter補完・連続入力の動作確認
  └─ [未実施] 既存テスト全件実行による回帰テスト
```
