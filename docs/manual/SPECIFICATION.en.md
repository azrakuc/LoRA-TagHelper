# LoRA-TagHelper Specification

English | [日本語](SPECIFICATION.ja.md)

This document brings together the README and the current behavior of the implementation, as of v0.15. For step-by-step instructions, see the [user manual](USER_MANUAL.en.md).

Labels in quotes, such as "Delete from all images", are the labels of the English UI. The app shows Japanese or English (Settings → Display language).

---

## Contents

1. [Overview](#1-overview)
2. [Requirements, installation and launch](#2-requirements-installation-and-launch)
3. [Screens and workflow](#3-screens-and-workflow)
4. [Features](#4-features)
5. [Tag handling (parsing, matching, notation)](#5-tag-handling-parsing-matching-notation)
6. [Files and data formats](#6-files-and-data-formats)
7. [Safety (save, backup, undo, restore)](#7-safety-save-backup-undo-restore)
8. [Data sent outside the app](#8-data-sent-outside-the-app)
9. [Architecture (for developers)](#9-architecture-for-developers)
10. [Tests](#10-tests)
11. [Known limitations and open issues](#11-known-limitations-and-open-issues)

---

## 1. Overview

LoRA-TagHelper is a desktop tool for cleaning up the tags in a LoRA training dataset, which is a set of images, each with a caption `.txt` of the same name.

- The app works with two tag lists:
  - **Always-delete tags** are removed automatically when a folder is loaded.
  - **Check-before-delete tags** are reviewed against the images before you decide.
- The original `.txt` files stay untouched until you press "Confirm and save". A backup is always made right before saving.
- Other features:
  - Sorting tags by category
  - Copying tags between images
  - Editing the tags of selected images together (tag editor)
  - Comparing and auditing tags across the dataset
  - AI suggestions for missing tags (AI tag completion)
- All normal editing runs locally. Data leaves the machine only for AI tag completion, automatic tag translation (when set up) and the check for a new version ([section 8](#8-data-sent-outside-the-app)).

---

## 2. Requirements, installation and launch

| Item | Details |
|---|---|
| OS | Windows is the main target. The app also runs on other operating systems through Python |
| Python | 3.10 or later |
| GUI | PySide6-Essentials 6.8 or later (only the parts of PySide6 the screens use) |
| Dependencies | `requirements.txt`: PySide6-Essentials, Pillow, google-genai, openai, pydantic, rapidfuzz, keyring. Not included in the repository; `setup.bat` installs them with pip (they are not redistributed). Licenses: PySide6 LGPL-3.0, Pillow MIT-CMU, google-genai and openai Apache-2.0, pydantic, rapidfuzz and keyring MIT. Keep the list in the About dialog (`THIRD_PARTY` in `ui/widgets/about_dialog.py`) in line with `requirements.txt`. If the app is ever redistributed in a bundled form such as an exe, check the LGPL obligations first |

### Windows

1. Run `setup.bat` once. It creates a project-local `.venv` and installs `requirements.txt`. This step needs an internet connection.
   - It does not keep the downloaded packages in the pip cache (`--no-cache-dir`). Running it again downloads them again.
   - If `.venv` has the full PySide6 (with WebEngine and more) from an earlier version, it deletes `.venv` and creates it again. The full PySide6 shares files with PySide6-Essentials, so it cannot be uninstalled. `.venv` holds no settings or dictionaries.
   - After installing the libraries, `tools/trim_qt.py` removes the Qt files this app does not use from PySide6 (v0.14.6, Issue #42; about 107 MB). Only the files in its list are removed (Qt Quick/QML and the Lottie and QML debugger plugins that need it, Designer, developer tools such as `uic`, `rcc` and `lupdate` and developer data such as `include/` and `metatypes/`, and translations other than `qtbase_*.qm`). The `.pyi` files for type hints are kept. The PySide6-Essentials version and the list version are recorded in `.venv/lora_taghelper_trim.json`; when they match, it finishes at once (it removes the files again only after PySide6 is reinstalled or the list changes). A failure does not stop the setup (the app works without removing them). If something goes wrong, delete `.venv` and run `setup.bat` again.
2. Launch the app with `start.bat`. If `.venv` is missing, the script tells you to run `setup.bat` and exits.

> Run `setup.bat` again whenever the dependencies change. AI tag completion, for example, added new packages. When you update from the app, the update does this for you ([7.6](#76-updating-the-app)).
>
> To delete a pip cache left by earlier installs, run `py -m pip cache purge`. It clears the pip cache of the whole PC (other Python projects too), so `setup.bat` does not do it automatically.

### Manual setup

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe lora-taghelper.py [dataset folder]
```

- The entry point is `lora-taghelper.py`.
- If you pass a folder as an argument, the app loads that folder at startup.

---

## 3. Screens and workflow

The seven tabs along the top are meant to be worked through from left to right.

```text
[📂 1. Dataset] → [🏷️ 2. Tag review] → [📋 3. Sort & save] → [🔁 4. Tag manager]
→ [📜 5. Deletion history] → [🧹 6. Tag cleansing] → [⚙️ 7. Settings]
```

| Tab | Purpose |
|---|---|
| 1. Dataset | Pick a folder (drag and drop, or a recent folder), run the automatic cleanup on load, and see a summary |
| 2. Tag review | For each check-before-delete tag, review the matching images, then delete or keep the tag. Add tags to the selected images and edit captions one by one |
| 3. Sort & save | Sort tags by category, review the diff and save to `.txt`. Fix dictionary categories on the spot |
| 4. Tag manager | Switches between "Tag copy" (pick tags from a source image by category and add them to several images; integrates with an external editor) and "Edit tags" (edit the tags of the selected images together) |
| 5. Deletion history | Browse and search the deleted-tag history, and restore from a backup |
| 6. Tag cleansing | Sub-tabs: "Tag set builder", "Image comparison", "Statistics & checks", "🤖 AI tag completion" |
| 7. Settings | Sub-tabs: "General" (external editor, display language, app updates, thumbnail cache, work records), "Auto-delete / check tags", "Tag sorting & auto-delete", "Dictionaries" (the autocomplete dictionary, the JSON dictionary, strict mode, the category order and the user custom dictionary), "🤖 AI tag completion", "Tag translations". "Save settings" is below the tabs |

### Menu and shortcuts

| Action | Shortcut |
|---|---|
| Open folder | `Ctrl+O` |
| Go to sort & save | `Ctrl+S` |
| Undo the last change | `Ctrl+Z` |
| Redo the undone change | `Ctrl+Y` / `Ctrl+Shift+Z` |
| Exit | Menu only (Qt assigns no standard shortcut on Windows) |
| Deduplicate tags in all images / Restore from a backup | Menu only |
| Check for a new version (Help → Check for updates...) | Menu only |

---

## 4. Features

### 4.1 Loading a dataset (tab 1)

- **Images:** `.png` `.jpg` `.jpeg` `.webp` `.bmp` `.gif` files. Extensions match in any case.
  - Subfolders are read down to the "Folder depth" (0–5, default 0). 0 means the folder itself only; 1 adds the subfolders directly inside it. The value is stored in `ui_settings.dataset_scan_depth` in `config.json` (Issue #26).
  - Hidden folders (names starting with `.`, or with the Windows hidden attribute) and folder links (symbolic links, junctions) are never read. This also excludes the app's own `.lora_taghelper_backups`, `.lora_taghelper_ai` and `.lora_taghelper_work`.
  - Subfolders that cannot be read are skipped (an unreadable selected folder is an error).
  - Files are listed in natural order, so `2.png` comes before `10.png`. Images in the folder itself come first, then each subfolder in turn.
  - The display name, deletion history and AI tag completion conversations identify an image by its path from the selected folder (`sub/001.png`). Images in the folder itself use the file name only, as before.
  - Changing the depth while a folder is open asks whether to reload it, and also whether to discard unsaved changes if there are any.
- **Image orientation:** EXIF rotation is not applied; images are shown as stored in the file. This holds for thumbnails, the large view, tab 3's preview and images sent to the AI. Many training scripts also load images without applying the rotation, so the orientation you tag matches the one that is trained.
- **Captions:** the `.txt` file with the same name as the image.
  - The app reads it as UTF-8 first, then retries as CP932 (Shift_JIS).
  - Leading and trailing whitespace is removed.
- **Images without a caption:**
  1. All existing `.txt` files are backed up first.
  2. Then an empty `.txt` is created for each such image. Files are created exclusively, so an existing file is never overwritten.
  - You can use these empty files as targets for adding or pasting tags in tab 4.
- **Strip weights:** when `ui_settings.strip_weights_on_load` in `config.json` is `true` (the default), every load turns emphasis syntax such as `(tag:1.2)`, `((tag))` or `tag:0.8` into the plain tag (in memory). When it is `false`, nothing is stripped and tags with weight syntax are kept as they are (change it with "Weight removal" in the "Tag sorting & auto-delete" settings tab; it takes effect from the next folder you load).
  - Only a matching pair of `( )` around the whole tag is removed (`(o)_(o)` is unchanged).
  - `:number` counts as a weight only when a tag name remains in front of it and that name is not all digits. `:3` (an emoticon) and `0:00` (a time) are unchanged.
  - Tags in "Excluded from weight-removal errors" (`protected_tags`) are unchanged (compared after normalization).
- **Automatic cleanup:** runs these steps in memory, then moves to tab 2. It can be undone.
  - When `ui_settings.auto_clean_on_load` in `config.json` is `true` (the default), it runs automatically on load.
  - When it is `false`, the "🚀 Run automatic cleanup and go to review" button runs it. This setting cannot be changed from the UI.
  1. **Remove always-delete tags:** tags that **exactly** match an always-delete tag are removed. Partial matches are never removed. Tags that are also in "Excluded from weight-removal errors" are kept (`effective_always_delete_tags()`).
  2. **Count check tags:** the matching images are counted for each check-before-delete tag.
- **Summary:** the screen shows the selected folder, the total number of images, and how many have a `.txt` and how many do not.
- **Unsaved changes:** before reloading (for example with "Reload from disk"), the app asks whether to discard them.
- **Missing JSON dictionary:** if the configured dictionary is not found, the app uses the built-in categories and the user custom dictionary.

### 4.2 Tag review (tab 2)

- The left pane lists the check-before-delete tags found in the dataset, with their image counts.
  - When a tag is in both lists, the always-delete list wins and the tag is left out of this list.
- Each tag has three actions.

  | Action | Behavior |
  |---|---|
  | Delete from all images | Removes the tag, by exact match, from every image that has it |
  | Delete from confirmed | Removes the tag only from images whose "Confirmed" box is checked |
  | Keep | Does nothing |

- If unconfirmed images remain when you delete, the app shows a warning.
- Each deletion is recorded in the deletion history ([6.4](#64-deletion-history-historyjson)).
- **Adding tags to the selected images:** you can add several tags separated by commas.
  - Tags already present are not added again (case and `_`/space differences count as the same tag; see [section 5](#5-tag-handling-parsing-matching-notation)). A tag typed twice in the input is added once.
  - New tags go at the end; nothing is re-sorted.
- Double-clicking an image opens a large preview. You can page through the images and edit each caption directly.
- **Classify Other tags:** Collects the tags of all loaded images that tab 3 would sort into "Other" (those for which `ConfigManager.get_sort_category_classifier` returns `other`), most widely used first, and opens them in the dictionary editor (the same one as "✏ Edit dictionary" in tab 3). Requires a JSON dictionary. Saving notifies every tab of a dictionary change.

- **Remove unwanted tags (sub-tab):** switched with the check-tag screen by sub-tabs. Lists every tag in the dataset, fewest images first (the "Other" category at first), and removes the chosen tags from all images.
  - The list is built by `core.tag_edit_service.tag_usage()`. Spelling variants (case, underscores and spaces) are merged into one tag.
  - Removal uses `remove_tags_with_history()`, which adds records in the same format as check-tag deletion to the deletion history (tab 5). The removed spellings are also recorded in each image's `deleted_tags`.
  - One removal is one undo step. The check-tag summary is rebuilt afterwards.
  - Unlike tab 6, tags shared by every image can be removed. The confirmation then warns and defaults to "No".
  - "Also remove automatically from now on" adds every spelling found to the always-delete tags and saves the settings file right away. The tags are also added to the list being edited in tab 7, so saving the settings later does not drop them.
### 4.3 Sort & save (tab 3)

Sorting works as follows (`core/tag_sorter.py`).

1. Tags with an **explicit position** (`tag = position`, counted from 1) are set aside.
2. Of the remaining tags, the first **N fixed tags** stay where they are. N ranges from 0 to 20 and defaults to 1.
3. The rest are put into groups by category.
   - The groups follow the **category order**, and `other` always comes last.
   - With a JSON dictionary, tags inside each group follow the order of the dictionary's `tags` array, which is the subcategory order.
   - Tags that are not in the dictionary go to the end of their group. Tags that rank equally keep their original order (stable sort).
4. The tags from step 1 are inserted at their positions. Explicit positions take priority over the fixed tags.

**How a tag's category is decided:**

| Situation | Category |
|---|---|
| JSON dictionary in use | The category from the dictionary. An alias (`aliases`) takes the category of its canonical tag |
| Strict mode on | Tags not in the dictionary go to `other` |
| Strict mode off | Tags not in the dictionary are guessed with built-in rules |
| No JSON dictionary | Built-in categories plus the user custom dictionary |

**Diff view:** removed tags have a red background and strike-through, added tags have a green background, and the selected category has a yellow outline.

**Saving:** "💾 Confirm and save" makes a backup, then writes only the `.txt` files that changed ([section 7](#7-safety-save-backup-undo-restore)).

**Dictionary editing:** "✏ Edit dictionary" lets you change the categories of the selected image's tags and save them to the JSON dictionary. The dictionary is backed up first and replaced through a temporary file.

### 4.4 Tag manager (tab 4)

The tab switches between "Tag copy" and "Edit tags" (`ui/views/tag_manager_view.py`). The screen used last is kept in `ui_settings.tag_manager_page`. Switching keeps the selected images. Dataset changes reach the visible screen immediately; the hidden screen gets them all at once when it is shown.

#### 4.4.1 Tag copy

- **Loading thumbnails:** both tables (source and targets) show every image, so building them creates only the rows, and the thumbnails are loaded on the GUI thread a little at a time (`TagSetEqualizerView.load_pending_thumbnails`).
  - Each step takes about 30 ms, then the events (input, painting) are processed before the next step. The same image is put into both tables at once and counted once.
  - While loading, a progress line (`loaded / total`) and a bar appear above the tables. Loading pauses while the tab is not visible and continues when it is shown.
  - Thumbnails that are already loaded are put into the rows immediately from `ThumbnailIconCache` (`cached_icon()`). They are not reloaded while the path, modification time and size are the same.
  - The image column has a fixed width. With "resize to contents", every icon update re-measured many rows, which slowed loading with many images (about twice as long at 1,000 images).
- Pick one source image. Its tags are shown with a count per category. Choose the categories you want to copy.
- You can edit the tags to copy as comma-separated text, with autocomplete.
- Select several target images and add the tags.
  - Existing tags on the targets are kept.
  - Only tags that are not already there are appended (merge).
  - The change can be undone.
- **External editor:** launches the configured executable with the dataset folder.
  - Changes made in the external editor are not detected automatically. Use "Reload from disk" to bring them in.

#### 4.4.2 Edit tags

`ui/views/tag_editor_view.py`. The image list is on the left, the tags of the selected images in the middle (parent rows = tags, child rows = the images that have the tag) and a tag list on the right. The lists are models that draw only the visible rows (`tag_editor_models.py`).

- **Scope:** images without a `.txt` are shown in gray and are not edited.
- **Comparison:** adding, removing, renaming, replacing and filtering compare with the normalization in [chapter 5](#5-tag-handling-parsing-matching-notation).
- **Column widths:** the user can resize every column (no column stretches automatically). If the columns are wider than the table it scrolls sideways; widths and the sideways position survive rebuilding. Widths are not saved.
- **Translation column:** tag rows show the translation found in the order of [4.10](#410-tag-translations) (view only; not on image rows). Only the visible rows are looked up. It is read again when the selection changes, the dictionary changes or the screen is shown.
- **Image row colors:** image rows use background `#000080` (navy) and text `#e4e4e7` (`IMAGE_ROW_BACKGROUND` and `IMAGE_ROW_TEXT` in `ui/views/tag_editor_models.py`, via the model's BackgroundRole / ForegroundRole). Tag rows are unchanged. Selected rows keep the selection color.
- **Unsaved tag color:** in the middle list, the text of a tag that is in the current tags but not in the saved txt (`original_tags`) is `#a3e635` (lime) (`UNSAVED_TAG_TEXT` in `ui/views/tag_editor_models.py`; decided by `added_since_saved` in `core/tag_edit_service.py`). Tags are compared by the same keys as the tag lists. On a tag row only the tag column is colored, if at least one selected image added the tag; an image row is colored only if that image added it. The tooltip says "Added since the last save". No extra record is kept, so saving, undo and reloading restore the color, and it stays on images that could not be saved. Selected rows use the selection colors.
- **"🌐 Translate missing":** translates only the untranslated tags currently shown in the middle list, then rebuilds the translation column. Whether it can be pressed follows "Use AI / machine translation" in the settings (also right after saving them). The confirmations before sending are the same as for tab 2's button ([4.10](#410-tag-translations)).
- **Tags of the selected images:** when images are selected, tags are listed in the order they first appear across them; several spellings are joined with ` / `. Child rows are open (there is no limit on the number of images).
- **Keeping the row order** (`core/tag_index.SelectionOrder`): while two or more images are selected, editing on this screen does not move rows. The row of a new tag goes to the add position (the end for other edits), and the new tag of a rename or replace appears where the old one was. Rows are reordered on a new selection, on "⇅ Sort" and when a change from another screen is applied. Returning to a tag state shown before (undo, redo) restores the order of that state (up to 32 are remembered). With one image, rows follow the caption. Closed rows and the top visible row are also kept while the same images are selected.
- **Category filter:** limits the middle list to the tags of one chosen category (anything not in tab 3's category order counts as `other`). Data is not changed. It stays across selections and is not saved. Moving ("↑" "↓", `Ctrl+PageUp`, `Ctrl+PageDown`) is disabled while filtering.
- **Editing:**
  - Add: puts the tags from the input field at the start, the end or a given position. Tags already present are skipped.
  - Remove: a tag row removes it from all selected images; a child row removes it from that image only. If a removal (including one from the right list) takes away every selected row of the middle list, the next row is selected: the next tag for a tag row, the next image of the same tag (otherwise the next tag) for a child row, and the previous row if there is no next one.
  - Rename: replaces one chosen tag in the selected images.
  - Move: one position earlier or later, with one image selected.
  - Sort: sorts the selected images with the same settings as tab 3 (the saved number of fixed leading tags, category order, per-tag positions and dictionary; `sort_options()`).
  - Replace in all images: turns one tag into another in every image of the dataset (where the new tag is already present, only the old one is removed).
  - Copy and paste: the tags of one image go to the clipboard as `a, b, c`. Paste replaces; paste and add appends only the missing tags.
  - Set on all images: sets one image's tags on the images that have no tags, or on all images (replacing). "Cancel" is the default of the confirmation. It covers the whole dataset even while filtering.
- **Tag list (right):** "All tags" (counts for the whole dataset) or "Common tags" (tags every selected image has). It can be filtered by text.
  - Sort orders: most or least used first; name ascending or descending (case and hiragana/katakana are not distinguished); category order (tab 3's category order with `other` last, most used first within a category, the category name added to each row).
  - The selected tags can be added to or removed from the selected, filtered or all images.
- **Filtering images:** the conditions are AND (has all), OR (has any), XOR (has exactly one) and NOT (has none) (`core/tag_index.filter_items`).
  - Selecting tags in the right list and pressing a condition button puts them into the left input field and filters. With nothing selected, the pressed condition is applied to the tags in the input field.
  - Typing in the field filters about 0.25 seconds after you stop. The condition is AND when no button is pressed.
  - The button in use is shown pressed; pressing it again removes the filter. "Clear filter" releases all four buttons.
  - The list is rebuilt only when the filter changes or the data is reloaded.
- **Preview:** a double click, or `Space` in the image list, opens a separate non-modal window (`image_preview_window.py`) that scales the image to fit. Choosing a row in the left list or an image row in the middle switches it. The previous and next buttons change only what is shown, in list order (not the selection). One window is reused. Its size and position are not saved. Tags are shown in a box below the image; its height does not depend on the number of tags (it scrolls) and is changed by dragging the boundary.
- **Done mark:** toggles `ImageItem.is_work_done` on the selected images (a mixed selection marks all; if all are marked, the marks are removed). The row in the list gets a green background and "✔" before the name. It is not part of undo or unsaved changes and is saved at once to the work records ([4.12](#412-work-records)). It is separate from `is_checked` ("Confirmed" in tab 2).
- **Hotkeys:** see [section 7.2 of the user manual](USER_MANUAL.en.md#72-️-edit-tags). They work only while the focus is in the tag editor, and input fields keep their own keys.

### 4.5 Deletion history (tab 5)

- Lists the dataset folders you have worked on and the deletion records, with search.
- Each record holds the file name, the deleted tag, the caption before and after, the time and whether the image was confirmed.
- "Restore from this backup" brings back all the `.txt` files from the chosen point ([7.4](#74-restoring-from-a-backup)).

### 4.6 Tag cleansing (tab 6)

| Sub-tab | What it does |
|---|---|
| Tag set builder | While looking at image captions, build and save named sets of tags, and copy a list for publishing |
| Image comparison | With one image selected, lists its tags. With several, shows the common tags and differences by category, and which images have each tag |
| Statistics & checks | Gathers tag frequency, isolated tags, images with few tags, notation variants, contradictions, tags missing from the CSV and tags missing from the dictionary into one review list |
| 🤖 AI tag completion | The AI suggests missing tags ([4.7](#47-ai-tag-completion-sub-tab-of-tab-6)) |

**Categories:** the "Compare category" filter in image comparison, the "Category" filter in tab 2's unwanted-tag removal and the "Category" column in statistics & checks use the same rules and labels as tab 3's sorting ("How a tag's category is decided" in [4.3](#43-sort--save-tab-3)).
- A tag classified into a category that is not in the category order is treated as "other", just as sorting puts it last.
- Subcategories are not shown.
- The logic lives in `ConfigManager.get_sort_category_classifier()`, which adds the "other" rule above to the result of `ConfigManager.get_tag_group_classifier()`. Tab 3's highlighting, tab 4 and AI tag completion use `get_tag_group_classifier()`. When the JSON dictionary cannot be read, both fall back to the built-in classification (built-in dictionary, then rules; the user custom dictionary is not used). The application still starts in this state and explains at startup how to fix it. Category names and order, translations and statistics are shown as they are without a dictionary. Sorting, the dictionary editor, saving the category order and saving a translation report an error and change nothing, and nothing is sent for automatic translation without being asked.

**Tag set builder:** (`core/tag_set.py`, `ui/views/tag_set_builder_view.py`, `ui/widgets/tag_set_rows.py`)
- There is one list of tag sets per dataset. A row has a name, tags and parent/child (one level). Captions are not changed.
- Saving removes surrounding spaces, empty tags and duplicates within a row (order kept; line breaks also separate tags). Rows with neither name nor tags are not saved.
- The list for publishing puts one empty line before each parent; parents and children alike are written as a name line and a tag line (no Markdown markers or indents). Each tag line ends with `,`.
- With unsaved changes, you are asked before loading another folder, closing, or updating from inside the app. Reloading the same folder keeps the form.
- A broken file is moved to `.bak`. If the file cannot be read, saving is disabled.
- **Prompt set extraction** (`core/tag_set_extract.py`, `ui/views/tag_set_extract_dialog.py`): from the current tags (including unsaved edits) of the selected images, makes one row per image (named after the file without extension) and adds them as children of the expression heading (a parent whose name contains "expression", 表情 or 感情; the one named like the heading of the current language first, otherwise the first one). Without such a heading, "Expression" is created. Rows with the same set of tags after excluding (order ignored), and sets already under that heading, are not added. Images with no tags left are skipped.
- Excluded tags are remembered when rows are added. Remembered tags that are not on the current images are kept.
- **Sort by emotion** (`core/emotion_sort.py`, `ui/views/tag_set_emotion_sort.py`): orders the child rows of expression headings by group and intensity (1–5). Classification uses the AI of the AI tag completion settings (40 rows per request; names and tags are sent; usage is shared) or words in the tags and names. The app does the sorting; rows missing from the AI response are classified by words.
- Rows with the same name get a colored name box.
- "Name rows automatically" overwrites the names of child rows of expression headings whose tags match the emotion dictionary.
- The **emotion dictionary** (`core/emotion_dictionary.py`) and **frequently used set names** are stored in `config.json` as `emotion_rules` and `tag_set_names`, shared by all datasets. A row is named by the entry whose condition tags are all on the image (compared after normalization; more tags win), otherwise by the file name. The editor is `ui/widgets/tag_set_dictionary_dialog.py` (opened from "Dictionary settings" in tab 7; its Save button writes immediately).

**Image comparison:**
- You can add tags to all selected images.
- You can delete the tags selected in the comparison table from the selected images. Tags shared by every image in the dataset cannot be deleted here.
- Thumbnails use a shared cache and are shown 80 at a time.
- You can filter by file name and move between pages.

**Problems that "Statistics & checks" finds:**
- Underscore and space variants of the same tag
- Contradicting tags on the same image, for example `long hair` with `short hair`, two different person counts, or `smile` with `expressionless`
- Tags not in the Danbooru CSV
- Tags not in the JSON dictionary
- 16-bit grayscale images (without alpha). Converted to RGB with Pillow, this format turns almost white; training scripts that load images with Pillow may see the same, so converting to 8-bit is recommended. Detection reads only the file header (filter "Image format notes")

Selecting an entry lets you replace or delete the tag, categorize it in the dictionary, or open the image details, right there.

All edits in this tab happen in memory and can be undone. To write them to disk, save from tab 3 or tab 4. The AI tag completion view also has its own save button.

### 4.7 AI tag completion (sub-tab of tab 6)

From a short description such as "studying in a classroom", the AI suggests the Danbooru tags that are missing.

#### Setup

| Item | Details |
|---|---|
| Tag dictionary | The Danbooru tag CSV set in tab 7, "Dictionaries". If none is set, `output/danbooru-machine-jp.csv` is used |
| Provider | Gemini (the default) or any OpenAI-compatible API (OpenAI, OpenRouter, LM Studio, Ollama, vLLM and others) |
| API key | Stored in Windows Credential Manager under the service name `LoRA-TagHelper`. The environment variables `GEMINI_API_KEY`, `GOOGLE_API_KEY` and `OPENAI_API_KEY` also work |
| Model list | "Get list" in the settings asks the server (`list_models`, `core/ai_assist/llm`). For Gemini only models supporting `generateContent`. The list is not saved; only the chosen name goes to `config.json` |

#### How it works

1. Select an image, type a description and press `Enter` to send it.
2. Check the candidates you want and press "Add checked tags" (`Ctrl+Enter`).
   - High-confidence candidates are checked from the start.
   - `Alt+1` to `Alt+9` also toggle the checks.
3. Answer the AI's questions with "Yes", "No" or "Skip".
   - An answer only adds the matching tags. It does not call the API.
4. With several images selected, you can add shared tags, such as the background, to all of them at once.

#### Guarantees

- **Existing tags are never changed.** The AI only adds tags. The only tags you can remove are the ones you added, that is, tags that were not in the original caption.
- **Candidates are checked against the dictionary.** The AI's output goes through these checks in order, and anything that fails is dropped.
  1. Is the tag in the dictionary, including aliases? If not, the app corrects it to a close spelling (using rapidfuzz). If no close tag is found either, the tag is dropped.
  2. Meta tags, artist, copyright and character tags, and always-delete tags are dropped.
  3. Tags that already exist, are pending addition, or were rejected are dropped.
  4. When focus categories are set, a tag whose category is known and outside the focus is dropped.
  5. If no valid candidate remains, the app fills in candidates from a reverse dictionary search, labeled "dictionary search".
- **Notation follows the dataset.** The app detects how most tags in the dataset are written and converts added tags to match.
  - It checks whether tags use spaces or underscores, and whether parentheses are escaped (`\(`).
- **Categories match tab 3.** The "Focus categories" buttons narrow which aspects the AI suggests.
  - The selection is saved separately for multi-image mode and single-image mode.
- **Images are sent only on request.** Only when you turn on "📷 Attach image" and send, the current image is resized (512 px on the long side by default), converted to JPEG and sent. The toggle turns itself off after sending. 16-bit grayscale images are reduced to 8-bit first (otherwise they would turn white).
- **Added tags are unsaved changes.** They show up in the other tabs right away and can be undone.

#### Token saving and limits

- The app never sends the full conversation. It sends only this state:
  - Existing tags (up to 60) and tags pending addition
  - Rejected tags and answered questions
  - Recent inputs, focus categories and missing categories
  - Hints from the dictionary (up to 15)
- The AI answers in a compact JSON format.

  ```json
  {"s":[["tag","h"]],"p":[["tag","m"]],"q":[{"i":"id","t":"question","y":["tag"],"n":["tag"]}]}
  ```

  - `s`: tags the input states directly.
  - `p`: tags inferred from the context.
  - `q`: questions. `y` lists the tags to add for "yes", and `n` the tags to add for "no".
  - A malformed response is retried once.
  - When the response text is empty, the reason (blocked input, or the finish reason such as the output limit or a safety filter) and the tokens used (input, output, thinking) appear in the error message and the log.
  - With Gemini, only when the output limit is the cause, the request is retried once with the "retry max output tokens" setting (default 2048). If that value is 0 or not larger than the max output tokens, there is no retry. Gemini counts thinking tokens toward the output limit. The retry counts toward the per-minute and per-day limits.
  - With Gemini, when the input or output is refused under Google's usage policies (PROHIBITED_CONTENT), the message says that settings cannot lift it and suggests removing the image, changing the input, or switching the provider. There is no retry.
  - With Gemini, on server-side errors such as overload (500, 503, 504), the request is resent up to twice, after 2 and 4 seconds. If it still fails, the app shows "the server is too busy to respond". Resends count toward the per-minute and per-day limits. Rate limits (429) and other errors are not resent.
- Sending the same request again reuses the earlier response (`ai_cache.json`, up to 300 entries).
- When the per-minute or per-day limit is reached, the app stops before sending. Usage is kept in `ai_usage.json` for the last 30 days. Both files are written to a temporary file and then replace the original.

#### Resuming a conversation

For each image, the rejected candidates, answered questions, inputs and chat log are saved to `<dataset>/.lora_taghelper_ai/state.json`. You can pick up where you left off after restarting the app.

#### Main settings (defaults)

| Setting | Default |
|---|---|
| Provider | `gemini` |
| Gemini model / thinking level | `gemini-3.5-flash-lite` / `minimal` |
| OpenAI-compatible base URL / model | `http://localhost:11434/v1` / `gemma3` |
| OpenAI-compatible JSON mode / image input | On / Off |
| Temperature / max output tokens | 0.2 / 1024 |
| Retry max output tokens | 2048 (0 = no retry) |
| Response timeout | 90 seconds |
| Requests per minute / per day | 10 / 0 (unlimited) |
| Max candidates (s / p) / max questions | 8 / 8 / 2 |
| Response cache | On |
| Long side of sent images | 512 px |

Settings from the retired "AI check" feature (`ai_api_key` / `ai_base_url` / `ai_model`) are carried over to the OpenAI-compatible settings at startup. A plain-text API key is moved to Credential Manager and then removed from `config.json`.

### 4.8 Tag input assistance (autocomplete)

Available in the tag input fields of tabs 2, 4, 6 and 7.

- The dictionary is a Danbooru tag CSV. Column 1 is read as the tag name and column 2 as the translation. The translation column is optional.
- After you type 3 or more characters, up to 12 candidates appear, in the order they appear in the CSV.
- Choose with `↑` / `↓` and confirm with `Tab` / `Enter`.
  - Confirming adds `, ` at the end so you can keep typing.
- `Esc` closes the list.

Without a CSV, only the built-in basic tags are suggested.

---

### 4.9 Display language (Japanese / English)

- Chosen with "Display language" on the settings tab (`ui_settings.language`: `auto` / `ja` / `en`). It takes effect at the next start.
- With `auto`, the OS language is used if a translation file exists for it; otherwise English.
- What switches: UI text (menus, tabs, buttons, messages), messages from `core/` (errors, save progress, AI tag completion explanations), built-in category names and descriptions, and Qt's standard buttons (`qtbase_<lang>.qm`).
- What does not: tag names, category names from the user's JSON dictionary, file names and paths, logs, and the instructions sent to the AI (in English).
- Saved data (`.txt`, JSON dictionaries, `config.json`, `history.json`) does not depend on the display language.
  - The only exception is the names (`label`) of the categories and subcategories written into a new dictionary template (`build_empty_dictionary_template()`). They are written in the display language at creation (the `N_()` markers in `DEFAULT_CATEGORY_TEMPLATE`), so English users can create an English dictionary.
  - The IDs and the structure of the categories and subcategories do not depend on the language. A dictionary that has been created is not rewritten when the display language changes.
- Text with no translation is shown in Japanese.

### 4.10 Tag translations

Tab 2's tables (check tags and unwanted-tag removal), the middle list of the tag editor in tab 4 (view only) and the dictionary editor show a "Translation" column (`core/tag_translation.py`, `ui/widgets/translation_ui.py`).

- **Lookup order:** the JSON dictionary's `translations` (`{normalized tag: translation}`) → the second column of the Danbooru tag CSV → the JSON dictionary's `machine_translations` (automatic translations) → the automatic translation cache. The last two are shown in amber (`#fbbf24`) italics. Keys are compared after the normalization in chapter 5.
- **Saving:** translations edited by hand are written to the dictionary's `translations` and the tag is removed from `machine_translations` (empty removes it from both and from the cache). Automatic translations are written to `machine_translations` right after they arrive (not for tags with a hand-edited translation). At startup and when the settings are saved, translations that are only in the cache are copied there too. Writing to the dictionary backs it up once per session. The dictionary editor saves translations together with the categories and keeps automatic translations written to the file while it was open. Merging dictionaries combines `translations` and `machine_translations` separately (the existing translation wins for the same tag) and drops automatic translations for tags that have a hand-edited one.
- **Automatic translation:** settings are `tag_translation` in `config.json` (`enabled`, `service`, `free_chars`, `alert_percent`, `auto_translate`; defaults off, `ai`, 500,000 characters, 80%, off). Results are stored in `tag_translation_cache.json` (next to the settings file, not tracked by Git) and in the JSON dictionary's `machine_translations`, so the same tag is not sent again. A corrupt cache is moved to `tag_translation_cache.json.<timestamp>.bak` and the app starts with an empty one (as with the settings and history files).
  - `ai`: untranslated tags are sent 30 at a time through the AI tag completion connection (`create_provider()`), and `{"t": [[tag, translation], ...]}` JSON comes back (Gemini receives the response schema via `LLMProvider.generate(schema=...)`). `UsageTracker.check()` runs before and `record()` after each request, so requests are counted in the same record as AI tag completion (`ai_usage.json`). The limit is AI tag completion's `rpd_limit`. It runs on a worker thread with a progress dialog.
  - `google`: Cloud Translation API v2, 100 at a time (progress is shown and "Cancel" is checked before each request). Monthly character counts are kept in the same cache file. The API key lives in Credential Manager (`google_translate`) or the `GOOGLE_TRANSLATE_API_KEY` environment variable, and is sent in the `X-goog-api-key` header, not in the URL.
  - **How it runs:** the requests run on a QThread (`run_with_progress` in `ui/widgets/translation_ui.py`, which uses `start_worker`), so the window does not freeze. Saving what was translated (cache, usage and the JSON dictionary: `TagTranslator.commit`) happens on the GUI thread after the requests end. What was translated is kept when it stops on an error, a limit or "Cancel". When the app is closed, a running translation is stopped before its next request (`request_cancel`) and the app waits for it to end.
  - **Translate automatically (`auto_translate`):** works only while `enabled` is also on (`TranslationSettings.runs_automatically`). Once per folder load, the first time tab 2 is shown, the untranslated tags of the whole dataset are translated (`MainWindow._schedule_auto_translation`; right after loading if tab 2 is already the current tab). No count confirmation is shown; only a limit overrun asks ("No" is the default). An error is shown once; nothing is shown when there is nothing to translate or a translation is already running. Afterwards `Change.DICTIONARY` is notified so the translation columns refresh.
  - With "🌐 Translate missing" (tabs 2 and 4), before sending, the number of tags and usage are confirmed; if the limit would be exceeded, a warning defaults to "No". After sending, an alert appears when usage reaches the alert share. Usage counts only what this app sent.

### 4.11 Thumbnail cache

`core/thumbnail_disk_cache.py`. Scaled-down images are stored as PNG in `output/thumbnail_cache/` and read back from the next launch.

- The key is the absolute path, file size, modification time (ns) and target size of the image. A changed image is made again.
- Images under 32 KB are not kept. Files are written to a temporary file and then moved into place.
- When the total exceeds 1 GB, the oldest written files are deleted down to 90%.
- "Clear cache" in "General" of the settings deletes everything.
- It is used only when enabled by the app entry point (`lora-taghelper.py`); tests do not use it.

### 4.12 Work records

`core/work_record.py`. The images' `is_work_done` ("Done" in tab 4) and `is_checked` ("Confirmed" in tab 2) are saved to `<opened folder>/.lora_taghelper_work/state.json`.

```json
{"version": 1, "images": {"1.png": ["done"], "sub/2.png": ["checked", "done"]}}
```

- **Keys:** paths relative to the opened folder (separated by `/`). Only images with a mark are written.
- **Loading:** `DatasetModel.load` sets the marks as it creates the images. Nothing is saved while loading.
- **Saving:** on a dataset change notification (switching "Confirmed", undo, redo and so on), on the done button and when the app closes, the file is rewritten through a temporary file if its content changed. Records of images that are not loaded are kept. The file is deleted when no mark is left, and the folder is not created while there has never been a mark.
- **Failures:** a failed write is shown in the status bar and logged, and written again at the next change. An unreadable or broken file is moved aside to `.bak` and the dataset loads without marks.
- **Clearing:** "Clear the records of the current dataset" in "General" of the settings. After a confirmation (default "No") it deletes the records, including those of images that are not loaded, and removes the marks on screen. The undo history is kept, so undoing an earlier edit returns that image's "Confirmed" mark to its state before the edit.

### 4.13 Tag list font size

`ui/style.py`. Set with "Tag list font size" in "General" of the settings (10 to 24 px, default 13).

- **Storage:** `ui_settings.tag_list_font_size` in `config.json` (out-of-range or non-integer values are treated as 13). It is applied without restarting through `apply_tag_list_font_size()` only when "💾 Save settings" changed it, and at startup through the same function (`lora-taghelper.py`).
- **Scope:** only lists marked with `mark_tag_list(view)` (dynamic property `tagList`). The app stylesheet rule `QAbstractItemView[tagList="true"] { font-size: Npx; }` does the work. Caption fields, buttons and headers are unchanged. Covered: tables and trees in tabs 2-6, the middle and right lists of the tag editor, the dictionary editor and merge tables, and the tag completion popup.
- **Row height:** table rows are `max(30, text height + 14)` px. Tables that size rows to their contents (the tab 6 comparison) are measured again when the size changes.
- **Widget lifetime:** it only marks views and keeps no reference to them (see the rules in section 9).
- One setting for all lists. No shortcut keys.

---

## 5. Tag handling (parsing, matching, notation)

| Operation | Rule |
|---|---|
| Parsing | Split on commas, trim whitespace and drop empty tags. Order is kept |
| Writing | Join with `, ` on one line |
| Removing always-delete and check-before-delete tags | **Exact match**, case-sensitive. Partial matches are never removed |
| "Already present?" when adding tags (tabs 2, 4, 6) | **Normalized comparison** (same as "Dictionary and category lookup" below). `smile` is not added to an image that has `Smile`. Duplicates in the input are merged |
| Adding, removing, renaming, replacing and filtering in the tag editor (tab 4) | Normalized comparison |
| Removing and replacing in tab 6 | Normalized comparison. All spellings of a tag (such as `long_hair` and `Long Hair`) are removed or replaced together |
| Adding and removing in AI tag completion | Danbooru-form comparison ("AI and Danbooru dictionary lookup" below). Only tags that were not in the original caption can be removed |
| Menu "Deduplicate tags in all images" | Exact match |
| Dictionary and category lookup | Normalize first: unescape parentheses (`\(` → `(`) → lowercase → `_` to space → collapse all whitespace (half- and full-width spaces, tabs, newlines and so on) into one space and trim |
| AI and Danbooru dictionary lookup | The same normalization, compared in Danbooru form (spaces turned into `_`) |
| Weight stripping | Remove a matching pair of `( )` around the whole tag and a trailing `:number`. When nothing or only digits come before `:number` (`:3`, `0:00`), it is not a weight. Tags in "Excluded from weight-removal errors" are compared after normalization and left unchanged |
| List order | Case-insensitive. Among tags that differ only in case, the all-lowercase one comes first, so the order is the same on every run |

> Adding, removing and replacing tags is implemented in `core/tag_edit_service.py`; the comparison is chosen with the `match` argument (`exact` / `normalized` / a function).
> The rule "tags on every image cannot be removed" is used only by tab 6 (`tags_on_every_item`).
>
> There is a single normalization implementation, `core/tag_dictionary.normalize_tag` (space form). The Danbooru form is `to_booru_tag`, the same result with spaces turned into `_`.
> AI tag completion, the Danbooru dictionary and the dictionary tools (`tools/`) all use it.
> For example, `Long_Hair`, `long　hair` (full-width space) and `long⇥hair` (tab) are all treated as `long hair`, and `Saber \(Fate\)` as `saber (fate)`.
> The spelling in the caption is never changed; normalization is only used for comparison.

---

## 6. Files and data formats

### 6.1 Where files are stored

Locations are decided in one place, `core/app_paths.py`. "App folder" in the table is the source folder when run from source, and the folder of the exe in the packaged build (in preparation), so the packaged build must be placed in a writable folder (not `Program Files`). Bundled files (`locales/`, `ui/icons/`, `LICENSE`) are never written; a PyInstaller build reads them from `_internal/`, and missing ones are logged at startup.

| File | Location | Contents | In Git |
|---|---|---|---|
| `config.json` | App folder | Settings | No |
| `history.json` | App folder | Deletion history | No |
| `ai_usage.json` / `ai_cache.json` | Same folder as `config.json` | AI usage / response cache | No |
| `.lora_taghelper_backups/<timestamp>/` | Each dataset folder | `.txt` backups made before saving, restoring and creating empty files | No |
| `.lora_taghelper_backups/<name>.<timestamp>.bak` | Next to the JSON dictionary | Dictionary backups made before each update. The newest 30 per dictionary are kept; older ones are deleted at each save | No |
| `.lora_taghelper_ai/state.json` | Each dataset folder | AI tag completion conversation state | No |
| `.lora_taghelper_work/tag_sets.json` | Each dataset folder | Tag sets ([4.6](#46-tag-cleansing-tab-6)) | No |
| `.lora_taghelper_work/tag_set_extract.json` | Each dataset folder | Tags excluded in prompt set extraction | No |
| `.lora_taghelper_work/state.json` | Each dataset folder | Work records (done and confirmed marks; [4.12](#412-work-records)) | No |
| `output/` | App folder | Generated dictionaries and CSVs. Default CSV: `output/danbooru-machine-jp.csv`. Recommended dictionary: `output/tag_dictionary_refined.json` | No |
| `output/thumbnail_cache/` | App folder | Thumbnail cache ([4.11](#411-thumbnail-cache)) | No |
| `config.example.json` | App folder | Example settings file | Yes |
| `update_backups/v<version>/` | App folder | Files from before an update from the app (those overwritten or removed). The newest 3 are kept ([7.6](#76-updating-the-app)) | No |
| `update.log` | App folder | Progress of updates from the app | No |
| `.lora_taghelper_files.json` | App folder | The files installed by the last update (used to find files removed in the next update) | No |

### 6.2 Settings file (config.json)

At startup the file is merged over the defaults. `ui_settings` is merged one level deep, so missing keys take their defaults. If the file is broken, it is moved aside to `config.json.YYYYMMDD-HHMMSS-ffffff.bak` and the app starts with the defaults. Saving writes a temporary file and then replaces the original.

| Key | Type | Default | Description |
|---|---|---|---|
| `always_delete_tags` | array | `bow`, `bowtie`, `dress`, and 42 more (full list: `DEFAULT_CONFIG` in `core/config_manager.py`) | Always-delete tags |
| `check_before_delete_tags` | array | `apron`, `bikini`, `buruma`, and 73 more (same place) | Check-before-delete tags |
| `protected_tags` | array | `:3`, `0:00`, `7:08`, `7:24`, `(o)_(o)`, `(+)_(+)` | Tags excluded from weight-removal errors: tags that must not be removed or changed by mistake when weight syntax is stripped on load. If the same tag is also in the always-delete tags, this list wins (compared after normalization). The settings screen warns when a tag is in both lists |
| `recent_folders` | array | `[]` | Recently opened folders |
| `ui_settings.thumbnail_size` | number | `160` | Not used at present |
| `ui_settings.theme` | string | `dark` | Not used at present (the theme is always dark) |
| `ui_settings.auto_clean_on_load` | boolean | `true` | Whether to clean up on load (not editable from the UI) |
| `ui_settings.strip_weights_on_load` | boolean | `true` | Whether to strip weight syntax on load (change it with "Weight removal" in the settings). A `config.json` without this setting, or with a broken `ui_settings`, is treated as on |
| `ui_settings.external_editor_path` | string | `""` | External editor executable |
| `ui_settings.tag_manager_page` | string | `"copy"` | The screen used last in tab 4 (tag copy or edit tags) |
| `ui_settings.tag_list_font_size` | number | `13` | Text size of tag lists in px (10 to 24; "Tag list font size" in the settings; applied immediately) |
| `ui_settings.language` | string | `"auto"` | Display language (`auto` = match the OS, `ja`, `en`). Takes effect at the next start |
| `ui_settings.dataset_scan_depth` | number | `0` | How many levels of subfolders tab 1 loads (0 to 5; 0 = the folder itself only). One setting for the whole app |
| `ui_settings.check_updates_on_startup` | boolean | `true` | Whether to check for a new version at startup ("App updates" in the settings). Treated as on when missing |
| `ui_settings.skipped_update_version` | string | `""` | The version for which "Skip this version" was chosen at a startup check |
| `fixed_tag_count` | number | `1` | Number of fixed leading tags |
| `tag_group_order` | array | Built-in group order | Category order for the built-in categories |
| `custom_tag_groups` | object | `{}` | User custom dictionary (tag → group). Not used while a JSON dictionary is in use |
| `tag_dictionary_path` | string | `""` | Path to the JSON dictionary |
| `tag_dictionary_mode` | string | `legacy` | `legacy` (built-in) or `json` |
| `tag_dictionary_group_order` | array | `[]` | Category order for the JSON dictionary |
| `other_position` | string | `keep` | How `other` is placed |
| `fixed_tag_positions` | object | `{}` | Explicit positions (tag → position) |
| `sort_strict_mode` | boolean | `false` (key absent) | Strict mode. Takes effect only while a JSON dictionary is in use |
| `autocomplete_csv_path` | string | `""` | Path to the Danbooru tag CSV |
| `ai_assist` | object | Defaults in [4.7](#47-ai-tag-completion-sub-tab-of-tab-6) | AI tag completion settings. API keys are never stored here |

### 6.3 JSON dictionary

```json
{
  "version": 1,
  "updated_at": "2026-10-28T00:00:00Z",
  "category_order": ["subject", "appearance", "attire", "...", "other"],
  "categories": {
    "appearance": {
      "label": "外見(髪・目・顔・体)",
      "tags": ["long hair", "short hair", "blue eyes"],
      "subcategories": {
        "hair": { "label": "髪", "tags": ["long hair", "short hair"] },
        "eyes": { "label": "目", "tags": ["blue eyes"] }
      }
    },
    "other": { "label": "その他", "tags": [], "position": "keep" }
  },
  "aliases": { "long_hair": "long hair" },
  "rules": { "legacy_group_map": { "clothing": "attire" } }
}
```

- `category_order`: the order of the categories. This is the sort order.
- `categories.<id>.tags`: the tags in the category. The array order is the order inside the group.
  - Subcategories are expressed by listing the tags in this array in subcategory order. `subcategories.<id>` also holds each subcategory's own `label` and `tags` (used by the dictionary editor and the merge).
- `aliases`: maps an alias to its canonical tag. An alias is put in its canonical tag's category.
- `rules.legacy_group_map`: maps the built-in groups to categories in the dictionary.
  - A group that is not written there is chosen automatically from the categories in the dictionary (for example the built-in "face & hair" group, `face_hair`, looks for `hair`, `face`, `eyes`, `body_parts` in that order, and then `appearance`).
- **The template for a new dictionary:** "Create new dictionary..." creates 8 categories without tags (`subject`, `appearance`, `attire`, `expression`, `action`, `sexual_attire`, `scene`, `other`) and the frame of their subcategories. The structure follows the categorized dictionary (`output/tag_dictionary_refined.json`). `other` gets `position: keep`. The "manual" subcategory (`manual`) is created when the dictionary editor moves a tag.

**Loading:** the loaded dictionary is cached. It is read again when the file's path, modification time or size changes.

**Dictionaries in a ZIP** (v0.14.5): choosing the JSON dictionary in use and merging also accept a ZIP that holds exactly one JSON (folders and the `__MACOSX/` and `._` files added by macOS are not counted; with no JSON, two or more, or a JSON that cannot be read, the app explains why and stops). When choosing the dictionary, the JSON is extracted next to the ZIP under the same name and used. If a file with that name exists, the app asks before overwriting it and backs it up first (written through a temporary file). When merging, the JSON is read directly and no file is created.

**Editing tag categories** ("🗂 Edit tag categories..." in settings, `ui/widgets/dictionary_category_dialog.py`):
- Shows every tag listed in the dictionary's categories (not aliases). Categories are not added, renamed or removed.
- Tags of the loaded images and of `translations` / `machine_translations` that are not in the dictionary (aliases excluded) are shown as "Unregistered". Moving and saving registers them with the spelling used in the images.
- On save the dictionary is read again, tags are moved with `core.tag_dictionary.move_tags_to_categories` (the same code as the dictionary editor), a backup is made and the file is replaced.

**Merging** ("Merge updates from another JSON..." in settings):
- New categories, tags and aliases are added.
- Existing category definitions and rules keep the current dictionary's values.
- When the two dictionaries put the same tag or alias in different places, you choose from a list. The incoming dictionary's value is preselected.
- However, a tag that is in the same category in both and differs only because one side has it in the "手動追加" (`manual`) subcategory is not listed; the current dictionary's placement is kept. "手動追加" is where the dictionary editor puts moved tags that have not been sorted into a subcategory yet.

### 6.4 Deletion history (history.json)

```json
{
  "version": 2,
  "projects": [{ "path": "C:/dataset/a", "...": "..." }],
  "records": [{
    "folder_path": "C:/dataset/a", "filename": "001.png", "deleted_tag": "smile",
    "before_caption": "1girl, smile", "after_caption": "1girl",
    "is_checked": true, "timestamp": "2026-11-10 12:00:00"
  }]
}
```

The older format, a file holding only an array of records, can still be read. If the file is broken, it is moved aside to `history.json.YYYYMMDD-HHMMSS-ffffff.bak` and the history starts empty. Saving writes a temporary file and then replaces the original.

### 6.5 Danbooru tag CSV

- The basic format is two columns, `tag,translation`, with no header.
- Column positions can be changed (`DictConfig`), so the tagcomplete format (`name,category,count,aliases`) can also be read.
- The encoding is UTF-8, with or without a BOM.
- The CSV is not shipped with the app. You can get one from, for example, [booru-japanese-tag](https://github.com/boorutan/booru-japanese-tag).

---

## 7. Safety (save, backup, undo, restore)

### 7.1 Edits happen in memory

Every edit changes the tag lists in memory. The `.txt` files are written only when you save.

### 7.2 Saving

1. Every `.txt` in the dataset is copied to `<dataset>/.lora_taghelper_backups/YYYYMMDD_HHMMSS_ffffff/`.
   - `.txt` files in subfolders keep their folder structure (`<timestamp>/sub/001.txt`), so files with the same name in different folders never overwrite each other.
   - The depth that was loaded is recorded in `backup_info.json`.
   - If a folder with that name already exists, the timestamp is advanced 1 microsecond at a time until a free name is found.
2. Only the `.txt` files of changed images are written, as UTF-8.
   - Each file is written to a temporary file in the same folder (`.<name>.txt.<random>.tmp`) and then replaces the original, so a failed write never leaves a half-written `.txt`.
   - Image files are never modified.
   - No new `.txt` is created for an image you have not tagged.
3. If some files fail to write, the rest are still saved. The app reports how many succeeded and failed, and lists the failed files.

### 7.3 Undo and redo

- Undo and redo revert and reapply edits in memory. They do not touch files on disk (`UndoStack` in `core/undo_stack.py`).
- A step records **only the images that changed, with their state before the change** (tags, confirmed flags, records of removed tags). Up to 30 steps are kept.
- `Ctrl+Z` goes back one step at a time; `Ctrl+Y` (or `Ctrl+Shift+Z`) redoes. Recording a new action clears the redo history.
- The state is compared before and after each action and recorded **only when it changed**. Actions that change nothing (for example "Keep", adding tags that are already present, or sorting data that is already sorted) are not recorded.
- What counts as one step:
  - A bulk action (automatic cleanup, deletion, adding tags, sorting, pasting, replacing, deduplication, adding or removing in AI tag completion, each tag editor operation): one step per action
  - Switching "Confirmed" on a thumbnail in tab 2: one step per switch
  - Direct editing in tab 2's caption editor: one step at the first change after selecting an image. Continued editing of the same image stays in that step (after another action or an undo, the next change starts a new step)
  - The large detail view (tabs 2 and 6): all changes made while it is open form one step. Just looking records nothing
- The undo and redo history is cleared when a dataset is loaded, when it is reloaded from disk, and when the open dataset is restored from a backup. Restoring a different project from the deletion history keeps the open dataset's history.
- When the state is reverted or reapplied, the tabs are updated to match.

### 7.4 Restoring from a backup

1. The app checks that the chosen backup sits directly inside the dataset's `.lora_taghelper_backups`.
2. The current state on disk is saved as a new backup, so a mistaken restore can be undone.
3. `.txt` files that are not in the backup are deleted.
   - Empty `.txt` files are kept, since they were created after the backup taken before empty files were made.
   - Only files within the depth recorded when the backup was taken are deleted (`backup_info.json`; older backups without it count as 0). `.txt` files in deeper subfolders are not touched.
4. The backed-up `.txt` files are copied back to their original folders and the dataset is reloaded. The undo history is cleared.
   - If the subfolder no longer exists, it is not created; the file counts as a failure.

### 7.5 Exiting

If a save, a load or an AI response is still in progress, the app waits for it to finish before closing.

### 7.6 Updating the app

If you use the app from a GitHub release ZIP, you can update it to a new version from the app (v0.14.5).

- **Check:** At startup (can be turned off in the settings; on by default) and with Help → Check for updates..., the app asks GitHub for the latest full release (drafts and pre-releases are ignored). At startup nothing is shown if the check fails. When a new version is available, the release notes are shown with "Update", "Open the release page" and "Later". At startup, "Skip this version" is offered too.
- **Download:** After confirming unsaved changes, the app downloads the release source ZIP (with progress; you can cancel). It checks that the ZIP has `lora-taghelper.py`, `core/version.py` and `requirements.txt`, and that the version in `core/version.py` matches the release. It stops if the ZIP has a path that leads outside it.
- **Replace:** After the app closes, `tools/apply_update.py` does the following in a separate window and writes the progress to `update.log`:
  1. Waits for the app to exit.
  2. Copies the files that will be overwritten or removed to `update_backups/v<current version>/` (the newest 3 are kept).
  3. Overwrites them with the files of the new version. Files listed by the last update (`.lora_taghelper_files.json`) that the new version no longer has are removed (nothing is removed on the first update, which has no list; entries that point outside the app folder are ignored). If it fails part way, it restores the files and stops.
  4. Runs `pip install --no-cache-dir -r requirements.txt` and removes the unused Qt files (with the new version's `tools/trim_qt.py`; from v0.14.6), as `setup.bat` does.
  5. Starts the app again.
- **Files left alone:** your own files such as `config.json`, `history.json`, `ai_*.json`, `tag_translation_cache.json`, `output/` and `.venv/` (they are not in the ZIP, so they are not overwritten; a list of paths that are never changed or removed is kept as well).
- **Development builds** (versions like `0.15.dev0`) do not check at startup and do not update, because that would overwrite the code under development.
- While the repository is not public, the check cannot succeed ("No release was found").

**Updating the packaged exe** (what differs; the check dialog and not updating development builds are the same)

- **Which one:** `is_packaged` in `core/app_paths.py` tells whether the app runs from source.
- **Download:** the release attachment `LoRA-TagHelper-v<version>-windows-x64.zip` is used (`exe_asset_name` in `core/updater.py`). Without it the app says so and stops. The top folder of the ZIP must have `LoRA-TagHelper.exe` and `app_version.txt`, and the version in `app_version.txt` must match the release.
- **Replace:** the app starts the new version's exe from the extracted folder with `--apply-update` and closes (`ui/update_apply.py`). That exe waits for the old app to exit, does steps 2 and 3 above (back up, overwrite, remove files that left, restore on failure) and starts the replaced exe. Because a backup is the whole app, only the one of the last update is kept (`EXE_BACKUP_KEEP`). It creates no settings or other files.
- **Cleanup:** the started exe removes the work folder passed with `--remove-update-dir` (only a folder directly under the temp folder whose name starts with `lora_taghelper_update_`).
- **Making a release:** attach the ZIP made by `tools/build_exe.py nuitka --zip` without renaming it. It contains the version (`app_version.txt`) and the list of installed files (`.lora_taghelper_files.json`).
- **Icon:** `ui/icons/app.ico` (16 to 256 px) is used for all windows and the taskbar (`ui/app_icon.py`) and for the exe file.
- **License texts:** the build puts into `licenses/` the texts of the bundled libraries (found from the modules in Nuitka's report), Python's text, the LGPL-3.0 and GPL-3.0 texts for Qt (`tools/licenses/`) and a list with notices (`THIRD_PARTY_NOTICES.txt`) (`tools/collect_licenses.py`). The build stops if a library has no text.

---

## 8. Data sent outside the app

| Feature | Destination | What is sent |
|---|---|---|
| AI tag completion | The configured provider (Gemini or an OpenAI-compatible API) | Existing tags, your input, rejected tags, answered questions and dictionary hints. A resized image only when "📷 Attach image" is on |
| Automatic tag translation (only when turned on in the settings; off by default) | `ai`: the provider set for AI tag completion (Gemini or an OpenAI-compatible API). `google`: Google's Cloud Translation API | Only the names of tags that have no translation yet (normalized). To the AI, the instruction asking for the translation is sent along with them. Images, captions and text you typed are not sent |
| Checking for and downloading a new version (at startup, can be turned off; Help → Check for updates...) | GitHub (`api.github.com` and the release ZIP) | Only the app name and version (User-Agent). No user information or data |
| Everything else | Nothing is sent | — |

- API keys are never stored in `config.json` (they go to the Credential Manager or an environment variable; the Google Translate key too).
- With a local LLM such as Ollama, you can use AI tag completion and automatic tag translation (`ai`) without sending anything off the machine.
- With "🌐 Translate missing", the number of tags and the usage are shown and confirmed before sending. Only while "Translate automatically" is on in the settings, tags are sent automatically without a count confirmation (a confirmation still appears if usage would exceed the limit) ([4.10](#410-tag-translations)).
- Before using an external service, check how that provider handles your data.

---

## 9. Architecture (for developers)

```text
lora-taghelper.py        Entry point
core/                    Logic with no Qt dependency
  dataset.py             Loads images and captions (DatasetModel / ImageItem)
  tag_parser.py          Parses and writes tags, strips weights
  tag_cleaner.py         Automatic cleanup, check-tag counting and deletion
  tag_edit_service.py    Adding, removing and replacing tags (with the choice of comparison)
  tag_index.py           Tag editor counting (all tags, tags of the selected images) and image filtering
  thumbnail_disk_cache.py Thumbnail cache on disk (4.11)
  work_record.py         Saving and loading work records (done and confirmed marks; 4.12)
  tag_translation.py     Tag translations (lookup in dictionary, CSV, automatic order; saving to the dictionary; AI / Google automatic translation and usage)
  tag_sorter.py          Sorting and categorization
  tag_dictionary.py      JSON dictionary loading, normalization, sort keys
  version.py             The app version (same number as the Git tag vX.Y)
  updater.py             Updating the app (latest release check, download, ZIP check, replacing files; 7.6)
  update_process.py      Shared by the replacement step (waiting for exit, the log, the language)
  file_safety.py         Shared helper that moves a corrupt file aside to `.bak` (settings, history, translation cache)
  dictionary_io.py       Dictionary backups (newest 30 kept), saving through a temporary file, settings-tab dictionary operations (check, template, merge)
  dictionary_merger.py   Dictionary merging and conflict detection
  tag_quality_checker.py Statistics and problem detection
  tag_suggester.py       Autocomplete candidates
  app_paths.py           Folders of user files and bundled files
  config_manager.py      Settings and dictionary cache
  backup_manager.py      Saving, backups, restore
  undo_stack.py          Undo and redo (recording and restoring the state of changed images)
  history_manager.py     Deletion history
  ai_assist/             AI tag completion
    service.py           Single entry point that ties the parts together (AIAssistService)
    assistant.py         Builds requests, handles caching and retries
    prompt.py            Instructions and the state that is sent
    validator.py         Parses responses and checks them against the dictionary
    booru_dictionary.py  Danbooru dictionary (lookup, translations, reverse search, spelling correction)
    categories.py        CategoryMap (shares tab 3's categories)
    tag_format.py        Converts between Danbooru form and the dataset's notation
    session_store.py     Saves conversation state
    settings.py          AISettings, API keys, migration of old settings
    llm/                 gemini / openai_compat / usage (usage tracking and cache)
ui/                      PySide6 screens
  main_window.py         Tab layout, menus, wiring between views, change notifications, waiting on exit
  save_controller.py     Saving txt files (confirmation, progress, result messages)
  restore_controller.py  Restoring from backups and reloading from disk
  update_controller.py   The screen side of updating (check, notice, download, starting the replacement)
  update_apply.py        Replacement for the exe version (done by the new version's exe)
  dataset_events.py      Notifies each tab of dataset changes (DatasetEvents)
  gc_tuning.py           After a dataset is loaded, excludes long-lived objects from GC
  views/                 One view per tab
    tag_manager_view.py        Tab 4 container (switches between tag copy and edit tags)
    tag_editor_view.py         Tab 4 "Edit tags"
    tag_editor_models.py       List models of the tag editor
    tag_editor_dialogs.py      Tag editor confirmations (replace, set on all images)
    image_preview_window.py    Separate preview window of the tag editor
    tag_check_remove.py        Tab 2 "Remove unwanted tags" (RemoveTagsTab)
    tag_cleansing_view.py      Tab 6 parent (switches sub-tabs, dispatches change notifications)
    tag_cleansing_compare.py   Tab 6 "Image comparison" (CompareTab)
    tag_cleansing_findings.py  Tab 6 "Statistics & checks" (FindingsTab, finding definitions)
    tag_cleansing_common.py    Pieces shared by the tab 6 sub-tabs
    ai_assist_view.py          AI tag completion (requests, adding and removing tags, session state)
    ai_assist_panels.py        AI tag completion panels (image list, chat, candidates and tags)
    settings_view.py           Tab 7 (settings) as a whole
    sort_settings_view.py      Tab 7 "Tag sorting & auto-delete" (including the weight removal switch and the exclusions from weight-removal errors)
    dictionary_settings_view.py Tab 7 "Dictionaries" (the autocomplete dictionary; choosing, creating and merging the JSON dictionary; strict mode, category order, user custom dictionary)
    ai_assist_settings.py      Tab 7 "AI tag completion"
    translation_settings.py    Tab 7 "Tag translations" (automatic translation settings and usage)
  widgets/               Thumbnail grid, dictionary editor, candidate panel, autocomplete fields, tag list editor (tag_list_editor.py), shared category-order list handling (category_order_list.py, used by tab 3 and the dictionary settings), version, copyright and license (about_dialog.py), translation cells and running automatic translation (translation_ui.py)
  workers.py             Shared background-task helpers (FunctionWorker / start_worker / finished_thread_is_current)
  thumbnails.py          Thumbnail loading (scaled while decoding with QImageReader) and shared caches; the loader that reads the grid's images in parallel on other threads (ThumbnailLoader)
  style.py               Theme, label styles and tag list font size (check box marks are the SVGs in icons/)
tools/                   Dictionary build scripts (fetching from Danbooru, generating dictionaries), translation file update (update_locales.py), UI timing (bench_ui.py) and more, building the exe (build_exe.py, with `requirements-build.txt`), collecting the bundled license texts (collect_licenses.py; the GNU texts are in licenses/)
tests/                   unittest
```

**Conventions:**
- Keep `core/` free of Qt dependencies.
- **Views are refreshed through notifications** (`ui/dataset_events.py`).
  - After changing data, announce the kind of change, for example `events.notify(Change.TAGS, source=view)`. The kinds are `TAGS` (tags changed), `LOADED` (load or restore), `SAVED` (saved) and `DICTIONARY` (dictionary or category settings changed).
  - Each tab updates itself in `apply_dataset_change(change)`. MainWindow never calls a tab's refresh methods directly.
  - The visible tab gets the change immediately; a hidden tab gets all pending changes once, when it is shown.
  - A new tab implements `apply_dataset_change` and is registered with `events.register()`.
- Run heavy work on a background thread with `start_worker`.
  - Connect worker signals to **bound methods** of a QObject. A lambda or plain function connected there runs on the worker thread.
  - In a thread-finished cleanup (`on_thread_finished`), clear references only when `finished_thread_is_current()` is true. The previous task's cleanup can arrive after the next task has started.
  - While any task started with `start_worker` is running, Python's automatic garbage collection (GC) is paused; when all of them have ended, it is resumed and run on the GUI thread (v0.14.3). Only the young generations are collected then (`gc.collect(1)`, because a full collection stalls the UI; v0.15). GC running on a background thread can touch widgets that the GUI thread is deleting and crash the app. Start background work with `start_worker`, not with `QThread` or `threading` directly.
  - When run as the app, long-lived objects are excluded from GC with `gc.freeze()` after a dataset is loaded (`ui/gc_tuning.py`; they are returned and collected before the next load; not done in tests; v0.15).
- Give widget styles a selector, such as `setStyleSheet("QLabel { color: ... }")`. A style without one, such as `setStyleSheet("color: ...")`, also applies to the tooltips of that widget and its children and overrides the `QToolTip` rule in `ui/style.py` (dark text on white), making them unreadable (checked by `tests/test_tooltip_colors.py`).

### Translation files (`locales/`) and adding a language

- UI text goes through `tr()` in `core/i18n.py`. The current Japanese is the source text, and translations are looked up in the `messages` of `locales/<lang>.json` (source → translation).
  ```json
  {"language": "en", "name": "English", "messages": {"情報": "Information", "{count} 件": "{count} items"}}
  ```
- `locales/ja.json` lists the source texts (each value equals its key). `python tools/update_locales.py` rebuilds it from the code and adds missing entries, empty, to the other languages. `--check` reports untranslated texts and mismatched placeholders.
- **Adding a language:**
  1. Copy `locales/ja.json` to `locales/<code>.json` (for example `fr.json`; a two-letter ISO 639-1 code).
  2. Set `language` to the code and `name` to the language's own name (for example `Français`). The settings list shows `name`.
  3. Translate the values of `messages`. Keep placeholders such as `{count}` as they are. In menus, tabs and buttons, write `&&` for a literal `&` (a single `&` marks a shortcut key).
  4. Check with `python tools/update_locales.py --check` and the tests (`tests/test_i18n.py`).
  5. Restart the app and choose the new language on the settings tab. If PySide6 ships `qtbase_<code>.qm`, the standard buttons switch too.
- Entries left empty are shown in Japanese.

### Dictionary tools (`tools/`)

Run them from the repository root. They normalize tags with the app's own `core/tag_dictionary.normalize_tag` (each script loads core itself, so no extra setup is needed).

```bash
# Download popular tags from Danbooru (needs an internet connection)
python tools/fetch_danbooru_tags.py --output output/danbooru_tags.json
# Build a candidate dictionary by mapping those tags onto a base dictionary's categories
python tools/build_seed_dictionary.py --input output/danbooru_tags.json --output output/seed_dictionary.json
# Build an ordered dictionary from Danbooru tag-group wiki pages (needs an internet connection)
python tools/build_wiki_tag_dictionary.py --output output/tag_dictionary_wiki.json
```

- Every script lists its arguments with `--help`. `--dry-run` prints the result without writing files.
- `python -m tools.build_seed_dictionary ...` also works.
- Generated dictionaries are for review and do not change the app's settings. To use one, select it under "JSON dictionary in use" or bring it in with "Merge updates from another JSON...".

---

## 10. Tests

```bash
python -m unittest discover -s tests -t .
```

- UI tests are skipped when PySide6 is not installed.
- AI tests are skipped when pydantic or rapidfuzz is not installed.
- To run without a display, set `QT_QPA_PLATFORM=offscreen`.
- With all dependencies installed, 867 tests run (2 of them are skipped without the developer's local notes).
- The AI tests use a fake LLM. They never connect to a real API.

---

## 11. Known limitations and open issues

These are tracked in GitHub Issues.

| Issue | Topic |
|---|---|
| #8 | Verify AI tag completion against the real Gemini and OpenAI-compatible APIs |
| #12 | Support starting on Linux (setup.sh / start.sh, required system packages) |
| #13 | Findings of the code review of 2026-11-13 |

**Other limitations:**
- Changes made in an external editor are not detected automatically. Use "Reload from disk".
- If a save fails partway, the files already written stay written. To undo them, restore from the backup.
