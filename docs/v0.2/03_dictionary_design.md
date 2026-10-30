# 03. ローカル辞書設計

## 1. 目的

Danbooruタグをローカル辞書で管理し、タグのグループ分類と整列を繰り返し改善できるようにする。

ここでは、辞書データと更新方針を定義する。

---

## 2. 保存形式

### 2.1 ファイル名

- `tag_dictionary.json`
- `tag_dictionary_history.json` など履歴分離を検討する

### 2.2 形式

```json
{
  "1girl": {
    "group": "trigger",
    "priority": 100,
    "fixed_position": 0,
    "is_manual_override": true,
    "confidence": 0.99,
    "aliases": ["one girl"],
    "source": "manual",
    "last_updated": "2026-10-28T12:00:00Z"
  },
  "smile": {
    "group": "expression",
    "priority": 70,
    "fixed_position": null,
    "is_manual_override": false,
    "confidence": 0.95,
    "aliases": [],
    "source": "auto",
    "last_updated": "2026-10-28T12:00:00Z"
  }
}
```

---

## 3. フィールド説明

- `group`: trigger / body / outfit / expression / camera / other
- `priority`: 並び順の優先度
- `fixed_position`: 固定位置がある場合の位置
- `is_manual_override`: 手動上書きかどうか
- `confidence`: 信頼度
- `aliases`: 類義語・表記揺れ
- `source`: manual / auto / ai
- `last_updated`: 更新日時

---

## 4. 辞書の更新ポリシー

### 4.1 手動更新

- GUI からタグを追加・削除・グループ変更できる
- 誤判定は手動で修正可能
- 手動更新は `manual_override` を有効にする

### 4.2 自動更新

- 保存済みの最終タグ順序を基準に、新規タグを辞書へ追加する
- 同一タグの既存エントリがある場合は上書きしない
- 自動更新には `source = auto` を付与する

### 4.3 AI補助更新

- AI は候補を提案するだけに留める
- 確定後に辞書へ反映する
- 反映時に `source = ai` を設定し、信頼度も残す

---

## 5. 安全性ルール

- 辞書の更新は差分単位で行う
- 新規タグの追加でも、全体の丸ごと置換をしない
- 変更履歴は要約と差分の両方を残す
- 破損検知時は直近の有効差分まで巻き戻す

---

## 6. 変更ログ

辞書更新時に以下を保存する。

- 変更前のキー値
- 変更後のキー値
- 変更理由
- 変更元（manual / auto / ai）
- 影響範囲

---

## 7. 実装責務

- `TagDictionaryManager`
  - 読み込み / 保存 / 差分生成
- `TagClassifier`
  - グループ判定
- `TagSortingEngine`
  - 辞書優先度に基づく順序算出

---

## 8. v0.2 の重要要求

- 辞書はローカルで管理されること
- 同一辞書でも手動更新と自動更新を両立すること
- 破壊的な全保存を避けること
- AIが提案した結果でも監査可能であること
