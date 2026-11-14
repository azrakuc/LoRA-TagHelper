import logging
import json
import os
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Any, Optional
from core.i18n import tr

logger = logging.getLogger(__name__)

DEFAULT_HISTORY_FILE = Path(__file__).resolve().parent.parent / "history.json"


def _backup_corrupt_file(path: Path) -> Optional[Path]:
    """壊れた履歴ファイルを `<name>.<timestamp>.bak` へ退避して返す。

    退避先が既にあればタイムスタンプを 1 マイクロ秒ずつ進め、既存の
    バックアップを上書きしない。退避に失敗した場合は None を返す。
    """
    timestamp = datetime.now()
    for _ in range(10_000):
        candidate = path.with_name(
            f"{path.name}.{timestamp.strftime('%Y%m%d-%H%M%S-%f')}.bak"
        )
        if candidate.exists():
            timestamp += timedelta(microseconds=1)
            continue
        try:
            shutil.move(str(path), str(candidate))
            return candidate
        except OSError as e:
            logger.warning("壊れた履歴ファイルの退避に失敗しました: %s", e)
            return None
    logger.warning("壊れた履歴ファイルの退避先を確保できませんでした: %s", path)
    return None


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
        self.projects: Dict[str, Dict[str, str]] = {}
        self.load()

    def load(self) -> None:
        if self.history_file.exists():
            try:
                with open(self.history_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        self.records = [HistoryRecord.from_dict(item) for item in data]
                        self.projects = {}
                    elif isinstance(data, dict):
                        raw_records = data.get("records", [])
                        self.records = [
                            HistoryRecord.from_dict(item)
                            for item in raw_records
                            if isinstance(item, dict)
                        ]
                        raw_projects = data.get("projects", [])
                        self.projects = {
                            str(Path(project["path"]).resolve()): project
                            for project in raw_projects
                            if isinstance(project, dict) and project.get("path")
                        }
                    else:
                        raise ValueError(tr("履歴JSONの形式が不正です"))
            except Exception as e:
                backup_path = _backup_corrupt_file(self.history_file)
                if backup_path is not None:
                    logger.warning(
                        "履歴読み込みエラー: %s。壊れた履歴を %s に退避しました。",
                        e, backup_path,
                    )
                else:
                    logger.warning("履歴読み込みエラー: %s", e)
                self.records = []
                self.projects = {}
        else:
            self.records = []
            self.projects = {}

    def save(self) -> None:
        try:
            self.history_file.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.history_file.with_name(
                f".{self.history_file.name}.{uuid.uuid4().hex[:8]}.tmp"
            )
            try:
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(
                        {
                            "version": 2,
                            "projects": list(self.projects.values()),
                            "records": [record.to_dict() for record in self.records],
                        },
                        f,
                        ensure_ascii=False,
                        indent=2,
                    )
                os.replace(tmp_path, self.history_file)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
        except Exception as e:
            logger.error("履歴保存エラー: %s", e)

    def _ensure_project_registered(self, folder_path: str) -> bool:
        normalized_path = str(Path(folder_path).resolve())
        if normalized_path in self.projects:
            self.projects[normalized_path]["last_opened_at"] = datetime.now().isoformat(timespec="seconds")
            return True
        now = datetime.now().isoformat(timespec="seconds")
        self.projects[normalized_path] = {
            "path": normalized_path,
            "registered_at": now,
            "last_opened_at": now,
        }
        return True

    def register_project(self, folder_path: str) -> None:
        if folder_path:
            self._ensure_project_registered(folder_path)
            self.save()

    def add_records(self, folder_path: str, records_data: List[Dict[str, Any]]) -> None:
        """複数の削除レコードを一括追加して保存"""
        self._ensure_project_registered(folder_path)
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

    def get_project_folders(self) -> List[str]:
        """Return unique normalized project folders represented by history records."""
        folders = set(self.projects)
        folders.update({
            str(Path(record.folder_path).resolve())
            for record in self.records
            if record.folder_path
        })
        return sorted(folders, key=str.casefold)

    def get_project_records(self, folder_path: str) -> List[HistoryRecord]:
        return self.filter_records(folder_path=folder_path)

    def get_deleted_tags_summary(self, folder_path: Optional[str] = None) -> Dict[str, List[HistoryRecord]]:
        """削除されたタグごとにグループ化した要約を返す（要件13: 削除後の確認）"""
        target_records = self.filter_records(folder_path=folder_path)
        summary: Dict[str, List[HistoryRecord]] = {}
        for r in target_records:
            if r.deleted_tag not in summary:
                summary[r.deleted_tag] = []
            summary[r.deleted_tag].append(r)
        return summary
