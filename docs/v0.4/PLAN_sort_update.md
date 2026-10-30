# ソート機能更新 実装計画書

**対象仕様:** `SPEC_v0_4.md`  
**作成日:** 2026-10-30  
**ステータス:** 計画中（未実装）

---

## 1. 目的と背景

`SPEC_v0_4.md` の v0.4 追加仕様（§4.4.1、§6.4、§8）を受けて、ソート機能を以下の2点について拡張する。

1. **サブカテゴリ順のソート反映（§8 の「今後の課題」解消）**  
   補正済み辞書の `tags` 配列はサブカテゴリ順に連結されている。現行ソートは大分類（`category_order`）単位でバケット分けした後、バケット内部の順序を入力順のまま維持する。そのため、同じ大分類 `attire` 内でも衣装タグがサブカテゴリ順（tops → bottoms → legwear → footwear など）に並ばない。辞書の `tags` 配列内インデックスをソートキーとして使うことでこれを解消する。

2. **厳密モード（§8 の「今後の課題」解消）**  
   JSON辞書設定時も、辞書に未登録のタグが組み込みDanbooru辞書やルールベース判定に拾われ、意図しないカテゴリへ落ちることがある（§5 の問題）。JSON辞書未登録タグを組み込み辞書へフォールバックさせず、強制的に `other` へ送るオプションを追加する。

---

## 2. 設計方針

### 2.1 サブカテゴリ順ソートの核心

仕様書 §4.4.1 に明記されているとおり、**アプリ用辞書の大分類の `tags` はサブカテゴリ順に連結された平坦な配列**である。

```
categories.attire.tags = [
  "school uniform",          # outfit
  "hat",                     # headwear
  "shirt",                   # tops
  "skirt",                   # bottoms
  "thighhighs",              # legwear
  "shoes"                    # footwear
]
```

各タグの `tags` 配列内でのゼロ始まりインデックスを「辞書インデックス (`dict_index`)」と呼ぶ。バケット内でこのインデックス順にソートすることで、サブカテゴリの順序が自然に反映される。

### 2.2 変更の最小化原則

- **現行 API の型シグネチャを変えない。** `build_custom_tag_dict()` の戻り値は引き続き `Dict[str, str]`（タグ→カテゴリID）とし、呼び出し元を壊さない。
- **別関数を追加する。** 辞書インデックス情報の取得用に `build_tag_dict_index()` を新規追加する。
- **バケット内にソートを追加する。** `TagSorter.sort_caption_tags()` のバケット内処理を「入力順維持のまま追加」から「辞書インデックス順にソートして追加」へ切り替える。

### 2.3 厳密モードの実装箇所

厳密モードは `TagSorter.get_tag_group()` 内の分岐として追加する。`strict_mode=True` の場合、カスタム辞書（JSON辞書から展開したもの）に見つからないタグは即座に `other` を返し、組み込み辞書・ルールベース判定をスキップする。ソートキーとは分離する。

### 2.4 厳密モードのデフォルト

`False`（従来互換）とする。JSON辞書設定中でも、既存ユーザーの動作を自動で変更しない。UIから明示的に有効化する。

---

## 3. 変更ファイルと変更内容

### Phase 1 — `core/tag_dictionary.py`

#### 追加: `build_tag_dict_index()`

```
Dict[str, int]  # 正規化済みタグ → tags 配列内ゼロ始まりインデックス
```

- 辞書の `categories.<id>.tags` 配列を順に走査し、各タグの出現位置を記録する。
- `aliases` の別名も正規タグの `dict_index` と同じインデックスにマッピングする。
- 辞書に登録されていないタグは含まない（呼び出し側で `INF` 相当として扱う）。
- `subcategories` キーの有無にかかわらず動作する（`tags` 配列のみ参照するため）。
- `__all__` に追加する。

### Phase 2 — `core/tag_sorter.py`

#### 変更: `TagSorter.get_tag_group()` — 厳密モード引数の追加

```python
@staticmethod
def get_tag_group(
    tag: str,
    custom_dict: Optional[Dict[str, str]] = None,
    legacy_group_map: Optional[Dict[str, str]] = None,
    strict_mode: bool = False,        # 新規追加
) -> str:
```

- `strict_mode=True` かつ `custom_dict` が存在する場合:
  - カスタム辞書（JSON展開分）に見つかれば通常どおり返す。
  - 見つからなければ即座に `"other"` を返す（組み込み辞書・ルール判定をスキップ）。
- `strict_mode=False`（デフォルト）は現行動作と完全に同じ。

#### 変更: `TagSorter.sort_caption_tags()` — 辞書インデックス引数とバケット内ソートの追加

```python
@classmethod
def sort_caption_tags(
    cls,
    tags: List[str],
    fixed_count: int = 1,
    group_order: Optional[List[str]] = None,
    custom_dict: Optional[Dict[str, str]] = None,
    legacy_group_map: Optional[Dict[str, str]] = None,
    fixed_positions: Optional[Dict[str, int]] = None,
    tag_dict_index: Optional[Dict[str, int]] = None,   # 新規追加
    strict_mode: bool = False,                         # 新規追加
) -> List[str]:
```

- `tag_dict_index` が渡された場合、バケット内のタグを `dict_index` の昇順でソートする。
- 同じ `dict_index` を持つタグ（辞書重複登録は補正ツールが防ぐが念のため）は元の入力順で安定する。
- 辞書に登録されていないタグの `dict_index` は `float('inf')` として扱い、バケット末尾へ送る（辞書タグと未登録タグが混在するカテゴリで意図通りになる）。
- `tag_dict_index=None`（デフォルト）の場合は現行の入力順維持と完全に同じ動作とする（後方互換）。
- `strict_mode` は `get_tag_group()` へそのまま渡す。

#### 変更: `TagSorter.sort_dataset()` — 新引数の伝搬

```python
@classmethod
def sort_dataset(
    cls,
    dataset: DatasetModel,
    fixed_count: int = 1,
    group_order: Optional[List[str]] = None,
    custom_dict: Optional[Dict[str, str]] = None,
    legacy_group_map: Optional[Dict[str, str]] = None,
    fixed_positions: Optional[Dict[str, int]] = None,
    source_tags_by_path: Optional[Dict[str, List[str]]] = None,
    tag_dict_index: Optional[Dict[str, int]] = None,   # 新規追加
    strict_mode: bool = False,                         # 新規追加
) -> int:
```

- 各画像の `sort_caption_tags()` 呼び出しに `tag_dict_index` と `strict_mode` を追加するだけ。

### Phase 3 — `core/config_manager.py`

#### 追加: `sort_strict_mode` プロパティ

```python
@property
def sort_strict_mode(self) -> bool:
    return self.config.get("sort_strict_mode", False)

@sort_strict_mode.setter
def sort_strict_mode(self, value: bool) -> None:
    self.config["sort_strict_mode"] = bool(value)
```

- キー名: `sort_strict_mode`
- デフォルト: `False`（既存設定ファイルには存在しないため省略時は `False`）

#### 追加: `get_tag_dictionary_index()` メソッド

```python
def get_tag_dictionary_index(self) -> Optional[Dict[str, int]]:
    """JSON辞書設定時にタグ→辞書インデックスの辞書を返す。未設定時は None。"""
    path = self.tag_dictionary_path
    if not path:
        return None
    dictionary = self.load_tag_dictionary_data()
    if not dictionary:
        return None
    return build_tag_dict_index(dictionary)   # Phase 1 で追加した関数
```

### Phase 4 — `ui/views/settings_view.py`

#### 追加: 厳密モードの設定UI（「タグ自動整列・辞書設定」タブ内）

- `QCheckBox` を1つ追加。ラベル: 「JSON辞書にないタグを 'その他' に送る（厳密モード）」
- JSON辞書が未設定のとき（`legacy` モード）はグレーアウト（無効化）する。
- 設定変更時は `changed` シグナルを発火させて他の設定フィールドと統一した挙動にする。

#### 変更: `load_settings()` / 保存処理

- チェックボックスの状態を `config_mgr.sort_strict_mode` と双方向で同期する。
- JSON辞書パス選択の変更ハンドラで、チェックボックスの有効/無効をトグルする。

### Phase 5 — `ui/views/preview_view.py`

#### 変更: `_on_auto_sort_clicked()`

```python
tag_dict_index = (
    self.config_mgr.get_tag_dictionary_index() if self.config_mgr else None
)
strict_mode = (
    self.config_mgr.sort_strict_mode if self.config_mgr else False
)
```

- 取得した `tag_dict_index` と `strict_mode` を `TagSorter.sort_dataset()` へ渡す。
- 辞書読み込みエラーが発生した場合は既存のエラーハンドリング（`try/except` ブロック）内で捕捉する。

---

## 4. 後方互換性の整理

| 変更 | 既存への影響 |
|---|---|
| `get_tag_group()` への `strict_mode` 追加 | デフォルト `False` のため既存呼び出し元に影響なし |
| `sort_caption_tags()` への `tag_dict_index`, `strict_mode` 追加 | デフォルト `None`/`False` のため既存呼び出し元に影響なし |
| `sort_dataset()` への引数追加 | 同上 |
| `build_tag_dict_index()` の追加 | 新規追加のみ。既存 `build_custom_tag_dict()` は変更なし |
| `sort_strict_mode` プロパティの追加 | 設定ファイルにキーがない場合 `False` を返す。既存設定ファイルとの互換性を保つ |
| `get_tag_dictionary_index()` の追加 | 新規追加のみ |
| settings_view のチェックボックス追加 | UIの追加のみ。既存レイアウトには影響最小限にする |

---

## 5. 変更しないもの（スコープ外）

以下は本計画のスコープ外とし、引き続き「今後の課題」（§8）に残す。

- `trigger_start_index` / `trigger_count` / `trigger_mode` による柔軟なトリガー領域指定
- `other_position` 設定値による `other` 配置変更
- アプリ内でのJSON辞書タグ編集・変更履歴
- Danbooru alias API 取得 / AI分類提案 / 自動更新
- 辞書更新後の自動リロード

---

## 6. テスト方針

### 単体テスト (core 層)

- `build_tag_dict_index()`:
  - `subcategories` ありの辞書から正しいインデックスが返ること
  - `subcategories` なしの辞書（旧形式）でも正しいインデックスが返ること
  - `aliases` がある場合も正規タグのインデックスと同じ値になること

- `sort_caption_tags()`:
  - `tag_dict_index=None` のとき: 現行の入力順維持と同一結果になること（回帰）
  - `tag_dict_index` あり: バケット内がインデックス昇順になること
  - 辞書未登録タグが辞書登録タグの後に来ること（`inf` 扱い）
  - 先頭固定と `fixed_positions` の組み合わせが壊れないこと（回帰）

- `get_tag_group()`:
  - `strict_mode=False`: 現行と同一結果（組み込み辞書・ルールに落ちる）
  - `strict_mode=True`, `custom_dict` あり: 辞書未登録タグが `"other"` になること
  - `strict_mode=True`, `custom_dict=None`: 厳密モードが機能しないこと（辞書なしで厳密モードを使っても安全）

### 統合テスト (実アプリ確認)

- **補正済み辞書 (`tag_dictionary_refined.json`) を設定画面で読み込み、保存できること**（§10 完了条件）
- **`subcategories` キーを持つ辞書を読み込んでも設定画面が正常に表示されること**（§11 の未確認項目の解消）
- **頻出タグ (`1girl`, `solo`, `bangs`, `white shirt`, `standing`, `simple background` 等) が `other` に落ちずに大分類順で並ぶこと**（§10 完了条件）
- **衣装タグ（`shirt`, `skirt`, `thighhighs`, `shoes` 等）が tops → bottoms → legwear → footwear のサブカテゴリ順に整列されること**
- **厳密モード有効時に、JSON辞書に未登録のタグが `other` に集まること**
- **既存の回帰テストが通ること**（§10 完了条件）

---

## 7. 実装ロードマップ

```
Phase 1: core/tag_dictionary.py
  └─ build_tag_dict_index() を追加

Phase 2: core/tag_sorter.py
  ├─ get_tag_group() に strict_mode 引数を追加
  ├─ sort_caption_tags() に tag_dict_index / strict_mode を追加
  └─ sort_dataset() に引数を伝搬

Phase 3: core/config_manager.py
  ├─ sort_strict_mode プロパティを追加
  └─ get_tag_dictionary_index() を追加

Phase 4: ui/views/settings_view.py
  └─ 厳密モードのチェックボックスを追加

Phase 5: ui/views/preview_view.py
  └─ _on_auto_sort_clicked() で新引数を渡す

Phase 6: テスト実施
  ├─ 単体テスト (core 層)
  └─ 統合テスト (補正済み辞書 + 実アプリ確認)
```

各 Phase は独立して実装・レビューできる。Phase 1〜3 は UI を伴わないため自動テストのみで検証可能。Phase 4〜5 は UI 変更のため手動確認が必要。

---

## 8. 設定ファイルの変化

既存の設定ファイル（例: `settings.json`）に追加されるキー:

```json
{
  "sort_strict_mode": false
}
```

このキーが存在しない既存設定ファイルは、読み込み時に `False` として扱われ、追加はされない（`save()` を呼んだタイミングで書き込まれる）。

---

## 9. 関連ファイル一覧

| ファイル | 変更種別 |
|---|---|
| `core/tag_dictionary.py` | 関数追加 |
| `core/tag_sorter.py` | 引数追加・ロジック変更 |
| `core/config_manager.py` | プロパティ追加・メソッド追加 |
| `ui/views/settings_view.py` | UI要素追加 |
| `ui/views/preview_view.py` | ソート呼び出し変更 |
| `docs/v0.4/SPEC_v0_4.md` | 参照のみ（変更しない） |

