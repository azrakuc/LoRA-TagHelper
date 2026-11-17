"""アプリのバージョン。Git のタグ ``v<バージョン>``（例: v0.12）と同じ番号にする。

バージョンの決め方と上げる手順は ``docs/DEVELOPMENT_STATUS.md`` の「バージョンの決まり」を参照。
ここを変えたら、README.md と ``docs/DEVELOPMENT_STATUS.md`` の「現在のバージョン」も合わせる
（``tests/test_version.py`` が確かめる）。
"""

__version__ = "0.12.1"

__all__ = ["__version__"]
