"""アプリのバージョン。Git のタグ ``v<バージョン>``（例: v0.12）と同じ番号にする。
開発中は ``0.15.dev0`` のように末尾に ``.devN`` を付ける（タグは作らない）。

ここを変えたら、README.md の「現在のバージョン」も合わせる（``tests/test_version.py`` が確かめる）。
開発者のメモ ``docs/DEVELOPMENT_STATUS.md`` はローカルだけで管理し、GitHub には上げない。
"""

__version__ = "0.15.dev0"

# 開発版（番号の末尾が .devN）。ウィンドウのタイトルに「開発版」と出し、安定版との取り違えを防ぐ
IS_DEV_BUILD = ".dev" in __version__

__all__ = ["IS_DEV_BUILD", "__version__"]
