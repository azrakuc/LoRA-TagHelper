# LoRA-TagHelper

**English** | [日本語](#日本語)

A desktop tool for organizing and cleaning up the tags in the captions (`.txt`) of LoRA training images.

Current version: **v0.15**. All versions are listed under [Tags](https://github.com/azrakuc/LoRA-TagHelper/tags).

## Features

- **Automatic removal of unwanted tags:** Registered tags, such as quality tags, are removed automatically when a folder is loaded (exact matches only). Tags that look like weight syntax and must not be changed by mistake (such as `:3`) can be listed under "Excluded from weight-removal errors".
- **Review before removing:** Decide whether to keep or remove tags such as composition and pose while viewing the matching images.
- **Tag translations:** Tab 2 and the dictionary editor show a Japanese translation next to each tag (from the JSON dictionary, the Danbooru tag CSV, or optional automatic translation with the AI tag completion settings or Google Translate). You can edit translations and keep them in the JSON dictionary.
- **Tag sorting:** Sorts tags in the order subject → appearance → outfit → expression → action → background. The order can be adjusted in a JSON dictionary.
- **Tag copy:** Pick tags such as outfit tags from one image and add them to other images at once.
- **Tag editor:** Select several images and add, remove, rename or sort their tags together. Filter images by tags (AND / OR / XOR / NOT), check them large in a separate preview window, and mark the ones you have finished.
- **Tag set builder:** Build named sets of tags (trigger, outfits, expressions) while viewing the captions, name and sort expressions by emotion, and copy a list to publish with your LoRA.
- **Dataset-wide review:** Compare tags between images and find spelling variants, contradictions and tags that are not in the dictionary.
- **🤖 AI tag completion:** From a sentence such as "studying in a classroom", AI suggests missing Danbooru tags. Supports Gemini and OpenAI-compatible APIs (including local LLMs).
- **Japanese or English UI:** Choose the display language on the settings tab (it follows the OS language by default).
- **Safe saving:** Files do not change until you press Save. A backup is made automatically before saving, so you can always restore the originals. `Ctrl+Z` undoes changes and `Ctrl+Y` redoes them.

Information is sent outside your computer only when you use AI tag completion, or automatic tag translation if you set it up. AI tag completion can send a shrunken copy of an image (only when you attach one). Make sure you have the rights to the images and follow the terms of the service you use. To check for a new version, the app sends only its name and version to GitHub (at startup; you can turn this off).

## Getting started (Windows)

There are two ways to get it.

**Exe version (no Python needed)**

1. From [Releases](https://github.com/azrakuc/LoRA-TagHelper/releases), download `LoRA-TagHelper-v<version>-windows-x64.zip` of the latest version and extract it to a folder you can write to (not under `Program Files`).
2. Start `LoRA-TagHelper.exe` in the `LoRA-TagHelper` folder.

The exe is not code-signed, so Windows may show "Windows protected your PC" on the first start. If you downloaded it from this repository, choose "More info" and then "Run anyway".

**Source version (Python 3.10 or later)**

1. Download "Source code (zip)" of the latest version from [Releases](https://github.com/azrakuc/LoRA-TagHelper/releases) and extract it.
2. Run `setup.bat` (the first time only).
3. Start the tool with `start.bat`.

New versions can be installed from inside the app (Help → Check for updates...). Your settings, dictionaries and history are kept.

For other operating systems and the dictionary files to prepare first, see the user manual.

## Documentation

| Document | Contents |
|---|---|
| [User manual](docs/manual/USER_MANUAL.en.md) | From installation to using each screen, settings and troubleshooting |
| [Specification](docs/manual/SPECIFICATION.en.md) | Behavior rules, file formats, settings, structure and tests |

## License

[MIT License](LICENSE). Copyright (c) 2026 azrakuc.

The libraries this tool uses keep their own licenses (PySide6 is LGPL-3.0; the others are MIT or Apache-2.0). They are not bundled with this repository; `setup.bat` installs them with pip, and pip also installs the libraries they depend on, each under its own license. In the app, see Help → About LoRA-TagHelper.

The exe version bundles these libraries and Python. Their license texts are in the `licenses` folder next to the exe, with a list in `licenses/THIRD_PARTY_NOTICES.txt`.

The Danbooru tag CSV is third-party data and is not included. Follow the terms of where you get it.

---

## 日本語

LoRA 学習用画像のキャプション（`.txt`）に書かれたタグを、整理・クレンジングするためのデスクトップツールです。

現在のバージョンは **v0.15** です。これまでのバージョンは [Tags](https://github.com/azrakuc/LoRA-TagHelper/tags) で見られます。

### 主な機能

- **不要なタグの自動削除:** 画質タグなど、登録したタグをフォルダの読み込み時に自動で消します（完全一致のみ）。重み記号の除去で誤って消されるタグ（`:3` など）は「重み除去の誤削除から除外」に登録できます。
- **確認してから削除:** 構図やポーズなどのタグを、該当する画像を見ながら残すか消すか決められます。
- **タグの訳:** タブ2と辞書編集で、タグの横に日本語訳を表示します（JSON 辞書 → Danbooru タグ CSV → 設定した人だけ自動翻訳。AIタグ補完の設定か Google翻訳を使います）。訳は直して JSON 辞書に保存できます。
- **タグの並べ替え:** 被写体 → 外見 → 衣装 → 表情 → 動作 → 背景の順に整列します。並び順は JSON 辞書で調整できます。
- **タグのコピー:** 1枚の画像から衣装などのタグを選び、ほかの画像へまとめて追加します。
- **タグ編集:** 複数の画像を選んで、タグの追加・削除・書き換え・並べ替えをまとめて行います。タグで画像を絞り込み（AND・OR・XOR・NOT）、別ウィンドウのプレビューで大きく確認し、作業を終えた画像に印を付けられます。
- **タグセット作成:** キャプションを見ながら、名前を付けたタグの組（トリガー・衣装・表情など）を作り、表情は名前付けと喜怒哀楽の並べ替えをして、LoRA と一緒に公開する一覧をコピーできます。
- **全体の見直し:** 画像同士のタグを比べたり、表記ゆれ・矛盾・辞書にないタグを洗い出したりできます。
- **🤖 AIタグ補完:** 「教室で勉強している」のような文章から、足りない Danbooru タグを AI が提案します。Gemini と OpenAI 互換 API（ローカル LLM を含む）に対応しています。
- **日本語・英語の表示:** 設定画面で表示言語を選べます（初期設定は OS の言語に合わせます）。
- **安全な保存:** 保存ボタンを押すまでファイルは変わりません。保存の前に自動でバックアップを作り、いつでも元に戻せます。`Ctrl+Z` で取り消し、`Ctrl+Y` でやり直しもできます。

外部に情報を送るのは、AIタグ補完と、設定した場合のタグの自動翻訳を使ったときだけです。新しい版の確認では、アプリの名前と版だけを GitHub に送ります（起動時。設定でオフにできます）。AIタグ補完では、画像を添付したときだけ、小さくした画像も送られます。画像の権利と、送信先のサービスの規約は、利用者が確認してください。

### はじめ方（Windows）

入れ方は 2 つあります。

**exe 版（Python は不要）**

1. [Releases](https://github.com/azrakuc/LoRA-TagHelper/releases) から、最新の版の `LoRA-TagHelper-v<版>-windows-x64.zip` をダウンロードし、書き込みできる場所（`Program Files` の下は避けます）に展開します。
2. `LoRA-TagHelper` フォルダの中の `LoRA-TagHelper.exe` を起動します。

exe には電子署名がないため、最初の起動で「Windows によって PC が保護されました」と出ることがあります。このリポジトリから入手したものなら、「詳細情報」→「実行」で起動できます。

**ソース版（Python 3.10 以降）**

1. [Releases](https://github.com/azrakuc/LoRA-TagHelper/releases) から、最新の版の「Source code (zip)」をダウンロードして展開します。
2. `setup.bat` を実行します（最初の1回だけ）。
3. `start.bat` で起動します。

新しい版は、アプリの中から入れられます（［ヘルプ］→［更新を確認...］）。設定・辞書・履歴は残ります。

ほかの OS での起動方法や、最初に用意しておく辞書ファイルについては、利用マニュアルを参照してください。

### ドキュメント

| 文書 | 内容 |
|---|---|
| [利用マニュアル](docs/manual/USER_MANUAL.ja.md) | インストールから各画面の使い方、設定、困ったときの対処まで |
| [仕様書](docs/manual/SPECIFICATION.ja.md) | 動作の規則、ファイル形式、設定項目、構成、テスト |

### ライセンス

[MIT License](LICENSE) です。Copyright (c) 2026 azrakuc

このツールが使っているライブラリには、それぞれのライセンスが適用されます（PySide6 は LGPL-3.0、ほかは MIT または Apache-2.0）。これらはリポジトリに含まれません。`setup.bat` が pip で入れ、ライブラリが使うライブラリも pip が入れます（それぞれのライセンスに従います）。アプリでは「ヘルプ」→「LoRA-TagHelper について」で確認できます。

exe 版は、これらのライブラリと Python を同梱します。ライセンス文書は exe と同じフォルダの `licenses` にあり、一覧は `licenses/THIRD_PARTY_NOTICES.txt` です。

Danbooru タグ CSV は第三者のデータで、同梱していません。入手元の条件に従ってください。
