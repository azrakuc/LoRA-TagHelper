import json
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional

DEFAULT_HISTORY_FILE = Path(__file__).resolve().parent.parent / "history.json"


class HistoryRecord:
    def __init__(
        self,
        folder_path: str,
        filename: str,
        deleted_tag: str,
        before_caption: str,
        after_caption: str,
        is_checked: bool,
        timestamp: Optional[str] = None
    ):
        self.folder_path: str = folder_path
        self.filename: str = filename
        self.deleted_tag: str = deleted_tag
        self.before_caption: str = before_caption
        self.after_caption: str = after_caption
        self.is_checked: bool = is_checked
        self.timestamp: str = timestamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "folder_path": self.folder_path,
            "filename": self.filename,
            "deleted_tag": self.deleted_tag,
            "before_caption": self.before_caption,
            "after_caption": self.after_caption,
            "is_checked": self.is_checked,
            "timestamp": self.timestamp
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "HistoryRecord":
        return cls(
            folder_path=data.get("folder_path", ""),
            filename=data.get("filename", ""),
            deleted_tag=data.get("deleted_tag", ""),
            before_caption=data.get("before_caption", ""),
            after_caption=data.get("after_caption", ""),
            is_checked=data.get("is_checked", False),
            timestamp=data.get("timestamp", "")
        )


class HistoryManager:
    def __init__(self, history_file: Optional[Path] = None):
        self.history_file: Path = history_file or DEFAULT_HISTORY_FILE
        self.records: List[HistoryRecord] = []
        self.load()

    def load(self) -> None:
        if self.history_file.exists():
            try:
                with open(self.history_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.records = [HistoryRecord.from_dict(item) for item in data]
            except Exception as e:
                print(f"履歴読み込みエラー: {e}")
                self.records = []
        else:
            self.records = []

    def save(self) -> None:
        try:
            self.history_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.history_file, "w", encoding="utf-8") as f:
                json.dump([r.to_dict() for r in self.records], f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"履歴保存エラー: {e}")

    def add_records(self, folder_path: str, records_data: List[Dict[str, Any]]) -> None:
        """複数の削除レコードを一括追加して保存"""
        for data in records_data:
            record = HistoryRecord(
                folder_path=folder_path,
                filename=data["filename"],
                deleted_tag=data["deleted_tag"],
                before_caption=data["before_caption"],
                after_caption=data.get("after_caption", ""),
                is_checked=data["is_checked"]
            )
            self.records.append(record)
        self.save()

    def filter_records(
        self,
        folder_path: Optional[str] = None,
        tag_query: Optional[str] = None,
        file_query: Optional[str] = None
    ) -> List[HistoryRecord]:
        """条件に応じた履歴レコードの絞り込み検索"""
        results = self.records
        if folder_path:
            norm_target = str(Path(folder_path).resolve())
            results = [r for r in results if str(Path(r.folder_path).resolve()) == norm_target]
        if tag_query:
            tag_q = tag_query.lower().strip()
            results = [r for r in results if tag_q in r.deleted_tag.lower()]
        if file_query:
            file_q = file_query.lower().strip()
            results = [r for r in results if file_q in r.filename.lower()]
        return results

    def get_deleted_tags_summary(self, folder_path: Optional[str] = None) -> Dict[str, List[HistoryRecord]]:
        """削除されたタグごとにグループ化した要約を返す（要件13: 削除後の確認）"""
        target_records = self.filter_records(folder_path=folder_path)
        summary: Dict[str, List[HistoryRecord]] = {}
        for r in target_records:
            if r.deleted_tag not in summary:
                summary[r.deleted_tag] = []
            summary[r.deleted_tag].append(r)
        return summary
