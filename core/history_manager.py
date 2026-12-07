import logging
import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional
from core.app_paths import data_dir
from core.file_safety import backup_corrupt_file
from core.i18n import tr

logger = logging.getLogger(__name__)

DEFAULT_HISTORY_FILE = data_dir() / "history.json"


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
        # フォルダの表記 → 正規化したパス。Path.resolve() は OS への問い合わせで遅く（Windows で 1 回 0.1 ms 以上）、
        # 履歴の 1 件ごとに呼ぶと、削除履歴の画面を開くのに数秒かかるため、表記ごとに 1 回だけ求める
        self._normalized_folders: Dict[str, str] = {}
        self.load()

    def normalize_folder(self, folder_path: str) -> str:
        """フォルダのパスを、比べるための形（``str(Path(folder_path).resolve())``）にする。結果は覚えておく。

        覚えた結果は ``load()`` で捨てる（アプリの起動中にフォルダのリンク先が変わった場合も、読み直せば正しくなる）。
        """
        normalized = self._normalized_folders.get(folder_path)
        if normalized is None:
            normalized = str(Path(folder_path).resolve())
            self._normalized_folders[folder_path] = normalized
        return normalized

    def load(self) -> None:
        self._normalized_folders = {}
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
                backup_path = backup_corrupt_file(self.history_file, "履歴ファイル")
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
            norm_target = self.normalize_folder(folder_path)
            results = [r for r in results if self.normalize_folder(r.folder_path) == norm_target]
        if tag_query:
            tag_q = tag_query.lower().strip()
            results = [r for r in results if tag_q in r.deleted_tag.lower()]
        if file_query:
            file_q = file_query.lower().strip()
            results = [r for r in results if file_q in r.filename.lower()]
        return results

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
