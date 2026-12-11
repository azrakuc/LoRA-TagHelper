# LoRA-TagHelper User Manual

English | [日本語](USER_MANUAL.ja.md)

This manual explains how to use LoRA-TagHelper, starting from installation.

- For file formats and internal rules, see the [specification](SPECIFICATION.en.md).
- The app's UI is in Japanese. Screen and button names are given here as English translations, with the Japanese label in parentheses the first time they appear, so you can find them on screen.

---

## Contents

1. [Introduction](#1-introduction)
2. [Installation and launch](#2-installation-and-launch)
3. [Screen layout and workflow](#3-screen-layout-and-workflow)
4. [Tab 1: Dataset](#4-tab-1-dataset)
5. [Tab 2: Tag review](#5-tab-2-tag-review)
6. [Tab 3: Sort & save](#6-tab-3-sort--save)
7. [Tab 4: Tag manager](#7-tab-4-tag-manager)
8. [Tab 5: Deletion history](#8-tab-5-deletion-history)
9. [Tab 6: Tag cleansing](#9-tab-6-tag-cleansing)
10. [Tag input assistance (autocomplete)](#10-tag-input-assistance-autocomplete)
11. [Tab 7: Settings](#11-tab-7-settings)
12. [How the dictionary works (advanced)](#12-how-the-dictionary-works-advanced)
13. [Troubleshooting](#13-troubleshooting)

---

## 1. Introduction

LoRA-TagHelper is a tool for cleaning up the tags in a LoRA training dataset. A dataset is a folder of images, each with a caption `.txt` of the same name.

### What you can do

- Remove unwanted tags, such as quality tags, automatically on load (**always-delete tags**)
- Decide whether to keep or remove tags such as composition and pose while looking at the images (**check-before-delete tags**)
- Sort tags by category: subject → appearance → attire → expression → action → scene
- Copy a set of tags, such as an outfit, from one image to many others
- Select several images and add, remove or rename their tags at once (**tag editor**)
- Compare and audit tags across the whole dataset to find notation variants and contradictions
- Build sets of tags for triggers, outfits and expressions and turn them into a list for publishing (**tag set builder**)
- Have an AI suggest missing tags from a short description such as "studying in a classroom" (**AI tag completion**)

### Built-in safety

- **Files do not change until you save.** All edits happen inside the app. A `.txt` is rewritten only when you press a save button.
- **A backup is always made before saving.** Even after saving, you can go back from "📜 5. Deletion history".
- **`Ctrl+Z` undoes changes.** You can go back up to 30 steps, and `Ctrl+Y` redoes what you undid. Actions that changed nothing are not counted.
- **Normal features run entirely on your computer.** Data is sent outside only when you use AI tag completion, or automatic tag translation if you set it up.

---

## 2. Installation and launch

### Requirements

- Windows (other operating systems can run the app through Python)
- Exe version: nothing else is needed.
- Source version: Python 3.10 or later, and an internet connection (for the first setup only)

### Exe version (no Python needed)

1. From the [GitHub releases](https://github.com/azrakuc/LoRA-TagHelper/releases), download `LoRA-TagHelper-v<version>-windows-x64.zip` of the latest version and extract it to a folder you can write to (not under `Program Files`; settings and dictionaries are saved in the app folder).
2. Start `LoRA-TagHelper.exe` in the `LoRA-TagHelper` folder.
   - The exe is not code-signed, so Windows may show "Windows protected your PC" on the first start. If you got it from the releases of this repository, choose "More info" and then "Run anyway".

To carry over the settings and dictionaries of the source version, copy `config.json`, `history.json` and `output/` from its folder into the exe version's folder.

### Source version (Windows)

1. From the [GitHub releases](https://github.com/azrakuc/LoRA-TagHelper/releases), download "Source code (zip)" of the latest version and extract it anywhere you like.
2. Double-click `setup.bat` in the folder (first time only).
   - It creates a Python environment for the app (`.venv`) and installs the required libraries.
   - Setup is done when "Setup completed." appears.
3. Double-click `start.bat` to launch the app.

**Disk space**
- If your `.venv` was made by an earlier version, `setup.bat` creates it again, and it becomes smaller (the Qt parts the app does not use are no longer installed). Your settings and dictionaries are kept.
- After installing the libraries, `setup.bat` removes the Qt files this app does not use (Qt Quick/QML, Designer, developer tools and so on; about 100 MB) (from v0.14.6). From the second run on, it only checks and finishes at once. If something goes wrong, see Q9 in [Troubleshooting](#13-troubleshooting).
- `setup.bat` does not keep the downloaded libraries in the pip cache. To delete a cache left by earlier installs, run `py -m pip cache purge` in the Command Prompt. It also clears the cache of other Python tools, so run it only when you need to.

### Updating to a new version

You can update to a new version from inside the app (from v0.14.5).

1. When a new version is available, the app tells you at startup. You can also check with Help → Check for updates....
2. Press "Update" to download the new version. If you have unsaved changes, the app asks first.
3. The app closes, and a separate window replaces the files and installs the required libraries. When it is done, the app starts again.

- Your settings, dictionaries, deletion history and the files in `output/` are kept.
- The files from before the update are kept in `update_backups/` in the app folder (the last 3 updates). The progress is written to `update.log`.
- To stop the check at startup, turn off "Check for a new version at startup" under "App updates" in "🛠️ General" of the settings. The check sends only the app name and version to GitHub.
- "Skip this version" stops the startup notice for that version (Check for updates... still shows it).
- To update by hand, extract the new ZIP over your current folder, then run `setup.bat` again. New features may need new libraries.

#### Updating the exe version (no Python needed)

The exe version (started with `LoRA-TagHelper.exe` in its folder) is updated the same way, with these differences:

- It downloads `LoRA-TagHelper-v<version>-windows-x64.zip` attached to the release. For a release without it, the app tells you that it cannot update.
- After the app closes, a small "App updates" window replaces the files, and the app starts again. No libraries are installed.
- If replacing fails part way, the previous version is restored and the reason is shown. It fails while another copy of the app is open, so close them all first.
- `update_backups/` keeps the whole set of files from before the last update only (about 170 MB; older ones are removed when an update succeeds). You may delete it if you do not need it.
- To update by hand, extract the new ZIP and copy the contents of its `LoRA-TagHelper` folder over your current folder.
- The license texts of the bundled libraries and of Python are in `licenses/` in the app folder (the list is `THIRD_PARTY_NOTICES.txt`).

### Manual launch

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe lora-taghelper.py
```

On other operating systems, activate the virtual environment and run `python lora-taghelper.py [folder]`. If you give a folder, it is loaded at startup.

### Files worth preparing first

| File | Used by | Where to set it |
|---|---|---|
| A Danbooru tag CSV (for example `danbooru-machine-jp.csv`) | Tag input assistance, statistics & checks, AI tag completion | Tab 7, "📚 Dictionaries" (辞書設定) |
| A JSON dictionary (recommended: `output/tag_dictionary_refined.json`) | Tag sorting (categories) | Tab 7, "📚 Dictionaries" (辞書設定) |

You can get a CSV from sources such as [booru-japanese-tag](https://github.com/boorutan/booru-japanese-tag). The app does not include one. A CSV is third-party data, so follow the terms of where you get it.

---

## 3. Screen layout and workflow

The seven tabs along the top are meant to be worked through from left to right.

```text
[📂 1. Dataset] → [🏷️ 2. Tag review] → [📋 3. Sort & save] → [🔁 4. Tag manager]
→ [📜 5. Deletion history] → [🧹 6. Tag cleansing] → [⚙️ 7. Settings]
```

Japanese tab names: データセット選択 / タグ整理・削除前確認 / タグソート・保存 / タグマネージャー / 削除履歴 / タグクレンジング / 設定.

### Basic workflow

1. In **tab 1**, load a folder. Unwanted tags are removed automatically and you move to tab 2.
2. In **tab 2**, decide for each check-before-delete tag whether to remove it, while looking at the images.
3. In **tab 3**, sort the tags, review the changes and press "💾 Confirm and save".

As needed, copy or edit tags in tab 4, or review the whole dataset in tab 6.

### Menus

| Menu | Item | Shortcut |
|---|---|---|
| File (ファイル) | 📂 Open folder... | `Ctrl+O` |
| File | 💾 Sort & save... (goes to tab 3) | `Ctrl+S` |
| File | Exit (終了) | — |
| Edit (編集) | ↩️ Undo the last change | `Ctrl+Z` |
| Edit | ↪️ Redo the undone change | `Ctrl+Y` / `Ctrl+Shift+Z` |
| Edit | 🔄 Deduplicate tags in all images | — |
| Tools (ツール) | ⏪ Restore from a backup... | — |
| Help (ヘルプ) | About LoRA-TagHelper... (version, copyright, license, libraries used) | — |
| Help | Check for updates... (update when a new version is available) | — |
| Help | About Qt... | — |

The status bar at the bottom shows the number of images, how many have a `.txt`, the number of unsaved changes, and whether undo and redo are available.

---

## 4. Tab 1: Dataset

### Loading a folder

Choose the folder that holds your images and `.txt` files in any of these ways.

- Press "📂 Select folder..." (フォルダを選択...)
- Drag and drop the folder onto the window
- Pick it from "Recent folders" (最近開いたフォルダ). "Clear history" (履歴を消去) empties that list

The app reads `.png` `.jpg` `.jpeg` `.webp` `.bmp` `.gif` images.

**Loading subfolders too:** use "Folder depth" (読み込む階層) to choose how many levels of subfolders to read (0–5).

- 0: only the selected folder itself (default)
- 1: the folder and the subfolders directly inside it
- 2–5: one more level of subfolders each

Hidden folders (names starting with `.`, or with the hidden attribute) and folder links (symbolic links, junctions) are never read. If a folder you do not want to load, such as a backup, sits inside the dataset, use a smaller depth or make it a hidden folder.

- Images in subfolders are shown with their position from the selected folder, such as `sub/001.png`.
- If you change the depth while a folder is open, the app asks whether to reload it.
- The chosen depth is kept for the next start.

### What happens automatically on load

1. **Weight removal:** training weight syntax such as `(tag:1.2)` or `((tag))` is turned back into plain tags.
   - It is on by default. You can turn it off with "Weight removal" in "Tag sorting & auto-delete" ([11.2](#112-️-tag-sorting--auto-delete-タグ自動整列自動削除設定)). When it is off, tags with weight syntax are kept as they are.
   - Danbooru tags that look like weight syntax, such as `:3` (an emoticon), `0:00` (a time) or `(o)_(o)`, are left as they are.
   - Tags in "Excluded from weight-removal errors" ([11.2](#112-️-tag-sorting--auto-delete-タグ自動整列自動削除設定)) are not changed either.
2. **Empty `.txt` creation:** an empty `.txt` is created for each image that has none.
   - The existing `.txt` files are backed up first.
   - Existing `.txt` files are not changed.
   - You can use the empty files as targets for adding or pasting tags in tab 4.
3. **Automatic cleanup:** always-delete tags are removed, check-before-delete tags are counted, and you move to tab 2.

If automatic cleanup on load is turned off, press "🚀 Run automatic cleanup and go to review ▶" (自動整理を実行して確認画面へ進む).

### Dataset summary

Shows the selected folder, the total number of images, and how many have a `.txt` and how many do not.

---

## 5. Tab 2: Tag review

Here you clean up, while looking at the images, the elements you do not want trained and the tags you want removed from only some images. Examples are `swimsuit` when training a swimsuit, or a pose tag that only some images have.

### Layout

The sub-tabs at the top switch between "🏷️ Check tags" (要チェックタグ) and "🧽 Remove unwanted tags" (below). The "🏷️ Check tags" screen looks like this:

| Area | Contents |
|---|---|
| Left | The list of check-before-delete tags: tag name, matching images, confirmed, unconfirmed, status |
| Lower left | Action buttons for the selected tag, and "🗂 Classify Other tags" (その他のカテゴリ分け) |
| Upper right | Thumbnails of the images that have the tag |
| Middle right | The ➕ "Add tags" (追加タグ) field |
| Lower right | Caption editor for the selected image |

### Cleaning up a tag

1. Select a tag on the left, for example `bikini`. The images that have it appear on the right.
2. Check the images, and tick "Confirmed" (確認済) on each card you have reviewed. The card turns green.
   - "Mark all images with this tag as confirmed" and "Mark all images as unconfirmed" switch them in bulk.
3. Choose an action.

| Button | Behavior |
|---|---|
| "Delete from all images" (全該当画像から削除) | Removes the tag from every image that has it. If unconfirmed images remain, you are asked to confirm |
| "Delete from confirmed" (確認済画像だけ削除) | Removes the tag only from images marked "Confirmed". Unconfirmed images keep it |
| "Keep (do not delete)" (保留) | Does nothing |

- Only tags whose name matches exactly are removed. Removing `hat` leaves `red hat` in place.
- Removed tags are recorded in "📜 5. Deletion history".

### Viewing images large and editing captions

- Double-click an image, or press 🔍 on its card, to open a large view.
- Use "◀ Previous image" and "Next image ▶" to page through the images and edit each caption directly.
- Edits made in the caption editor at the lower right or in the large view can also be undone with `Ctrl+Z`. The edits to one image (in the large view, everything edited while it is open) count as one step.
- Switching "Confirmed" on a card can also be undone with `Ctrl+Z` (each switch is one step).
- "🔄 Deduplicate tags" (重複タグを整理) merges tags that appear twice.
- "Mark this image as confirmed" sets the confirmed flag.
- "Confirmed" marks are kept ([Work records](#work-records-作業記録)). Marks set earlier also count for "delete from confirmed images only"; to check everything again, remove them with "Mark all images as unconfirmed".

### Adding tags to the selected images

1. Select images by ticking "Select" (選択) on their cards. "☑ Select all" and "☐ Clear all" also work.
2. Type tags into "➕ Add tags" and press "Add to selected images" (選択した画像に追加).
   - Separate several tags with commas to add them at once.
   - Tags an image already has are not added again. Tags that differ only in case or in `_` versus spaces (for example `Smile` and `smile`, or `long_hair` and `long hair`) count as the same tag.

### Viewing and editing tag translations

The tables in "🏷️ Check tags" and "🧽 Remove unwanted tags" have a "Translation" column next to each tag. The dictionary editor (for example "🗂 Classify Other tags") has the same column. The middle table of "Edit tags" in tab 4 also shows translations (view only).

- Translations are looked up in this order:
  1. Translations registered in the **JSON dictionary** (ones you edited)
  2. The **Danbooru tag CSV** (set in tab 7, "📚 Dictionaries")
  3. **Automatic translations** (only if you set it up in tab 7; shown in **amber italics**)
- Hover over a translation to see the full text and where it came from.
- **Edit a translation:** double-click the "Translation" cell and change it. It is saved to the JSON dictionary. Editing an automatic translation makes it a confirmed translation shown in the normal color. Leave it empty to remove the dictionary entry (including the automatic one) and fall back to the CSV and so on.
  - In the dictionary editor, translations are saved together with the categories when you press "Save".
  - Without a JSON dictionary, translations cannot be saved. Create or select one in the settings.
- **Fill gaps automatically:** "🌐 Translate missing" sends only the tags without a translation to the chosen service ([11.6](#116--tag-translations)).
  - Before sending, the number of tags and the usage (requests today for the AI, characters this month for Google Translate) are shown for confirmation. If the limit would be exceeded, you are warned and "No" is the default.
  - With the AI, progress is shown while waiting for responses. "Stop" cancels.
  - After sending, an alert appears if usage is 80% (adjustable) or more of the limit.
  - If "Translate automatically" is on in the settings, the untranslated tags of the whole dataset are translated once, the first time you open this tab after loading a folder.
  - Automatic translations are saved to the JSON dictionary as soon as they arrive, so you do not need to register them by hand. The dictionary keeps them apart from the translations you edited.
  - Without a JSON dictionary they stay only in the cache (`tag_translation_cache.json`) and are copied into the dictionary once you set one.

### Removing unwanted tags at once (🧽 不要タグ削除)

Remove unwanted tags from the whole dataset at once — for example, a work-note tag such as `zxzx` that you added yourself and forgot to delete. Switch to the "🧽 Remove unwanted tags" sub-tab at the top of the screen. It lets you clear out tags the dictionary does not know ("Other") in the same pass as reviewing check tags.

- The list on the left shows the dataset's tags, fewest images first.
  - At first only the "Other" category (tags the dictionary does not classify) is shown. Tags you made up usually land here.
  - "Category" switches to all categories or another category. The categories are the same top-level categories as tab 3.
  - "Filter by tag" narrows the list.
- **Tick** a tag to put it on the "To remove" list on the right.
  - For a tag that is not shown (one from another category, for example), type it in the field below and press "Add to removal list". Separate several tags with commas.
  - The images that have the listed tags are shown at the bottom right (up to 120). Double-click one to open its details.
- Press "🗑 Remove the listed tags from all images" and confirm to remove them from every image.
  - Case and underscores/spaces are ignored (`zxzx` and `ZXZX` are both removed).
  - **Tags on every image can be removed too.** The confirmation then warns "Are they trigger words?" and "No" is the default.
  - Removed tags are recorded in "📜 5. Deletion history". One `Ctrl+Z` undoes the whole removal.
  - If a removed tag was a check tag, it also disappears from the "🏷️ Check tags" list.
- Tick **"Also remove automatically from now on"** before removing to add the tags to the always-delete tags ([11.1](#111-️-auto-delete--check-tags)). They are then removed automatically whenever a folder is loaded.
  - The always-delete list matches exactly, so every spelling found (such as `zxzx` and `ZXZX`) is added.
  - The setting is saved right away. You can take the tags off the list in tab 7.
- To classify a tag in the dictionary instead, use "🗂 Classify Other tags" (below). Use this sub-tab for tags you want gone.

### Classifying tags the dictionary does not know (Classify Other tags)

Tags that tab 3 would sort into "Other" (tags with no category in the dictionary) can be registered in the dictionary without leaving tab 2.

1. Press "🗂 Classify Other tags" (その他のカテゴリ分け) at the lower left. The number next to it is how many such tags there are now.
2. The dictionary editor opens with the "Other" tags from all loaded images, the most widely used first.
3. Choose a category for each tag and press "Save". The editor is the same one as "✏ Edit dictionary" in tab 3.

- This needs a JSON dictionary. Create or select one on the settings tab.
- After saving, the other tabs switch to the new categories right away.

---

## 6. Tab 3: Sort & save

Sort the tags into an order that suits training, review the changes and save them to `.txt`.

### Layout

| Area | Contents |
|---|---|
| Top | The number of fixed leading tags, "↕ Sort tags" (タグを整列), "💾 Confirm and save (update txt)" (確定して保存) |
| Category bar | The order of the top-level categories. "↑", "↓" and "Default order" (初期順) change it |
| Left | The file list: original tag count, new tag count, whether it changed |
| Right | The selected image's thumbnail, the caption diff, "✏ Edit dictionary" (辞書を編集) |

The diff uses these marks.

- **Red background with strike-through:** removed tags
- **Green background:** added tags
- **Yellow outline:** tags in the category selected on the category bar

### Recommended steps

1. Set **fixed leading tags** if needed. This is how many tags at the start stay put, from 0 to 20. For example, set `1` if the first tag is your trigger word.
2. Press "↕ Sort tags".
3. Select an image on the left and check the order in the diff on the right.
4. If a tag is in the wrong category, press "✏ Edit dictionary".
   - The image's tags are listed.
   - Choose the right category (for example, change `choker` to `attire`) and press "Save". The JSON dictionary is updated and the change takes effect at once.
5. When everything looks right, press "💾 Confirm and save (update txt)".
   - All `.txt` files are backed up before saving.
   - Only the `.txt` files of changed images are written.

---

## 7. Tab 4: Tag manager

The buttons at the top of the tab switch between two screens.

| Screen | When to use it |
|---|---|
| "🔁 Tag copy" (タグコピペ) | Add tags of one image, chosen by category, to other images ([7.1](#71--tag-copy)) |
| "✏️ Edit tags" (タグ編集) | Select several images and add, remove, rename or sort their tags ([7.2](#72-️-edit-tags)) |

- The app remembers the screen you used last (the first time, "Tag copy").
- Switching keeps the selected images (the selection in the editor and the targets in tag copy).

### 7.1 🔁 Tag copy

Use this with a series of images that share an outfit or character, when you want to give the other images the same outfit tags as one image.

**Loading thumbnails:** this screen lists every image. With many images, the rows appear first and the thumbnails load a little at a time. While they load, a progress line such as "🖼 Loading thumbnails… 120 / 1000" appears above the list, and you can start working right away. Loading pauses while you look at another tab and continues when you come back. A thumbnail that has been loaded once is not loaded again for the same image.

Drag the boundary between the two sides freely. When a side is narrower than its contents, scroll it with the bar below. Resizing the window changes only the width of the targets (right).

#### Steps

1. **Source (left):** select one reference image.
   - Its tags are shown with a count per category, for example `attire (6)`.
2. Tick the categories you want to copy. "Select all" and "Clear all" also work.
3. Check the "Tags to copy" (コピー対象タグ) field.
   - You can edit it directly as comma-separated text: remove tags you do not want, or add new ones.
   - After 3 or more characters, dictionary suggestions appear.
4. Press "Copy edited tags" (編集したタグをコピー).
5. **Targets (right):** select the images to tag. Hold `Ctrl` or `Shift` while clicking to select several.
6. Press "Add tags to selected images" (選択画像へタグを追加).

**How it behaves:**
- Tags the target images already have are kept.
- Of the copied tags, only those not already present are appended.
- Images that received tags are marked with a green row and ✓. The mark clears when you save.
- If you edit the tag field after copying, press "Copy edited tags" again.

#### Saving and the external editor

- "💾 Save changes to txt" (変更をtxtへ保存) makes a backup, then saves.
- "Open folder in external editor" (外部エディタでフォルダを開く) opens the dataset folder in the tool you configured, such as BooruDatasetTagManager.
  - If you have unsaved changes, you are asked to confirm, because the external editor only sees saved files.
- After saving in the external editor, press "Reload from disk" (ディスクから再読み込み) to bring in the latest content.
  - This discards unsaved changes, so you are asked to confirm.

### 7.2 ✏️ Edit tags

| Area | Contents |
|---|---|
| Left, "Image" (画像) | The image list. Hold `Ctrl` or `Shift` while clicking to select several. "Select all", "Invert selection", "Clear selection" |
| Middle, "Tags of the selected images" (選んだ画像のタグ) | The tags of the selected images, and the images that have each tag |
| Right, "Tag list" (タグの一覧) | The tags of the whole dataset ("All tags"), or the tags every selected image has ("Common tags") |
| Bottom | Counts, "↩️ Undo", "↪️ Redo", "💾 Save to txt" (txtに保存) |

Drag the boundaries between the left, middle and right areas freely. When an area is narrower than its contents, scroll it with the bar below. Resizing the window changes only the width of the middle area.

Images without a `.txt` are shown in gray and are not edited.

#### Tags of the selected images (middle)

The "Translation" column next to each tag shows the translation found in the same order as in tab 2 ([Viewing and editing tag translations](#viewing-and-editing-tag-translations); automatic ones in amber italics). Translations cannot be edited here; use tab 2 or the dictionary editor. "🌐 Translate missing" above the table translates only the untranslated tags currently shown in the middle list and refreshes the column (the button works only while "Use AI / machine translation" is on in the settings). Image rows have a navy background and light gray text, so they stand apart from tag rows.

Under each tag row are the images that have the tag. They are open from the start; "Expand all" and "Collapse all" switch them all at once. With several images selected, the "Count" column shows values such as `2/3` (two of the three images).

Tags you added, pasted or rewrote but have not saved yet are shown in bright lime text. A tag row turns lime if at least one selected image added the tag; an image row turns lime only for the images that added it. Saving or undoing brings back the normal color. Differences only in letter case or in `_` versus space, and reordering, do not count. Selected rows use the selection colors (white text on blue).

**Column widths:** drag the header borders to resize any column freely (double-click a border to fit the contents). When the columns are wider than the table, it scrolls sideways. Widths are kept until you quit the app.

**Row order:** with one image selected, rows follow the caption. With several, they start in the order the tags first appear across the images, and after that **adding or renaming tags does not move the rows**. The row of a new tag goes to the add position (start, end or a given position). Rows are reordered when you press "⇅ Sort", select images again, or tags change in another tab (undo and redo bring back the order of that moment). Closed rows and the visible position are also kept while the same images are selected.

**Category filter:** choose a category (the same grouping as tab 3) in "Category" above the table to show only its tags; "All categories" shows everything again. Hidden tags are not affected by operations such as removing ("⇅ Sort" and "📋 Copy" cover all tags of the images). "↑" "↓" are disabled while filtering.

| Operation | What it does |
|---|---|
| "＋ Add" | Adds the tags in the input field (several, separated by commas) to the selected images, at the start, at the end, or at a position. Tags already present are not added |
| "－ Remove" | Removes the chosen tags: choosing a tag row removes it from all selected images, choosing an image row removes it from that image only. The next row is then selected, so you can keep removing (for an image row, the next image of the same tag, otherwise the next tag; at the end, the previous row) |
| "✎ Rename" | Rewrites one chosen tag to the tag in the input field (selected images only) |
| "↑" "↓" | With one image selected, moves the tag |
| "⇅ Sort" | Sorts the tags of the selected images with the settings of tab 3 (the saved number of fixed leading tags, category order and dictionary) |
| "⇄ Replace in all images" | Replaces one tag with another in every image of the dataset. The number of affected images is shown first. Where the new tag is already present, only the old one is removed |
| "📋 Copy" | With one image selected, puts its tags on the clipboard (`a, b, c`) |
| "📥 Paste" | **Replaces** the tags of the selected images with the tags on the clipboard |
| "➕ Paste and add" | Appends only the clipboard tags that are not present yet |
| "Set on all images…" | With one image selected, sets its tags on "Only images without tags" or "Replace in all images". A confirmation appears ("Cancel" is the default) |

Tags that differ only in upper and lower case, or `_` and space, are treated as the same tag.

#### Filtering the images

Select one or more tags in the list on the right (hold `Ctrl` or `Shift` for several) and press a condition button below it to filter the images on the left.

| Button | Images that remain |
|---|---|
| "AND" | Images that have all the selected tags |
| "OR" | Images that have any of the selected tags |
| "XOR" | Images that have exactly one of the selected tags |
| "NOT" | Images that have none of the selected tags |

- The button in use turns blue. Pressing another button changes the condition. Press the blue button again, or "Clear filter" on the left, to remove the filter.
- You can also type tags in the field on the left (separate several with commas). The condition is the pressed button (AND when none is pressed).
- The list is rebuilt when you change the filter (or reload). Images that no longer match after an edit stay in the list.

#### The tag list (right)

- The counts in "All tags" are for the whole dataset, even while filtering.
- The input field shows only the tags that contain the text.
- Sort order: "Most used first", "Least used first", "Name (A to Z)", "Name (Z to A)" or "Category order".
  - Name order is alphabetical. Japanese hiragana and katakana are sorted together (kanji are not sorted by reading).
  - Category order follows the category order of tab 3, most used first within a category, and each row ends with `[category name]`.
- For the tags selected in the list, choose a target ("Selected images", "Filtered images" or "All images") and press "＋ Add" or "－ Remove". The position for adding is the one chosen in the middle panel.

#### Editing while viewing the image large (preview)

Double-click an image in the left list, or press `Space` in the image list, to open it in a separate window.

- You can edit tags while the window is open. Resize and move it as you like; the image scales to the window.
- It shows the image, the file name, its position in the list, the resolution and its tags.
- The height of the tag box does not change with the number of tags; scroll inside it when they do not fit. Drag the boundary below the image to change its height.
- Selecting an image on the left, or an image row in the middle, switches the preview to it.
- "◀ Previous image" and "Next image ▶" step through the images in the order of the left list. Only the view changes, not the selection.
- Close it with `Esc` or ×. Its size and position are kept until you quit the app.

#### Marking images as done

"✔ Done" below the middle table marks the selected images: their rows in the left list turn green and the file names start with "✔".

- If some selected images are marked and some are not, all of them are marked. If all are marked, the button reads "↺ Unmark done" and removes the marks.
- The mark is only a note. It does not change tags and does not count as an unsaved change or an undo step. It is separate from "Confirmed" in tab 2.
- **The marks are kept.** They are saved automatically in the dataset folder, so after quitting the app you can continue where you left off ([Work records](#work-records-作業記録)).

#### Hotkeys

They work while the focus is in the tag editor. While you type in an input field, the field's own keys (typing, copy, paste and so on) take priority.

| Key | Action |
|---|---|
| `Ctrl+E` | Go to the tag input field |
| `Ctrl+D` | Remove the tags chosen in the middle table |
| `Ctrl+PageUp` / `Ctrl+PageDown` | Move the chosen tag earlier / later (one image selected) |
| `Ctrl+F` | Find the tag chosen in the middle in the list on the right |
| `Ctrl+W` / `Shift+W` / `Ctrl+Shift+W` | Add tags to all / selected / filtered images |
| `Ctrl+R` / `Shift+R` / `Ctrl+Shift+R` | Remove tags from all / selected / filtered images |
| `Ctrl+G` | Replace in all images |
| `Ctrl+Shift+F` / `Ctrl+Shift+G` | Filter images by the chosen tags / clear the filter |
| `Shift+F` / `Shift+G` | Go to the filter field of the right list / clear it |
| `Ctrl+1` / `Ctrl+2` / `Ctrl+3` | Go to the left / middle / right list |
| `Ctrl+C` / `Ctrl+V` / `Ctrl+Shift+V` | Copy tags / paste (replace) / paste and add |
| `Space` | Open the preview (image list) |

The tags to add or remove are those chosen in the middle table if it has the focus, otherwise those selected in the right list, otherwise those in the input field.

---

## 8. Tab 5: Deletion history

See when, in which dataset, and which tags were removed, and go back to a backup if needed.

| Area | Contents |
|---|---|
| Projects (プロジェクト) | The dataset folders you have worked on |
| Restore points (復元ポイント) | The backups of the selected project, with the save time and the number of `.txt` files |
| Deletion history / Summary by tag (削除履歴 / タグ別まとめ) | The records of removed tags. Filter with "Tag:" and "File:" ("Clear", "Refresh") |

### Going back

1. Select a restore point and press "Restore to the selected point" (選択したポイントへ復元).
2. All `.txt` files return to that point.
   - The current state is backed up first, so a mistaken restore can be reversed.
   - Restoring clears the undo history.

You can do the same from the menu: Tools → "⏪ Restore from a backup...".

---

## 9. Tab 6: Tag cleansing

This tab is for reviewing the tags of the whole dataset. It has four sub-tabs.

Apart from the tag set builder (9.1), every change made here is unsaved, and `Ctrl+Z` undoes it (`Ctrl+Y` redoes it). To write to the files, save from tab 3 or tab 4. The AI tag completion view also has its own save button.

### 9.1 🧩 Tag set builder (タグセット作成)

Build sets of tags to put in when generating images (trigger, outfits and so on) and turn them into a list for publishing. This sub-tab does not change image captions.

- Select an image in the list on the left to see its caption at the top right (read only). You can filter by file name.
- "+ Add" adds a row: the name on the left (for example `Trigger`), the comma-separated tags on the right. Tag suggestions are shown while typing.
- "+ Add child" adds a variant of the parent above (for example a hairstyle). The box at the top of a row also switches between parent and child.
- "↑" and "↓" move a row, "✕" deletes it.
- Rows that share a name get a yellow border around the name box.
- Each row has its own gray background. Child rows are indented and there is a wider space above each parent row, so each group is easy to see.
- Pick a frequently used set name from "▼" in the name box. "★" opens a menu to register the current name, rename a registered name (the row is renamed too) or delete it from the list. "Edit the registered names..." (the same window as tab 7 → "📚 Dictionary settings" → "🎭 Edit emotion dictionary / set names...") also lets you reorder them. The name of a row itself can be edited by typing in the box.
- "💾 Save" writes to `.lora_taghelper_work/tag_sets.json` in the dataset folder. Saving removes surrounding spaces, empty tags and tags repeated within a row.
  - If there are unsaved changes when you open another folder or close the app, you are asked whether to save.
  - "Clear work records" does not delete the tag sets.
  - Saving here is separate from the dataset: `Ctrl+Z` does not apply to tag sets.
- "📄 List for publishing" shows the list in the format below. "📋 Copy all" copies it. Names and tags go on separate lines, with an empty line before each parent. No list markers or indents are added, so it looks the same on sites that do not render Markdown.

```
Trigger
my_character, blue eyes, orange hair,
hair up
my_character, blue eyes, orange hair, hair up,

casual
casual, blue jacket, denim,
```

#### 🎭 Extract prompt sets (add expressions and the like in one go)

Turns the captions of several images into the tags you call when generating, one row per image.

1. Select images in the list on the left (`Ctrl` / `Shift` to select several).
2. Click "🎭 Extract prompt sets".
3. Click "×" on the tags you do not need. An excluded tag is removed from every row. "↺" restores it.
   - Tags are listed most frequent first. A yellow border marks tags that are on every selected image (character, outfit and so on).
4. Check the rows under "Rows to add" and click "Add".
   - They are added as child rows under the heading row "Expression" (a row gets the name from the emotion dictionary if it matches, otherwise the file name). If a parent whose name contains "expression" (or 表情 / 感情) already exists, no new heading is made and the rows go after its last child (with several such parents, one named "Expression" is used first, otherwise the first one).
   - Images with the same set of tags after excluding become one row; a set already under the heading is not added again. Images with no tags left are skipped.
5. Rename the rows as you like, then click "💾 Save".

**Emotion dictionary:** in tab 7 → "📚 Dictionary settings" → "🎭 Edit emotion dictionary / set names...", register a name and its condition tags (for example name `cat-mouth smile`, condition `smile, :3`). An image that has all the condition tags gets that name. When several match, the one with more tags is used. Matching uses all tags of the image, including excluded ones. "Import from file..." takes a text file with one `name (tag, tag)` per line (for example `cat-mouth smile (smile, :3)`: the name is the whole line, the condition is in the final parentheses) or a JSON list of `replacement` and `trigger_tags` (`tag_replacement.json`). It is separate from the JSON dictionary used for sorting (tag categories). The emotion dictionary and set names are shared by all datasets.

Excluded tags are remembered per dataset (`.lora_taghelper_work/tag_set_extract.json`) and start out excluded next time. Image captions are not changed.

#### 🏷️ Name rows automatically

Rows already extracted can also get names from the emotion dictionary. This applies to rows under parents whose name contains "expression" (or 表情 / 感情): when a row's tags match an entry, its name is overwritten (other rows are left as they are). If the dictionary is empty, you can fill it on the spot. Tags you excluded are no longer in the row, so do not exclude condition tags. In the dictionary editor, a row with an empty condition takes it from the parentheses in the name.

#### 😊 Sort by emotion

Sorts the child rows under parents whose name contains "expression" (or 表情 / 感情), heading by heading. The order is neutral / thinking → joy → shyness → sadness / tears → anger / discontent / disgust → surprise / agitation / anxiety → other, weaker emotions first within a group.

- If AI is set up (tab 7 → "🤖 AI tag completion"), you are asked whether to use it. Using it sends the row names and tags to the AI (no images). Requests count toward the same record as AI tag completion.
- Without AI setup, if you choose not to use AI, or if the AI fails, rows are classified by words in their tags and names (`smile`, `crying`, and so on).
- Adjust with "↑" "↓" if needed, then click "💾 Save".

### 9.2 🖼️ Image comparison (画像比較)

Compare the tags of several images side by side, and add or remove tags in bulk.

- Tick the images you want to compare in the list on the left.
  - With one image, its tag list is shown.
  - With several, the tags they all share and the tags only some have are shown by category, along with which images have each tag.
- "Compare category" (比較カテゴリ) narrows the view, for example to background only or pose only. It starts at "All categories". The categories are the same top-level categories as tab 3.
- Use "Filter by file name" and "← Previous" / "Next →" to find images while selecting (80 per page).
  - "Select all shown" and "Clear selection" also work.
- **Add tags:** type tags in the field and press "Add to selected images". They are added to every selected image.
- **Remove tags:** select tag rows in the comparison table (several are allowed) and press "Remove selected tags from images".
  - Tags shared by every image cannot be removed here.
- **Fix categories:** select tag rows and press "Edit shown tags in dictionary". The same dictionary editor as tab 3 opens.
  - With no row selected, all shown tags are included.
- Double-click a thumbnail to open the same detail view as tab 2.

### 9.3 📊 Statistics & checks (集計・確認)

Problems across the whole dataset are gathered into one list.

| Item | Contents |
|---|---|
| Tag frequency | How many images have each tag |
| Isolated tags | Tags that only one image has |
| Images with few tags | Images with few tags, or none |
| Notation variants | The same tag written in different ways, such as `long_hair` and `long hair` (see the note below) |
| Contradictions | Tags that should not appear together, such as `long hair` and `short hair` |
| Not in the CSV | Tags missing from the Danbooru tag CSV (possible typos) |
| Not in the dictionary | Tags the JSON dictionary does not categorize |
| 16-bit grayscale images | Images in a format that some training scripts load as plain white (filter "Image format notes", 画像形式の注意). Converting them to 8-bit (ordinary grayscale or RGB) in an image editor is the safe choice |

> **Note (notation variants):** the list labels this kind "underscore/space notation variant" (アンダースコア/スペース表記ゆれ), but all of the following differences appear under it:
>
> - underscores and spaces (`long_hair` and `long hair`)
> - upper and lower case (`Long Hair` and `long hair`)
> - full-width spaces, tabs and other whitespace (`long　hair` and `long hair`)
> - escaped parentheses (`saber \(fate\)` and `saber (fate)`)
>
> The suggested replacement is the unescaped spelling (`saber (fate)`).

Selecting an entry shows the matching images, the reason and suggested fixes. You can act right there:

- "Replace tag"
- "Remove tag"
- "Categorize in dictionary editor"
- "Open selected image"

### 9.4 🤖 AI tag completion (AIタグ補完)

Describe the scene in words, and the AI suggests the Danbooru tags that are missing.

**Before you start (in tab 7):**
- Set the Danbooru tag CSV in "📚 Dictionaries".
- Set the provider and API key in "🤖 AI tag completion" ([11.4](#114--ai-tag-completion)).

**How to use it:**
1. Select an image in the list on the left, type something like "cooking in a kitchen" and press `Enter` (or "Send").
2. In the candidate list, tick the tags you want and press "Add checked tags (Ctrl+Enter)".
   - Confident candidates are ticked from the start.
   - Double-click a candidate or use `Alt+1` to `Alt+9` to toggle it.
3. If the AI asks a question, for example "Is the character sitting?", answer "Yes", "No" or "Skip".
   - The tags that match your answer are added. Nothing is sent to the AI at this point.
4. For images of the same scene, hold `Ctrl` or `Shift` and click to select several, then add shared tags such as the background to all of them at once.
5. Added tags appear in "Added tags (unsaved)" at the lower right.
   - To take one back, select it and press "Remove selected tags (Delete)".
   - Write them with "💾 Save to txt (after backup)" or with the save in tab 3.

**Good to know:**
- **Existing tags are never changed.** The AI only adds tags. The tags under "Original tags (the AI does not change them)" cannot be removed here.
- **The AI's answers are checked against the dictionary.** Tags not in the dictionary are corrected to a close spelling or dropped. Meta tags and always-delete tags are never suggested.
- **Notation follows your dataset.** The app detects whether your captions use spaces or underscores, and adds tags in the same style.
- **You can narrow what the AI suggests.** Use the "Focus categories" buttons. For example, pick background when adding to many images at once, and expression when working image by image. The choice is saved separately for multi-image and single-image work.
- **Images are sent only when you ask.** Only when "📷 Attach image" is on and you send, the current image is shrunk and sent. The toggle turns itself off afterwards.
- **You can pick up where you left off.** Rejected candidates, answered questions and the chat log are saved in `.lora_taghelper_ai/` inside the dataset folder. After closing the app, you can continue next time.
- **Traffic is kept low.**
  - Instead of the whole conversation, only the needed information, such as the current tags and rejected candidates, is sent.
  - Sending the same request again reuses the earlier answer.
  - If a per-minute or per-day limit would be exceeded, the app stops before sending.

---

## 10. Tag input assistance (autocomplete)

The tag input fields in tabs 2, 4, 6 and 7 show tag suggestions.

**Setup:**
- In tab 7, "📚 Dictionaries", press "Select CSV..." and choose a Danbooru tag CSV.
  - Column 1 is read as the tag name and column 2 as the translation. The translation column is optional.
  - Any file name or language is fine.
- If none is selected, `output/danbooru-machine-jp.csv` is used. "Reset to default" (標準に戻す) returns to that.

**How to use it:**
1. Type 3 or more characters, for example `whi`, and suggestions appear.
   - Each shows the tag and its translation, such as `white shirt — 白いシャツ`. Up to 12 are shown.
2. Choose with `↓` / `↑` and confirm with `Tab` or `Enter`.
   - Pressing `Enter` without choosing takes the top suggestion.
3. Confirming adds `, ` after the tag, so you can go straight on to the next one, for example `ple` → `pleated skirt`.
4. Press `Esc` or click outside the field to close the suggestions.

---

## 11. Tab 7: Settings

Settings are split into sub-tabs. The first one, "🛠️ General" (全般), has the external editor, the display language ([11.5](#115-display-language-表示言語)), app updates, the thumbnail cache (11.7), the tag list font size (11.8) and the work records. After changing anything, press "💾 Save settings" (設定を保存) at the bottom.

#### Work records (作業記録)

The "Done" marks of the tag editor and the "Confirmed" marks of tab 2 are saved automatically, at every change, in `.lora_taghelper_work/` inside the dataset folder you opened. They come back when you open the same folder again.

- Only the marks are saved. Tags are not written to `.txt` until you press "Save".
- There is one record per opened folder. Opening a parent folder and opening its subfolder use separate records.
- Images are told apart by name (their position in the folder). If you rename or move an image, its marks are not carried over.
- "Clear the records of the current dataset" (今のデータセットの記録を消す) under "Work records" in "🛠️ General" removes every mark of the open dataset after a confirmation (it cannot be undone; tags are not changed).

**External editor ("🛠️ General")**

- Use "Browse..." to choose the executable (`.exe`) launched from tab 4, such as BooruDatasetTagManager, a text editor or VS Code. The dataset folder is passed to it at launch.

### 11.1 🗑️ Auto-delete / check tags (自動削除・要チェックタグ)

**1. Always-delete tags (removed without asking)**

Tags removed immediately, without confirmation, when a folder is loaded.

- Example: quality tags (`masterpiece`, `best quality`, `high quality`)
- Example: noise tags (`monochrome`, `greyscale`, `watermark`, `signature`)
- Example: person-count tags for a LoRA with a fixed number of people (`1girl`, `solo`, only if needed)

**2. Check-before-delete tags (handled after review)**

Tags listed in tab 2, so you can look at the images before deciding whether to remove them.

- Example: clothing and accessories (`glasses`, `hat`, `jacket`, `socks`, `shoes`)
- Example: pose and composition (`sitting`, `standing`, `close-up`)
- Example: character-specific features (`ribbon`, `hair ornament`, `cat ears`)

**Editing the lists:**
- Type a tag and press "➕ Add". Separate tags with commas to add several at once.
- "✏️ Edit", "🗑️ Delete" and "Clear all" change the list.
- "📂 Load from txt" and "💾 Save to txt" exchange the list with a text file.
- If the same tag is in both lists, **the always-delete list wins**, and a yellow warning appears at the top of the screen.

### 11.2 🏷️ Tag sorting & auto-delete (タグ自動整列・自動削除設定)

Controls how tab 3 places tags (the number of fixed leading tags and the tags at fixed positions), and the weight removal on load (whether it is on, and which tags it must not remove or change by mistake). The JSON dictionary, strict mode, category order and user custom dictionary are set in "📚 Dictionaries" ([11.3](#113--dictionaries-辞書設定)).

**Basic sort settings**
- **Default number of fixed leading tags:** the starting value of "fixed leading tags" in tab 3 (initially `1`).
- "🔄 Reset to default order" returns the default number of fixed leading tags and the explicit tag positions to their initial state.

**Explicit tag positions**

Puts specific tags at a fixed position (counted from 1), regardless of the category order. Write one per line as `tag = position`.

```text
# Example: trigger word first, swimsuit fifth
my_character_trigger = 1
swimsuit = 5
```

**Weight removal**

- "Remove tag weight syntax automatically when loading": when on (the default), loading a folder removes weight syntax such as `(tag:1.2)` or `smile:1.2` and turns the tag back into a plain tag (`smile:1.2` → `smile`).
- When off, tags with weight syntax are kept as they are. Turn it off when you use the tags in the form of an image-generation prompt.
- A changed setting takes effect from the next folder you load, after "💾 Save settings". The tags of a dataset that is already loaded do not change.
- While it is off, the "Excluded from weight-removal errors" list below only matters for its priority over the always-delete tags.

**Excluded from weight-removal errors**

When a folder is loaded, training "weight syntax" such as `(tag:1.2)` or `smile:1.2` is removed automatically (`smile:1.2` → `smile`, `(tag)` → `tag`). This list is for tags that must not be removed or changed by mistake in that step, because they look like weight syntax but are ordinary tags.

- Tags listed here are not changed or removed by weight removal. For example, it keeps the emoticon `:3` from being mistaken for a weight `:3` and removed.
- Upper and lower case, and `_` versus spaces, count as the same tag.
- The list starts with Danbooru tags that are easy to mistake for weight syntax: `:3`, `0:00`, `7:08`, `7:24`, `(o)_(o)`, `(+)_(+)`.
- The app recognizes these tags by itself, so they are kept even without being listed. Add your own tags here when you want to protect tags the app cannot recognize.
- If the same tag is also in "Always-delete tags", this list takes priority and the tag is not deleted. A yellow warning appears at the top of the screen.

### 11.3 📚 Dictionaries (辞書設定)

This tab sets the CSV used for tag input suggestions, and the JSON dictionary used for tag categories (with strict mode, the category order and the user custom dictionary). They appear in this order from the top.

**Autocomplete dictionary (CSV)**

- Use "Select CSV..." to choose a Danbooru tag CSV. For how it is used, see [section 10](#10-tag-input-assistance-autocomplete). The CSV chosen here is also used by statistics & checks and by AI tag completion.
- "Reset to default" goes back to `output/danbooru-machine-jp.csv`.

**JSON dictionary in use**

- The recommended file is `output/tag_dictionary_refined.json`. It is based on Danbooru Wiki categories and holds the registered tags with refined subcategories (clothes, head, outerwear, underwear, shoes and so on).
- "Select JSON...": choose a dictionary file. When it loads, the number of categories and tags is shown in green.
  - You can also choose a ZIP that holds exactly one JSON. The JSON is extracted next to the ZIP and used. If a file with the same name exists, you are asked whether to overwrite it (the old file is backed up to `.lora_taghelper_backups`).
- "Create new dictionary...": creates a dictionary with only the frame of 8 categories (people & subject, appearance, attire, expression, pose & held items, NSFW, composition & background, other) and their subcategories, with no tags. The names of the categories and subcategories are written in the display language you create it in (create it with the English display and the names are in English). The dictionary does not change when you change the display language later. Add tags by sorting them in the dictionary editor or by merging another dictionary.
- "Merge updates from another JSON...": brings the contents of another dictionary into the current one.
  - You can also choose a ZIP that holds exactly one JSON (the JSON is read directly; nothing is extracted).
  - The current dictionary is backed up to `.lora_taghelper_backups` first (the newest 30 per dictionary are kept; older ones are deleted automatically).
  - New categories, tags and aliases are added. Existing category definitions and rules stay as they are in the current dictionary.
  - When the two dictionaries put the same tag in different categories, you choose from a list. The incoming side is selected at first, so switch only the rows you want to keep to "current dictionary". "Prefer incoming for all" and "Prefer current for all" also work.
  - A tag that is in the same category in both and differs only because one dictionary has it in "手動追加" (where the dictionary editor puts moved tags) is not listed; the current dictionary's placement is kept.
- "🗂 Edit tag categories...": lists every tag of the current dictionary and the unregistered tags so you can set their category. Search by tag or translation, filter by the current category, select several rows, choose the target and press "Move". The dictionary does not change until you press "Save", and a backup is made before saving.
  - "Unregistered" means tags of the loaded images that are not in the dictionary, and tags that only have a translation. Moving them to a category (including "Other") and saving registers them.
- "Clear": stops using the dictionary and goes back to the built-in categories.
- The category order of the chosen dictionary is shown under "Category order" below.

**Strict mode**

- Setting: "Send tags not in the JSON dictionary to 'other' (strict mode)". **On** is recommended.
- **Off:** tags not in the dictionary are still categorized by simple built-in rules (for example, tags containing `shirt` go to attire).
- **On:** tags not in the dictionary all go to `other` (at the end). The order defined by the dictionary is preserved.

**Category order (sorted top to bottom)**

Use "▲ Up" and "▼ Down" to change the order of the top-level categories. "🔄 Reset category order" returns it to the initial order (when no JSON dictionary is in use, the user custom dictionary is cleared too).

- Each entry is shown as "number. category name", the same as "Category order" in tab 3. Hover over a name to see the category ID (for example `subject`). The names come from the JSON dictionary you have chosen, or are the built-in names when there is none.
- With a JSON dictionary, the initial order is its `category_order`. In a newly created dictionary it is:

1. `subject` (people & subject)
2. `appearance` (hair, eyes, face, body)
3. `attire` (clothing)
4. `expression`
5. `action` (pose, held items)
6. `sexual_attire` (NSFW)
7. `scene` (composition, background)
8. `other` (everything else; always last)

**User custom dictionary**

- When no JSON dictionary is in use, you can assign your own tags, including ones not on Danbooru, to any category.
- While a JSON dictionary is in use, this section is greyed out. To change categories in the JSON dictionary, use "✏ Edit dictionary" in tab 3.

### 11.4 🤖 AI tag completion

Sets up the AI (LLM) used by AI tag completion in tab 6.

| Item | Details |
|---|---|
| Provider | "Gemini" (the default, with a free tier) or "OpenAI-compatible" |
| Gemini | Model (initially `gemini-3.5-flash-lite`), thinking level, API key |
| OpenAI-compatible | Base URL (`…/v1`), model, API key, JSON mode, and whether the model accepts images. Works with OpenAI, OpenRouter, LM Studio, Ollama, vLLM and others. For an AI running on your own computer (a local LLM), the API key can stay empty. The API key is sent to the Base URL as entered, so only set endpoints you trust |
| Limits & token saving | Response reuse, temperature, response timeout (seconds), per-minute and per-day limits, max output tokens (initially 1024), retry max output tokens (initially 2048; 0 disables the retry), number of existing tags sent, number of dictionary hints, max candidates and questions, size of sent images (long side in px) |

- **Where API keys are kept:** not in the settings file, but in Windows Credential Manager. You can also set them with the environment variables `GEMINI_API_KEY` / `OPENAI_API_KEY`.
- **API keys and the distributed app:** keys stay on your PC, so they are not part of the distributed app (ZIP). Each user enters their own. Starting the app from another folder on the same PC shows the saved key.
- **Choosing a model:** you can type in the "Model" field. "🔄 Get list" asks the server with the API key entered (and the Base URL for OpenAI-compatible), after which you can pick a model with the ▼ of the field. For Gemini, only models that can generate text are listed.
- **Free-tier limits:** check the actual values in Google AI Studio and enter them as the per-minute and per-day limits.
- **Carrying over old settings:** settings from the former "AI check" feature (endpoint, model, API key) are carried over to the "OpenAI-compatible" settings the first time the app starts. The API key is moved to Credential Manager and removed from the settings file.
- **What is sent:** when you use an external service, your current tags and the text you typed are sent. If you attach an image, a shrunk copy is sent too. Make sure you have the rights to the image. Also check the terms of the service you use (on a free tier, what you send may be used to improve the service).

### 11.5 Display language (表示言語)

The screens can be shown in Japanese or English.

1. Under "Display language" in "🛠️ General" of the settings, choose a language.
   - **Automatic (match the OS language):** Japanese on Japanese Windows, English otherwise.
   - **日本語** / **English:** always that language, whatever the OS.
2. Press "💾 Save settings".
3. Restart the app. It now shows the language you chose.

- Menus, tabs, buttons, messages and the built-in category names switch language.
- Tag names, category names from your JSON dictionary and file names are shown as written, in either language.
- The files the app saves (`.txt`, dictionaries, settings, history) do not change with the display language. The one exception is the category names of a dictionary made with "Create new dictionary...", which are written in the display language you create it in (they do not change afterwards).
- To add another language, see "Translation files and adding a language" in the [specification](SPECIFICATION.en.md#translation-files-locales-and-adding-a-language).

### 11.6 🌐 Tag translations

Settings for automatic translation, used for the "Translation" column in tab 2, the tag editor of tab 4 and the dictionary editor. Translations from the JSON dictionary and the Danbooru tag CSV work without any setup.

- **Use AI / machine translation:** turns on "🌐 Translate missing". It is off at first.
- **Service:** choose one of two.
  - **AI (uses the AI tag completion settings and API key)** (default): uses the provider, model and API key from the "🤖 AI tag completion" tab. A Gemini API key can be created in Google AI Studio without billing. "Test connection" translates `smile` once (one request).
  - **Google Translate (Cloud Translation API):** enter an API key. It is stored in Windows Credential Manager (the `GOOGLE_TRANSLATE_API_KEY` environment variable also works). A Google Cloud billing account is required even within the free tier.
- **Translate automatically:** works only while "Use AI / machine translation" is on. Off at first. When on, the untranslated tags of the whole dataset are translated once, the first time you open tab 2 after loading a folder. No confirmation of the count is shown, but you are asked if the usage limit would be exceeded ("No" is the default). An error is shown once; nothing is shown when there is nothing to translate.
- **Alert at:** an alert appears when usage reaches this share of the limit (80% at first).
- **Usage:**
  - AI: requests today and the share of the "requests per day" limit in "🤖 AI tag completion". **This includes AI tag completion requests.** Once the limit is reached, AI tag completion is also unavailable for the rest of the day. Without a daily limit, no share or alert can be shown (check the actual free-tier values in AI Studio).
  - Google Translate: characters sent this month and the share of the "Free tier" (500,000 characters at first). Setting up "Budgets & alerts" in Google Cloud is also a good idea.
  - Both count only what this app sent.
- **What is sent:** only the text of tags without a translation, never images, and only when you press "🌐 Translate missing" or when "Translate automatically" is on. Results are saved to the JSON dictionary as automatic translations (or to `tag_translation_cache.json` next to the settings file when there is no JSON dictionary), so the same tag is not sent again. On the Gemini free tier, what you send may be used to improve Google's services.

### 11.7 Thumbnail cache (サムネイルのキャッシュ)

The scaled-down thumbnails are kept in `output/thumbnail_cache/` in the app folder and reused from the next launch. With many large images, the lists appear faster from the second time on.

- When an image is replaced or changed, its thumbnail is made again.
- Thumbnails of small images (under 32 KB) are not kept.
- When the total exceeds 1 GB, the oldest ones are deleted.
- "Clear cache" under "Thumbnail cache" in "🛠️ General" of the settings deletes them all. They are made again when needed.
- This folder holds scaled-down copies of your dataset images. Clear it after working if that matters to you.

### 11.8 Tag list font size

"Tag list font size" in "🛠️ General" of the settings sets the text size of tag lists, from 10 to 24 px (13 px at first).

- It takes effect when you press "💾 Save settings", without restarting.
- Only tag lists change (tables and trees in tabs 2-6, the dictionary editor tables, tag completion candidates). Caption fields, buttons, headers and the rest of the UI do not.
- Row heights grow with the text.
- There is no keyboard shortcut.

---

## 12. How the dictionary works (advanced)

### Two levels: top-level categories and subcategories

The JSON dictionary has two levels: top-level categories, each with subcategories.

```text
Top-level categories (category_order)
  └── attire
        ├── outfit    (uniforms, dresses, swimsuits and other full outfits)
        ├── headwear  (hats, hairbands, ribbons)
        ├── neckwear  (ties, chokers)
        ├── tops      (shirts, blouses, hoodies)
        ├── bottoms   (skirts, pants)
        ├── legwear   (socks, thighhighs, tights)
        └── footwear  (shoes, sneakers, boots)
```

### Sort order

1. Tags are first grouped by the **order of the top-level categories** (subject → appearance → attire …).
2. Inside each group, tags are ordered by the **order of the subcategories** (tops → bottoms → legwear → footwear …).
3. Tags in the same subcategory keep their order from the original caption.

### Editing the dictionary inside the app

"✏ Edit dictionary" in tab 3 lets you change a tag's category on screen and save it, without editing the JSON file by hand. A backup of the dictionary is made before saving.

---

## 13. Troubleshooting

### Q1. I removed tags by mistake. Can I get them back?

**A. Yes, in any of these ways.**
- For the last action, use `Ctrl+Z` (undo). If you undo too far, `Ctrl+Y` (redo) brings it back.
- If you have not saved yet, press "Reload from disk" in "Tag copy" of tab 4, or open the same folder again in tab 1. This returns to the state on disk.
- If you have already saved, use a restore point in "📜 5. Deletion history" to return to the state before saving.

### Q2. Tags I changed in an external editor do not show up in the app.

**A. Press "Reload from disk" in "Tag copy" of tab 4.**
Changes made in an external editor are not loaded automatically.

### Q3. Sorting does not change the order.

**A. Check these two points.**
- The tags may already be in category order.
- If "fixed leading tags" is larger than the total number of tags, every tag is fixed and the order cannot change.

### Q4. No tag suggestions appear.

**A. Check the following.**
- You have typed 3 or more characters.
- A CSV is selected in tab 7, "📚 Dictionaries", and the file exists.

Without a CSV, only the built-in basic tags are suggested.

### Q5. AI tag completion says the Danbooru tag CSV cannot be found.

**A. Select a CSV in tab 7, "📚 Dictionaries".**
AI tag completion uses this CSV to check the AI's answers.

### Q6. AI tag completion says a limit has been reached and will not send.

**A. The per-minute or per-day limit has been reached.**
Wait the number of seconds shown, then send again. You can change the limits in tab 7, "🤖 AI tag completion".

### Q7. AI tag completion says the response was empty and shows no candidates.

**A. Follow the reason given in the message.**
- **Output limit reached:** the AI may have used up the limit while thinking. The app automatically retries once with the "retry max output tokens" limit. If it is still empty, raise "max output tokens" and "retry max output tokens", or lower the "thinking level", in tab 7, "🤖 AI tag completion".
- **Safety filter or blocked input:** rephrase your input and send again.
- **Not accepted under Google's usage policies (PROHIBITED_CONTENT):** Google refused the request under its usage policies. App settings (such as max output tokens) cannot lift this. If you attached an image, remove it; otherwise change your input, or switch the provider to "OpenAI-compatible" (for example, a local model).
- The end of the message shows the tokens used (input, output, thinking). Include it when you ask for help.

### Q8. AI tag completion says the server is too busy to respond.

**A. Google's servers are temporarily overloaded (error 503 or similar). Wait a little and send again.**
The app automatically resends up to twice, after 2 and 4 seconds. This message appears when the server is still busy. If it keeps happening, choose another model in tab 7, "🤖 AI tag completion". Resends count toward the per-minute and per-day limits.

### Q9. The app does not start or the screens look wrong, as if `.venv` (the Python environment) were broken.

**A. Delete the `.venv` folder, then run `setup.bat` again.**
`setup.bat` removes the Qt files the app does not use (Qt Quick/QML, Designer and so on) to make `.venv` smaller (from v0.14.6). If anything goes wrong, making `.venv` again restores everything. Your settings, dictionaries and history are outside `.venv`, so they are kept.

### Q10. At startup the app says "The JSON dictionary cannot be read".

**A. The selected JSON dictionary file is broken.** Fix the file shown in the message, or choose another dictionary (or clear the selection) in "📚 Dictionaries" of tab 7 and save. If there is a backup made when the dictionary was saved, you can also go back to it. Until then, categories are shown with the built-in classification, and sorting and dictionary editing are not available.

---

*LoRA-TagHelper User Manual Version 1.4*
