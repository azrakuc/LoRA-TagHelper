# LoRA-TagHelper 仕様書 v0.2

## 1. 目的

v0.2 では、既存の安全なタグ削除・履歴管理を維持しつつ、Danbooruタグを前提とした自動整列とローカル辞書運用を導入する。

本バージョンの重点は以下の2点である。

- 指定されたトリガー範囲に応じて、タグの先頭位置を柔軟に制御できること
- ローカル辞書のバックアップと差分更新を行い、環境破壊を避けながら辞書を育てられること

---

## 2. v0.2 の設計方針

### 2.1 基本原則

1. 既存の `current_tags` / `original_tags` の比較ロジックは維持する
2. 保存前に差分確認を行う
3. AI は候補提案に限定し、最終決定はユーザーが行う
4. 辞書の変更は全データの丸ごとバックアップではなく差分保存で行う
5. トリガーは固定位置ではなく、ユーザーが構成可能な範囲で扱う

### 2.2 追加する責務

- トリガー設定の定義と適用
- タグ分類と整列の実行
- ローカル辞書の管理
- 差分バックアップとロールバック
- AI補助レビュー

---

## 3. 役割別ドキュメント一覧

v0.2 は以下の設計書に分割して管理する。

- [docs/v0.2/01_tag_sorting_overview.md](docs/v0.2/01_tag_sorting_overview.md)
- [docs/v0.2/02_trigger_rule_design.md](docs/v0.2/02_trigger_rule_design.md)
- [docs/v0.2/03_dictionary_design.md](docs/v0.2/03_dictionary_design.md)
- [docs/v0.2/04_backup_and_audit_design.md](docs/v0.2/04_backup_and_audit_design.md)
- [docs/v0.2/05_dictionary_seed_source_design.md](docs/v0.2/05_dictionary_seed_source_design.md)
- [docs/v0.2/06_dictionary_seed_builder_workflow.md](docs/v0.2/06_dictionary_seed_builder_workflow.md)
- [docs/v0.2/07_source_selection_and_seed_scope.md](docs/v0.2/07_source_selection_and_seed_scope.md)
- [docs/v0.2/09_dictionary_build_steps.md](docs/v0.2/09_dictionary_build_steps.md)
- [docs/v0.2/10_standalone_seed_builder.md](docs/v0.2/10_standalone_seed_builder.md)

本書は全体像のまとめであり、詳細仕様は各役割ごとの設計書で管理する。

---

## 4. 機能要件

### 4.1 タグ整列ルール

タグは以下の順で並べる。

1. トリガー
2. 身体特徴
3. 衣装
4. 表情
5. カメラ
6. その他

ただし、トリガーは「例として先頭2件に固定」ではなく、ユーザーが設定した範囲に応じて任意の開始位置と個数を決められる。

### 4.2 トリガー設定

- `trigger_start_index`: 先頭から何番目からトリガーに含めるか
- `trigger_count`: 何個をトリガーとするか
- `trigger_mode`: `fixed`, `custom`, `disabled` のいずれか
- `fixed_trigger_tags`: 強制的に先頭に置くタグ一覧

例:

- `trigger_start_index = 0`
- `trigger_count = 3`
- 先頭3件までをトリガー領域とする

または:

- `trigger_start_index = 2`
- `trigger_count = 4`
- 3〜6番目までをトリガーとして扱う

### 4.3 辞書の運用

- ローカルJSON辞書を使用する
- Web公開の Danbooru タグデータを元にひな形辞書を作成する
- 新規タグは未分類状態として保留できる
- 既知タグはグループ・優先度・固定位置を持つ
- 誤判定は手動修正またはAI候補提示で調整する
- 辞書は自動更新と手動更新を両立させる

### 4.4 Web公開辞書からの初期辞書作成方針

初期辞書の最初の作業として、Danbooruの公開されているタグ情報を取得し、最小構成のローカル辞書を作る。

- 取得元は公開されているタグAPIまたは公開ダンプを優先する
- 公式のタグ一覧や公開ミラーから `.json` / `.csv` / `.tsv` を取得する
- 取得したエントリから `tag`, `category`, `post_count`, `is_locked` を抽出する
- 抽出後、ローカルの分類ルールにマッピングして seed ファイルを生成する
- 生成した seed は手動レビュー後に正式辞書として採用する

この工程は実装の最初に行い、辞書の空白からの設計ではなく、既存の公開データを再利用することで運用開始を速める。

### 4.5 バックアップポリシー

- 全データの丸ごとバックアップは行わない
- 差分更新のみを保持する
- 変更履歴と差分のハッシュを記録する
- 破損時は直近の有効な差分を適用して巻き戻す
- 辞書変更による異常は「差分監査」機能で検出する

---

## 5. 非機能要件

- データを誤って壊さないことを最優先する
- 変更は追跡可能であること
- AI が誤った判断をしても、ロールバックできること
- ローカル運用が前提であり、外部API依存を最小化すること
- 既存の `config.json`, `history.json`, `.txt` 保存プロセスと互換性を保つこと

---

## 6. 実装対象

### 6.1 追加予定のコンポーネント

- `TagSortingEngine`
- `TriggerRuleManager`
- `TagDictionaryManager`
- `TagClassifier`
- `DictionaryBackupManager`
- `AIAssistReview`

### 6.2 既存との接続点

- `core/config_manager.py`
- `core/history_manager.py`
- `core/tag_cleaner.py`
- `core/tag_parser.py`
- `core/dataset.py`

---

## 7. v0.2 の結論

v0.2 では、タグ整列と辞書運用を「安全に自動化する」ことを主眼に置く。

特に重要なのは次の2点である。

- トリガーは固定ではなく、ユーザーが定義した任意範囲に対応する
- 辞書更新は全バックアップを避けて、差分ベースで安全に管理する

これにより、AI支援とローカル辞書の両方を活かしながら、誤判定や環境破壊を抑えた実運用向け設計へ進める。
