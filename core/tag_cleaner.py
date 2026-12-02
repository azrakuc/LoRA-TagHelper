from typing import List, Dict, Iterable, Set, Any
from .dataset import DatasetModel, ImageItem
from .tag_dictionary import normalize_tag
from .tag_parser import remove_exact_tag, deduplicate_tags, parse_tags, strip_tag_weight
from .tag_edit_service import MATCH_NORMALIZED, add_tags
from core.i18n import tr


def exclude_always_delete_tags(check_tags: List[str], always_delete_tags: List[str]) -> List[str]:
    """要チェックタグから問答無用の削除タグを除外する（同一タグは問答無用を優先, 要件5）。順序は維持。"""
    always_set: Set[str] = set(always_delete_tags)
    return [t for t in check_tags if t not in always_set]


class CheckTagSummary:
    def __init__(self, tag: str):
        self.tag: str = tag
        self.matching_items: List[ImageItem] = []
        self.action: str = "keep"  # 'keep', 'delete_all', 'delete_checked'

    @property
    def total_count(self) -> int:
        return len(self.matching_items)

    @property
    def checked_count(self) -> int:
        return sum(1 for item in self.matching_items if item.is_checked)

    @property
    def unchecked_count(self) -> int:
        return self.total_count - self.checked_count

    @property
    def status_display(self) -> str:
        if self.action == "delete_all":
            return tr("全削除")
        elif self.action == "delete_checked":
            return tr("確認済のみ削除")
        return tr("保留")


class TagCleaner:
    def __init__(self, dataset: DatasetModel):
        self.dataset: DatasetModel = dataset
        self.tag_summaries: Dict[str, CheckTagSummary] = {}
        self.always_removed_count: int = 0

    def auto_clean(self, always_delete_tags: List[str], check_before_delete_tags: List[str]) -> None:
        """
        要件6: 自動整理処理
        1. txt解析 (dataset読み込み済み)
        2. 問答無用の削除タグを削除
           (同一タグが両方にあれば問答無用の削除タグを優先)
        3. 削除前要チェックタグを検出
        4. タグごとの該当画像数を集計
        """
        always_set: Set[str] = set(always_delete_tags)
        # 両方にある場合は問答無用が優先されるため、要チェックリストから除外
        check_list: List[str] = exclude_always_delete_tags(check_before_delete_tags, always_delete_tags)

        # 1 & 2: 問答無用削除タグの自動削除（メモリ上）
        self.always_removed_count = 0
        for item in self.dataset.items:
            if not item.has_txt:
                continue
            
            new_tags = []
            for tag in item.current_tags:
                if tag in always_set:
                    self.always_removed_count += 1
                    if tag not in item.removed_always_tags:
                        item.removed_always_tags.append(tag)
                    if tag not in item.deleted_tags:
                        item.deleted_tags.append(tag)
                else:
                    new_tags.append(tag)
            item.current_tags = new_tags

        # 3 & 4: 削除前要チェックタグの検出と集計
        self.update_summaries(check_list)

    def strip_weighted_tags(self, protected_tags: Iterable[str] = ()) -> int:
        """Normalize weighted prompt syntax in every loaded caption in memory.

        protected_tags（重み除去の誤削除から除外するタグ）は変えない。正規化して比べる。
        """
        protected = {normalize_tag(tag) for tag in protected_tags}
        modified_count = 0
        for item in self.dataset.items:
            if not item.has_txt:
                continue
            normalized_tags = [tag if normalize_tag(tag) in protected else strip_tag_weight(tag)
                               for tag in item.current_tags]
            if normalized_tags != item.current_tags:
                item.current_tags = normalized_tags
                modified_count += 1
        return modified_count

    def update_summaries(self, check_before_delete_tags: List[str]) -> None:
        """現在の各画像のタグ状態から要チェックタグの集計を更新"""
        self.tag_summaries.clear()
        # 全画像を 1 回だけ見る（要チェックタグごとに全画像を見ると、1 万枚 × 76 個で約 0.5 秒かかり、
        # Undo・Redo のたびに走っていた。v0.15 段階 6）。結果（要チェックタグの順、画像の順）は同じ
        summaries = {tag: CheckTagSummary(tag) for tag in check_before_delete_tags}
        wanted = summaries.keys()
        for item in self.dataset.items:
            if item.has_txt:
                for tag in wanted & item.current_tags:    # 表記が完全に同じタグだけ（今までと同じ）
                    summaries[tag].matching_items.append(item)
        for tag, summary in summaries.items():
            if summary.total_count > 0:
                self.tag_summaries[tag] = summary

    def get_summaries(self) -> List[CheckTagSummary]:
        return list(self.tag_summaries.values())

    def apply_action_to_tag(self, tag: str, action: str) -> List[Dict[str, Any]]:
        """
        タグに対するアクションを実行（メモリ上のtagsに反映）し、履歴用のレコード一覧を返す。
        action: 'delete_all', 'delete_checked', 'keep'
        """
        if tag not in self.tag_summaries:
            return []

        summary = self.tag_summaries[tag]
        summary.action = action
        history_records = []

        for item in summary.matching_items:
            should_remove = False
            if action == "delete_all":
                should_remove = True
            elif action == "delete_checked" and item.is_checked:
                should_remove = True

            if should_remove and tag in item.current_tags:
                before_caption = item.current_caption
                item.current_tags = remove_exact_tag(item.current_tags, tag)
                if tag not in item.deleted_tags:
                    item.deleted_tags.append(tag)

                history_records.append({
                    "filename": item.filename,
                    "deleted_tag": tag,
                    "before_caption": before_caption,
                    "after_caption": item.current_caption,
                    "is_checked": item.is_checked
                })

        return history_records

    def deduplicate_dataset_tags(self) -> int:
        """データセット内の全画像の重複タグを整理し、整理したタグ数を返す"""
        dedup_count = 0
        for item in self.dataset.items:
            if not item.has_txt:
                continue
            original_len = len(item.current_tags)
            item.current_tags = deduplicate_tags(item.current_tags)
            dedup_count += (original_len - len(item.current_tags))
        return dedup_count

    def add_tags_to_items(self, tags_text: str, target_items: List[ImageItem]) -> int:
        """
        指定された画像アイテム群に新しいタグ（カンマ区切り可）を追加する。
        既に付いているタグ（正規化して同じもの。例: Smile と smile）と、入力内の重複は追加しない。
        変更のあった画像数を返す。
        """
        return len(add_tags(target_items, parse_tags(tags_text), match=MATCH_NORMALIZED))
