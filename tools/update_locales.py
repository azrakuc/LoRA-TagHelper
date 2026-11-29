#!/usr/bin/env python3
"""翻訳ファイル（locales/*.json）を、コード中の tr("...") に合わせて更新する（Issue #15）。

使い方（リポジトリの直下で）:
    python tools/update_locales.py          # ja.json を作り直し、ほかの言語に足りない文を空欄で追加
    python tools/update_locales.py --check  # 更新が必要か、訳が足りなければ終了コード 1（変更はしない）
    python tools/update_locales.py --prune  # コードで使わなくなった文も、ほかの言語から削除する

- ja.json は「元の文の一覧」で、値は元の文と同じ。新しい言語のひな形として写して使う。
- ほかの言語で値が空欄の文は、まだ訳していない文（画面には日本語で出る）。
- tr() / N_() の最初の引数は文字列リテラルにすること。f 文字列や連結は集められないので、エラーとして報告する。
  （N_() で印を付けた定数を tr(変数) で訳すのは正しい使い方）
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from core.i18n import LOCALES_DIR, SOURCE_LANGUAGE  # noqa: E402

SCAN_TARGETS = ["core", "ui", "lora-taghelper.py", "tools/apply_update.py"]
LANGUAGE_NAMES = {"ja": "日本語", "en": "English"}


def source_files(root: Path = _ROOT_DIR) -> List[Path]:
    files: List[Path] = []
    for target in SCAN_TARGETS:
        path = root / target
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(sorted(p for p in path.rglob("*.py") if "__pycache__" not in p.parts))
    return files


def collect_messages(root: Path = _ROOT_DIR) -> Tuple[List[str], List[str]]:
    """コード中の tr("...") の文を、最初に出てきた順に返す。2つ目は、集められない呼び出しの場所。"""
    found: List[Tuple[int, int, int, str]] = []
    problems: List[str] = []
    for file_index, path in enumerate(source_files(root)):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("tr", "N_")):
                continue
            where = f"{path.relative_to(root).as_posix()}:{node.lineno}"
            first = node.args[0] if node.args else None
            if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
                # tr(変数) は N_() で印を付けた文を訳す正しい使い方。f 文字列や連結は集められないので誤り
                if node.func.id == "N_" or first is None or isinstance(first, (ast.JoinedStr, ast.BinOp, ast.Constant)):
                    problems.append(f"{where}: {node.func.id}() の最初の引数は文字列リテラルにしてください"
                                    "（変数は tr(\"...{name}\", name=値) で渡す）")
                continue
            found.append((file_index, node.lineno, node.col_offset, node.args[0].value))
    # ファイル順・行順に並べ、重複は最初の1つだけ残す
    messages = dict.fromkeys(text for *_position, text in sorted(found))
    return list(messages), problems


def load(language: str) -> Dict:
    path = LOCALES_DIR / f"{language}.json"
    if not path.exists():
        return {"language": language, "name": LANGUAGE_NAMES.get(language, language), "messages": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def dump(data: Dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def build(messages: List[str], prune: bool = False) -> Dict[str, str]:
    """言語 → 新しいファイルの中身。"""
    result = {}
    source = load(SOURCE_LANGUAGE)
    source["messages"] = {m: m for m in messages}
    result[SOURCE_LANGUAGE] = dump(source)
    for path in sorted(LOCALES_DIR.glob("*.json")):
        language = path.stem
        if language == SOURCE_LANGUAGE:
            continue
        data = load(language)
        old = data.get("messages", {})
        updated = {m: old.get(m, "") for m in messages}
        if not prune:
            updated.update({m: v for m, v in old.items() if m not in updated})
        data["messages"] = updated
        result[language] = dump(data)
    return result


def report(messages: List[str]) -> List[str]:
    """訳が足りない言語ごとの件数など、問題の一覧。"""
    lines = []
    for path in sorted(LOCALES_DIR.glob("*.json")):
        if path.stem == SOURCE_LANGUAGE:
            continue
        translated = load(path.stem).get("messages", {})
        missing = [m for m in messages if not translated.get(m)]
        unused = [m for m in translated if m not in set(messages)]
        if missing:
            lines.append(f"{path.stem}: 未翻訳 {len(missing)} 件（例: {missing[0]!r}）")
        if unused:
            lines.append(f"{path.stem}: コードで使われていない文 {len(unused)} 件（--prune で削除）")
    return lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="変更せずに確認だけする")
    parser.add_argument("--prune", action="store_true", help="使われていない文を削除する")
    args = parser.parse_args(argv)

    messages, problems = collect_messages()
    for problem in problems:
        print(problem)
    contents = build(messages, prune=args.prune)
    stale = [lang for lang, text in contents.items()
             if not (LOCALES_DIR / f"{lang}.json").exists()
             or (LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8") != text]
    issues = report(messages)

    if args.check:
        for lang in stale:
            print(f"{lang}.json の更新が必要です（python tools/update_locales.py）")
        for line in issues:
            print(line)
        return 1 if problems or stale or issues else 0

    LOCALES_DIR.mkdir(exist_ok=True)
    for lang in stale:
        (LOCALES_DIR / f"{lang}.json").write_text(contents[lang], encoding="utf-8", newline="\n")  # Windows でも改行は LF
        print(f"{lang}.json を更新しました")
    print(f"元の文: {len(messages)} 件")
    for line in issues:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
