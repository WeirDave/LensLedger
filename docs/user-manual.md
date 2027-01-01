# LensLedger User Manual

LensLedger is a local-first photo and video indexing tool for Windows. It builds a private, searchable inventory of your photo collection without moving, renaming, uploading, or changing your files. Names, tags, subjects and ratings added afterwards are saved into the photos, unless **Write changes to photos automatically** is turned off in Settings. Everything runs on your computer — nothing is sent to the cloud.

---

## Table of Contents

1. [Getting Started](#getting-started)
2. [Library Management](#library-management)
3. [Scanning Your Photos](#scanning-your-photos)
4. [Searching and Browsing](#searching-and-browsing)
5. [Viewing and Editing Photo Metadata](#viewing-and-editing-photo-metadata)
6. [People and Faces](#people-and-faces)
7. [Photo Map](#photo-map)
8. [Auto-import Photos](#auto-import-photos)
9. [Publishing Metadata](#publishing-metadata)
10. [Review Bin (Trash)](#review-bin-trash)
11. [Batch Editing](#batch-editing)
12. [Database and Backups](#database-and-backups)
13. [Settings](#settings)
14. [Stopping a Scan](#stopping-a-scan)
15. [Keyboard and Mouse Shortcuts](#keyboard-and-mouse-shortcuts)
16. [Supported File Formats](#supported-file-formats)
17. [Advanced Configuration](#advanced-configuration)

---

## Getting Started

When you first launch LensLedger, the setup page walks you through creating your first library.

### Step 1: Choose a photo folder

Select the folder that contains your photos. LensLedger shows suggested locations (Pictures, Dropbox Photos, Camera Uploads, OneDrive, removable drives) or you can click **Browse** to pick any folder.

### How libraries work

A **library = one root folder**. Everything inside that folder (all subfolders, any depth) belongs to the library. Each library has its own separate database — there is no shared master database.

- Add more subfolders, reorganize within the root — the next scan picks up the changes automatically.
- Files outside the root folder are not tracked. If you move a photo out, the next scan marks it as removed.
- You can have multiple libraries and switch between them from **Settings**.

### Step 2: Where the database is stored

By default, the database is stored in a hidden `.LensLedger` folder inside your photo library (e.g. `Photos\.LensLedger\LensLedger-Photos.sqlite3`). This means the index travels with your photos — copy the folder to another drive and everything comes with it.

You can also choose to store the database in the application data folder (`%LOCALAPPDATA%\LensLedger\Libraries\`) if you prefer to keep the photo folder completely clean.

### Step 3: Build your library

Click **Build my library** to start an initial scan. LensLedger discovers all photos and videos, records their locations, types, dates, and any embedded metadata (EXIF, IPTC, XMP). Cloud-only files (e.g. Dropbox Smart Sync placeholders) are counted without forcing a download.

The scan can be paused and resumed at any time.

### Step 4: Optional text scanning

After the initial scan completes, LensLedger offers to scan your photos for visible text (signs, screenshots, receipts) using local OCR. This runs in the background and can be started later from the **Scan your photos** page.

### Step 5: Open your library

Click **Open my library** to enter the main photo browser.

---

## Library Management

LensLedger supports multiple libraries. You can switch between them, add new ones, and relocate existing ones. All library management happens on the **Settings** page.

### Adding a library

Go to **Settings** and click **Add library**. Browse to the folder, then choose where to store the database. By default, the database goes in a hidden `.LensLedger` folder inside your photo library. The library is registered without starting a scan immediately, so you can add libraries even while another scan is running. Switch to it and scan when ready.

### Switching libraries

In **Settings**, click **Switch** next to any library in the list. Your current library remains in the list and its index is preserved.

### Relocating a library

If you moved your photos from one location to another (for example, from a USB drive to your hard drive), click **Relocate** next to the library in **Settings**. Browse to the new folder location. LensLedger updates all file paths in the database so your existing tags, people, OCR results, and scan data carry over. This works for a database kept inside the library folder, which moves with it, as well as one kept in the application data folder. A library folder that was only renamed also finds the database inside it when opened. Your photos must already be at the new location before you relocate.

### Removing a library

Click **Remove** to take a library out of the list. This does not delete any photos or the database — it only removes the entry from the library list. You cannot remove the currently active library.

---

## Scanning Your Photos

The **Scan your photos** page is the dashboard for all scanning operations. Each scan runs in the background and can be paused and resumed.

### Run all scans

Runs the scans below back to back — photo locations, then OCR, then meaning search, photo tagging and face detection (if set up) — so you don't have to start each one manually.

Photo tagging gives each photo up to five labels for what it shows, such as deer, bridge or birthday cake, chosen from a built-in list of about 500 subjects, scenes and activities. Only labels that stand out for that photo are kept. The labels appear as **Auto tags** in the photo's details and are written into the photo by **Write outstanding tags**. On the **Publish photos** page, **Classify photos** tags photos that have no automatic tags yet, and **Re-tag all photos** replaces every photo's automatic tags. **Stop**, beside them, ends either one.

### Photo locations (GPS)

An incremental library scan that discovers new and changed files and extracts embedded GPS coordinates. These coordinates power the **Photo map**. Safe to run any time — it picks up any new or changed files.

### Local text recognition (OCR)

Reads visible text in your photos — signs, screenshots, receipts, documents — and makes it searchable. It uses the built-in Windows OCR engine, so it is only available on Windows; on macOS and Linux the section says so, and **Run all scans** and folder watching skip it. You can configure:

- **Only since** date filter — skip photos taken before a specific date, useful for scanning only recent additions
- **Read photos again that have already been read** — normally a run only picks up photos never read before. Tick this to read everything again, which is what you want after changing something about how text is read. It asks for confirmation first, because on a large library it takes a while.

### Meaning search (optional)

Uses a local AI vision model (CLIP) to let you search photos by natural language descriptions like "a birthday cake" or "sunset over water." This is optional because the model software is a separate download (400 MB to 1.8 GB depending on the model chosen).

To set up meaning search, go to **Settings > Meaning search model** and click **Set up meaning search**. Three models are available:

| Model | Size | Quality |
|-------|------|---------|
| ViT-B-32 | ~400 MB | Good general quality, fast |
| ViT-B-16 | ~600 MB | Better quality, slower |
| ViT-L-14 | ~1.8 GB | High quality, significantly slower |

Changing the model re-indexes your photos on the next meaning search run.

**Searching for how someone looks.** Choose **Meaning (AI)** under the search box, open **Filters**, select the person under **People (all of them)** and describe what to find, such as "beard", "bald head" or "wearing glasses". Photos are then ranked by how well that person's face matches the description as well as by the whole picture, so a small detail still counts in a wide shot. Faces are prepared for this automatically after face detection, and at the end of a meaning search run, once meaning search is set up. The person needs confirmed photos (see People). Plain descriptions such as "bald head" work best; the model matches the overall look, not exact detail. Without a person selected, the search matches the whole photo only.

Three buttons start a meaning-search run, and they do different things:

- **Build / resume meaning index** — the everyday one. Indexes photos that have never been indexed.
- **Fill in missing** — indexes every photo that has no meaning data at all, *including photos an earlier run could not read*. An ordinary run skips those permanently, so this is the one to use if the **Missing** count is not zero.
- **Re-scan everything** — reads every photo again from scratch, including ones already indexed. Asks for confirmation first.

The counts above the buttons show **Indexed**, **Remaining**, **Missing** (photos with no meaning data at all — click it to list them), **This pass**, and **Errors**.

#### Using your NVIDIA graphics card

Meaning search runs many times faster on an NVIDIA graphics card than on the processor. LensLedger looks for a card when meaning search is set up and, if it finds one, downloads the version of PyTorch that can use it (about 2.5 GB) in place of the processor-only version. Nothing needs configuring.

The status line under **Meaning search** on the **Scan your photos** page, and the activity log, say which is in use. "Using your graphics card (...)" means the card is working. "Using the processor, not your graphics card" means a card was found but the installed PyTorch cannot use it, which happens when meaning search was set up before LensLedger looked for a card. In that case a **Use my graphics card** button appears beside **Pause**. It restarts LensLedger, downloads the graphics-card version while the terminal window shows progress, and opens again when it is done. Photos already indexed stay indexed.

Face detection works the same way. Its status line under **Face detection** says whether it is using the card, and a **Use my graphics card** button appears there when a card was found but face detection is still on the processor. The button restarts LensLedger and switches face detection to the graphics-card version of its runtime (a few hundred MB, more when PyTorch is not set up for your card). Faces already found stay as they are.

Graphics-card support is set up automatically on Windows with an NVIDIA card and a current driver; face detection needs a driver that supports CUDA 13 or newer. If the driver is too old, the status line says so and suggests updating it. Other computers use the processor, and macOS and Linux already use the card where PyTorch supports it.

### Face detection (optional)

Finds faces in your photos so they can be identified under **Tag faces**. This is optional and a separate download (~500 MB) because the face-detection model's license does not allow LensLedger to bundle it.

To set up face detection, go to **Scan your photos** and click **Set up face detection in Settings**.

Two buttons start a face-detection run on **Scan your photos**:

- **Scan for faces** — the everyday one. Looks at photos that have not been scanned before, and tries again any that failed last time.
- **Re-scan everything** — looks at every photo again, including ones already scanned. Asks for confirmation first. Faces already found, and the names given to them, are kept; only faces missed before are added.

### Backups

Click **Create verified database backup** to make a verified copy of your database with an integrity check.

#### Photo safety copies

Before LensLedger writes tags into a photo it keeps a complete copy of the original, so the write can be undone. These build up as you publish, and they are the same size as the photos themselves — writing tags across a whole library means a second copy of that library on the same disk.

This section shows how many copies exist, how much space they use, and how much room is left. Two buttons manage them:

- **Clear copies past the limit** — applies the age and size limits from Settings now, rather than waiting for the next write.
- **Clear all safety copies** — removes every copy. Your photos are not touched, but writes already made can no longer be undone.

If LensLedger was stopped in the middle of writing to a photo, the photos affected are listed here by name, saying whether the original can still be put back.

---

## Searching and Browsing

The home page is the main photo browser with a search toolbar and scrollable filmstrip.

### Search scopes

The buttons under the search box choose what to search: **Everything**, **Photo contents**, **Folder & event** and **Meaning (AI)**. **Special views**, beside them, opens **People**, **Exact duplicates**, **Similar photos** and **Needs tags**.

- **Everything** (default) — searches all of the below combined, and the date a photo was taken. A month ("June"), a year ("2025"), a month and year ("June 2025", "2025-06") or a day ("4th of July") finds photos taken then, along with any photo whose text holds those words, and can be combined with other words ("picnic June 2025"). A month that is also someone's name finds that person unless a day or year is given with it. A word of three or more characters that no photo holds whole is matched as the beginning of a word, so "pic" finds "picnic".
- **Photo contents** — matches subjects, tags (including automatic tags), people, and OCR text
- **Folder & event** — matches folder-derived tags
- **People** — browse and filter by recognized people (shows a card grid)
- **Meaning (AI)** — semantic search with natural language queries (requires meaning search setup)
- **Exact duplicates** — photos stored more than once, byte for byte. Each set of copies sits together in the filmstrip, with the likely original first (names marked as a copy, such as `IMG_0001 (copy).jpg`, go last). A bar separates one set from the next, and each photo is labelled with its place in its set, such as "1 of 2", and shows its folder and file size. Type part of a folder or file name to narrow the sets. Ctrl+click the extra copies and choose **Trash selected** to move them to the review bin, or choose **Keep best copies** at the top of the page: it turns gray every copy it would move and shows how many there are and how much space they use. Look through them, then choose **Move** to go ahead or **Cancel** to leave everything where it is. The photo listed first in each set stays, and the moved copies go to the review bin, where each can be put back. Ratings, tags, subjects, notes and confirmed people on the other copies, and the tags their folders gave them, are copied onto the photo that stays. The sets are remembered between visits and only recalculated when the library changes. Also reachable from the menu as **Duplicate photos**.
- **Similar photos** — photos that look alike without being the same file: a resized, recompressed or lightly edited copy, or a burst of near-identical shots. Sets are shown like exact duplicates, with the largest file first. Matching compares the pattern of light and dark in each picture, so a colour and a black-and-white version of the same shot also match, and so can two plain pictures with the same layout. Look through each set before trashing anything; similar is not identical. Videos and RAW files are not compared. A library indexed by an earlier version is fingerprinted on its next scan, which takes a while the first time.
- **Needs tags** — photos that have no tags yet, newest first. Text typed in the search field narrows the list by file or folder name. Folder-derived and hidden tags do not count as tags. The **N need tags** button in the header (for example "11 need tags") opens the same list; it is hidden when every photo has tags.

### Strong matches in Meaning (AI) search

A **Meaning (AI)** search lists only the photos that match the description strongly. **Show the rest**, at the end of the results, adds every other photo, closest first. When nothing matches strongly, the page says so and offers the same button. A new search starts with the strong matches again.

The model decides what counts as strong. A small or partly hidden subject can be left behind the button, and a wrong photo can appear above it. Broad words such as "outdoors" or "night" often have few strong matches.

### Sorting

- **Best match** — relevance ranking (available when searching with "Everything" scope)
- **Newest first** — by capture date, newest on the left
- **Oldest first** — by capture date, oldest on the left
- **Filename A–Z** — alphabetical by filename

### Year

The **Year** menu beside Sort lists every year that has photos, newest first, with the number of photos in each (for example "2019 (1,204)"). Choosing a year shows only that year's photos in the grid; **All years** shows everything again. It sets the **Taken from** and **Taken until** range to 1 January – 31 December of that year, replaces a single **Date** that was chosen, and keeps the search, Sort and other filters. The counts cover the whole library, not only the current search. The menu is not shown on the People page.

### Rating filter

Use the **Rating** menu under **Filters** to show only photos with at least one to five stars, or **★★★★★ only**. It combines with search, the other filters and Meaning search.

### Filters

Choose **Filters** beside the search box to narrow any search further. Every filter combines with the others and with every search scope, including Meaning search, Exact duplicates and Needs tags:

- **Taken from** and **Taken until** — a range of dates, typed as `YYYY-MM-DD`. Either can be left empty. The single date picker still shows one day.
- **People (all of them)** — select one or more people; only photos in which every one of them is confirmed are shown. Hold Ctrl to select several.
- **Type** — photos, videos or RAW files.
- **Shape** — landscape, portrait or square, judged from the picture's size after any rotation the camera recorded.
- **Location** — photos that have a GPS location, or that have none.
- **Camera** — part of the camera make or model, such as `Canon` or `iPhone 14`.
- **Folder contains** — part of a folder name.

Camera, shape and size come from the photos themselves. A library indexed by an earlier version reads them on its next scan, which takes a little while the first time; videos and RAW files have no camera or shape and are left out when those filters are used. Each active filter appears as a button under the toolbar; choose it to remove that filter.

### Collections

A collection remembers a search and its filters under a name. Set up a search, then choose **Save as collection…** under the toolbar (or **Collections** in the toolbar), type a name and choose **Save current search**. Choose **Collections** at any time to open a saved one or delete it. A collection stores the search, not the photos, so photos added later that match it appear in it. Saving under a name that is already used replaces that collection. Each library keeps its own collections, up to 100.

### Date filtering

Click the date filter button to open a calendar picker. Select a specific date to show only photos from that day. Use the **Previous day** / **Next day** buttons to navigate between days with photos.

A photo's date is the date it was taken, read from the camera's EXIF data. When a photo has none, LensLedger uses a date in the file or folder name — `2024-07-04 Party`, `IMG_20240704_120000.jpg`, `PXL_20240704_…` — and, failing that, the date the file was last saved by an editor.

Videos and camera RAW files are dated the same way, from the date recorded inside the file, then a date in the name. MP4, MOV, M4V and 3GP videos use the day they were shot (an iPhone records the local day; other cameras record the UTC day, which can be the next day for a late-evening video, so a date in the file name is preferred over it). RAW files covered are DNG, CR2, CR3, NEF, ARW, ORF, RW2 and RAF; AVI, WMV, MPG and MKV videos are dated from their names only. Libraries indexed by an earlier version pick up the EXIF dates on their next scan.

### Filmstrip

The filmstrip at the bottom shows photo thumbnails. Scroll horizontally or drag to browse. More photos load automatically as you scroll. Click a thumbnail to view the full photo above.

---

## Viewing and Editing Photo Metadata

Click a photo in the filmstrip to see it in the main viewer area. The sidebar on the right shows editable metadata.

Each heading in the sidebar (**Primary subject**, **Photo tags**, **People in this photo**, **Event / folder tags**, **Hidden tags**) collapses and expands its section. A collapsed section shows how many items it holds, and LensLedger remembers which sections you left open. A short line under each heading explains what the section is for. **Preview & publish** and **Restore last publish** stay in a bar at the bottom of the sidebar, so they are always in view. On a phone, the **Details** button opens the sidebar and the **Close details** bar at its top closes it.

### Star ratings

Rate the photo from one to five stars with the stars under its file name, or press **1**–**5**. Press **0**, or the same number again, to clear the rating. With several photos selected, the number keys and the **Rate selected…** menu in the batch bar rate all of them at once. Rated photos show their stars on the filmstrip.

Ratings are kept in LensLedger and shared with your photo files as an XMP star rating (`XMP:Rating`), the one Lightroom and most other programs use.

- **Scanning reads them.** A rating already in a JPEG, HEIC, PNG, WebP or TIFF file shows up here for a photo you have not rated. Your first scan after updating reads every photo once. Ratings in RAW and video files, and in separate `.xmp` sidecar files, are not read.
- **They are written for you.** Your ratings go into the files, and into the `.xmp` sidecar if you use one, shortly after you set them, or when you click **Write outstanding tags** if automatic writing is off. A photo you have not rated is never given a rating, and a rating another program put in its file is left alone.
- **If the two differ, the one that changed since LensLedger last looked at the file wins.** Re-rate a photo in Lightroom and the new rating appears here on the next scan. Rate it here and the next write puts it in the file. If both changed, yours wins.
- **Clearing is yours.** A rating you clear here is also taken out of the file and stays cleared, and a rating that disappears from a file (a program that strips metadata, say) never clears yours. Lightroom's *rejected* flag is not read.

### Primary subject

A short phrase describing the main thing in the photo (e.g. "Golden Gate Bridge at sunset"). Stored as the IPTC/XMP Title and Headline when published.

### Photo tags

Comma-separated searchable tags for other visible things in the photo (e.g. "bridge, fog, bay, cars"). Type them in the box under **Photo tags** and click **Add tags**. Stored as IPTC/XMP Keywords when published.

### People in this photo

Shows confirmed people and face-recognition suggestions. You can:

- Accept or reject suggested people
- Manually add a person using the person picker (with autocomplete)
- Click a person's name to see all their photos

### Event / folder tags

Reusable tags applied to every photo in the same folder (e.g. "Christmas 2025", "Beach vacation"). To add one, type it in the box under **Event / folder tags** and click **Add to folder**. The × on a folder tag asks whether to remove it from **Only this photo** or from **Every photo in this folder**. A tag removed from the folder stays removed, even if the folder's name suggests it. To change a tag, remove it and add the new wording. Useful for providing shared context.

### Capture details

Expandable section showing read-only embedded EXIF, IPTC, and XMP metadata. If the photo has GPS coordinates, links are provided to view the location on the Photo map or OpenStreetMap.

### Hidden tags

You can hide specific tags for individual photos (e.g. if an auto-generated tag is wrong). Hidden tags can be restored.

### Zooming

- Scroll the mouse wheel on the main image to zoom in/out (up to 20x)
- Triple-click the image to toggle 3x zoom
- Click and drag to pan while zoomed

---

## People and Faces

Go to **Tag faces** from the navigation menu. You don't need to name every face by hand — name a few, then let LensLedger find the rest.

The page shows a grid of unidentified face crops, diversity-sampled to show variety. For each face, you can:

- **Name it** — type a name (with autocomplete) to identify the person. After naming, LensLedger shows similar unidentified faces that likely match, so you can confirm them in one click.
- **Not a person** — mark false detections (statues, posters, etc.)
- **Unknown person** — mark as a real person you don't want to name yet

Click any face crop to see the full photo for context.

### Fixing a mistaken Unknown person or Not a person

Faces marked **Unknown person** or **Not a person** leave the People page. To find them again, open **Set-aside faces** from the navigation menu, or click **Set-aside faces** at the top of the People page. The **Unknown person** and **Not a person** tabs list the faces marked each way, most recent first. For a face listed there you can:

- **Name it** — type a name in **Who is this?**. The mark is removed and the face is tagged with that person.
- **Put back for review** — remove the mark so the face appears on the People page again.

**Select** at the top of the page turns on selection, so several faces can be assigned to one person or put back for review together.

### When to stop

Match group headers show progress toward automatic confirmation:

- **"5/10 confirmed — keep going"** — keep naming to build up the system's knowledge
- **"ready to confirm all"** — 10+ confirmed with 100% accuracy; **Confirm all remaining** can confirm the other close matches in one step, and asks first
- **"87% accuracy — review more to improve"** — accuracy below 100%, keep reviewing

When a person reaches 10 confirmed faces with 100% accuracy, a **Confirm all remaining** button appears. It confirms the remaining close matches at once, after asking, because those faces are not shown. Otherwise no face match is confirmed until you have seen it.

### Managing people

From the People search scope on the home page:

- **Edit name** — change a person's primary name. The rename propagates to all confirmed photos' JPEG metadata.
- **Aliases** — add alternate names (nicknames, maiden names) that also match in search.
- **Restored automatically** — after every scan, LensLedger links photos to the people whose names are saved in the photo files but whose link in LensLedger is missing, for example after photos were renamed or moved. A person removed from a photo, a rejected match and photos in the Review Bin are left alone.
- **Merge** — combine duplicate person records. Aliases are preserved, and JPEG metadata is updated.

---

## Photo Map

The **Photo map** page shows an interactive world map with markers at every GPS-tagged photo location.

- **Scroll** to zoom in and out
- **Drag** to pan
- **Click a cluster marker** to zoom into that area
- **Click a single marker** to look through every photo taken at that place, oldest first. The arrow buttons, or the left and right arrow keys, step through them, and each one shows its date and coordinates.

From the photo window, you can:

- Open the photo on screen in the viewer
- Choose **View all photos here** to list just the photos at that marker. The **Place on the map** button under the toolbar removes that limit.
- Open the location in OpenStreetMap

GPS coordinates are extracted during the Photo locations scan. They are read from embedded EXIF data and never written back.

---

## Auto-import Photos

The **Auto-import photos** page sets up an automatic pipeline for sorting new photos from a camera upload folder into your collection.

### How it works

1. Set a **source folder** (e.g. `C:\Users\you\Dropbox\Camera Uploads`)
2. Set a **destination folder** (e.g. `C:\Users\you\Pictures\Sorted`)
3. Configure a **date sorting template** using placeholders:
   - `{year}` — four-digit year (e.g. 2026)
   - `{month}` — two-digit month (01–12)
   - `{day}` — two-digit day (01–31)
   - `{hour}` — two-digit hour (00–23)
   - `{minute}` — two-digit minute (00–59)
4. The default template `{year}/{year}_{month}_{day}` creates folders like `2026/2026_08_28`

### Override rules

You can add rules that route specific files to different destinations based on filename matching. For example, photos with "Screenshot" in the name could go to a Screenshots folder instead of the date-sorted structure. Rules are checked in order; the first match wins.

### Controls

- **Enable/disable toggle** — when enabled, the pipeline checks at the configured interval
- **Check interval** — how often to check for new photos (5 minutes to 24 hours, default: 10 minutes)
- **Run now** — trigger an immediate pipeline run
- **Activity log** — shows every file processed, with duplicates and errors

A photo or video that is already in your library, byte for byte, is not moved. It stays in the source folder and the activity log shows it once as a skipped duplicate. The date used for the destination folder is the photo's capture time; for a video or camera RAW file it is the date stored inside the file, and the file's modified time is used only when no date can be found. After a file is first seen, LensLedger waits a few seconds once for the whole batch to confirm that uploads have finished.

Whenever auto-import moves new photos into your library — on its timer or from **Run now**, and whether or not folder watching is switched on — LensLedger scans them a few seconds later, in the same order as **Run all scans**: photo locations, then text recognition, meaning search, photo tagging and face detection where they are set up. If another scan is already running at that moment, the new photos are picked up on the next scheduled check, or, with folder watching off, the scan is tried again every five minutes until it can run.

---

## Publishing Metadata

Publishing writes your subjects, people, tags, and descriptions back into the photo file's embedded metadata (IPTC/XMP). JPEG, HEIC/HEIF, PNG, WebP and TIFF files are publishable.

### How to publish

1. Open a photo and fill in the metadata you want to save
2. Click **Preview & publish** in the sidebar
3. Review the before/after comparison showing exactly what will change
4. Click **Publish** to write the metadata

The title comes from the photo's subject and the caption from the **Description** box. A photo with no subject keeps a title that a camera or another program put in it. The current description is shown above the **Description** box. **Edit** copies it into the box to change it, and its × removes it after a confirmation. A caption from another program that is not shown there stays unless a description is saved in its place.

Text typed in the **Description** box is saved when you click outside the box. With automatic writing on, it is then written into the photo like a tag, replacing the description the photo had. With it off, the description stays in LensLedger until **Preview & publish** or **Write outstanding tags** writes it. A saved description is found by search. An empty box leaves the description as it is. Text that has not been saved, for example after the page was closed while still typing, is kept by the browser, and a note under the box says so.

### Automatic writing

With **Write changes to photos automatically** on under **Settings > Metadata publishing**, which it is unless you turn it off, a change you make is written into the photo a few seconds after the last change to it: naming a face, adding or confirming a person, People review and its undo, renaming or merging people, adding, hiding or showing a tag, the subject, the description, star ratings, and keeping the best of a set of duplicates. Labels from photo tagging, text found in pictures and folder tags picked up by a scan wait for **Write outstanding tags**, as do changes made while the setting was off or before it existed.

- Changes are saved at once and photos are written one at a time in the background, so naming many faces does not hold up the page. Anything still waiting is written the next time LensLedger runs.
- Writing waits while the photo folder is being scanned and while **Write outstanding tags** is running. It carries on during text recognition, meaning search and face detection.
- A photo that another program has open is tried again after 30 seconds, 2 minutes and 10 minutes.
- A photo that could not be written is counted in a **not written** badge in the top bar and listed on the **Publish photos** page with the reason. **Write outstanding tags** tries it again.
- Each write rewrites the photo file, so a library kept in a cloud folder uploads that photo again. Sidecar files are small and leave the photo untouched.
- **Undo** in People review writes the corrected names. A name the write took out of the photo is put back.

### Write outstanding tags

The **Publish photos** page has one **Write outstanding tags** button. It writes everything LensLedger holds — auto-classified tags, typed tags, confirmed people, the subject, the description or any text found in the picture, and star ratings — into every photo that has changed since it was last written. People who have been named but not yet written are listed under **Names waiting to be written**, and their photos are written first.

The button first checks which photos need writing. The check works from LensLedger's database without opening the photos, and **Stop checking** ends it. LensLedger then shows how many photos need writing and how many are already up to date, and writes nothing until the run is confirmed. If there is not enough room for the safety copies it says how short it is. The run shows progress and can be stopped with **Stop writing**; it stops between photos, so nothing is ever left half-written. A photo changed by another program since the last scan is read again before it is written, so tags added there are kept.

A caption or title that a camera or another program put in a photo is not erased. Text found in a picture is written as the caption only when the photo has no other caption and no description was saved or removed in LensLedger. A description or subject typed in LensLedger replaces the caption or title.

Each photo is copied before it is written and checked afterwards, and the copy is removed once the photo passes, so only one copy takes up room at a time. A copy is kept when a write fails or some tags cannot be confirmed in the file. To keep every copy, turn on **Keep safety copies after writing tags** under **Settings > Metadata publishing**.

Anything a particular file cannot carry is listed underneath with the reason, with a **Repair** button beside a damaged JPEG that can be repaired. A JPEG too damaged to rewrite gets a sidecar file instead and is named as having done so. A photo whose file type is set to get neither embedded tags nor a sidecar is listed as skipped.

### Garbled keywords

LensLedger versions before 1.57.1 could add garbled copies of accented names and keywords to photos, such as `ZoÃ« Quill` beside `Zoë Quill`, with further copies on later writes. When the database lists a photo that may hold one, the **Publish photos** page shows a **Garbled keywords** card.

1. Click **Check photos**. LensLedger reads those photos and lists each keyword it can remove beside the one that stays. Nothing is written.
2. Click **Remove garbled keywords** and confirm. Only the listed keywords are removed. **Stop** ends after the current photo.

- A keyword counts as garbled only when it is an exact garbled copy of another keyword or person name in the same photo. A garbled keyword whose original is not in the photo is left, and so is one that differs in capital letters or spelling, or that an older version cut short.
- Only the keyword fields change. Captions, titles, ratings, the list of people in the photo, and tags typed in LensLedger are not touched.
- A garbled keyword that is also a tag or person in LensLedger, or one of the photo's listed people, is left and named under **left in place**, because the next write would put it back.
- Each photo is copied first and checked afterwards. If the picture or anything other than the listed keywords has changed, the copy is put back and the photo is reported.
- These copies are kept within the safety copy limits in Settings, whether or not **Keep safety copies after writing tags** is on. **Restore last publish** on the photo's page puts a photo back until LensLedger next writes to it.
- The list comes from the database, so run a scan first if other programs have changed photos. Missing and online-only photos are listed as skipped.
- Removing waits while the photo folder is being scanned and while **Write outstanding tags** is running.

### Activity log

Below the buttons, the **Publish photos** page has an **Activity log** window that shows what LensLedger is doing as it happens — the same lines the terminal window prints. Starting **Classify photos** or **Write outstanding tags** shows each step, each photo it could not handle, and how the run ended. **Copy** copies the lines and **Clear** empties the window; neither affects the log file. The lines include real photo paths, so remove them before sharing a copy or a screenshot.

### Sidecar files

**Settings > Metadata publishing** chooses where metadata goes:

- **Embed tags in photo files** (on by default) writes inside JPEG, HEIC/HEIF, PNG, WebP and TIFF files themselves.
- **Sidecar (.xmp) files for** has a checkbox per file type. Each ticked type gets a small `.xmp` companion file next to the photo. By default only GIF and BMP are ticked, since they cannot carry embedded tags.

A sidecar carries exactly the same information and never modifies an original. To leave your photos untouched, turn off embedding and tick every file type.

Automatic writing and **Write outstanding tags** follow these choices. A photo whose file type is set to neither is not written, and **Write outstanding tags** lists it as skipped, with the reason.

When a file type's sidecar box is off, LensLedger's own sidecar for a photo of that type is moved to the safety copies the next time tags are embedded in that photo, and cleared with them. A sidecar written by another program, such as Lightroom, is never moved. Neither is one that another file with the same name in that folder also uses: `IMG_0001.jpg` and `IMG_0001.cr2` share `IMG_0001.xmp`.

Writing a sidecar follows the same rules. LensLedger never writes over an `.xmp` file another program created; the photo is listed under **photos could not carry everything** with the reason, and the file stays as it was. When pictures of the same name share one sidecar, the one that cannot carry tags itself (a RAW file, GIF or BMP) keeps its tags there; among equals, the first name alphabetically does. The others are listed the same way, and a JPEG that is embedded still has its tags written into the file. Sidecars are written to a temporary file and swapped in whole, so an interrupted write cannot leave a partial one.

### Safety features

- A **safety copy** of the whole photo is made before every write, and verified against the original before anything is changed
- After writing, LensLedger checks the picture itself is unchanged, and puts the original back automatically if it is not
- Photos stored online only are refused rather than half-written
- Click **Restore last publish** to put a photo back. This is offered only while the safety copy still exists; automatic writing and **Write outstanding tags** remove their copies after checking each photo unless they are set to be kept — once copies are cleared, either by you or by the limits in Settings, that write can no longer be undone
- If the photo has changed since LensLedger wrote it, **Restore last publish** asks first (**Restore anyway**) and saves the current version with the safety copies before replacing it. **Put back the originals** on **Scan your photos** saves the current version the same way

---

## Review Bin (Trash)

The review bin is a safe staging area for photos you want to remove. Photos are moved to a separate Review Bin folder — they are not permanently deleted.

### Moving photos to the review bin

- Click the trash icon on any photo
- Use batch selection (Ctrl+click or Shift+click thumbnails) and click **Trash selected**
- An **Undo** toast appears after trashing: 12 seconds for one photo, 30 seconds for a batch. **Undo** on a batch puts every photo back at once; any that cannot be put back (something now sits at its old location, or the file is gone) are named, and stay in **Trash & restore**.
- **Trash this photo**, **Trash selected** and the trash buttons on the People review pages first ask in a **Move to Trash?** panel with **Cancel** and **Move to Trash**. Pressing Escape or clicking outside the panel cancels. Every other confirmation in LensLedger (switching or removing a library, installing an update, merging people, deleting safety copies and similar) also appears as a panel inside the page rather than a browser dialog, so it still works when the browser has blocked the page's dialogs.

### Managing the review bin

Open the review bin from the hamburger menu (**Trash & restore**), available on every page, or by clicking the **Review Bin** count at the top of **Scan your photos**:

- **Restore** — move a photo back to its original location
- **Delete** — permanently remove a single photo
- **Empty trash** — permanently delete all items in the review bin

A restored photo returns to its place in the library, even if the library folder has since moved. A new file saved where a trashed photo used to be is listed as a separate photo, and the trashed one can be restored once that place is free. If LensLedger closes while photos are moving, the unfinished moves are undone at the next start or scan.

---

## Batch Editing

You can select multiple photos and apply changes to all of them at once.

### Selecting photos

- Click **Select**, beside **Special views** under the search box, then click photos to pick them. The button then reads **Done**, and ends it
- **Ctrl+click** (or Cmd+click) a thumbnail to toggle its selection
- **Shift+click** a thumbnail to select a range from the last clicked thumbnail

A batch bar appears at the bottom showing the selection count.

### Batch actions

- **Add tags** — add the same tags to all selected photos
- **Add person** — add one person to all selected photos, after a confirmation
- **Rate selected…** — give all selected photos the same star rating, or clear it
- **Trash** — move all selected photos to the review bin
- **Clear selection** — deselect all

---

## Database and Backups

### Database location

By default, each library's database is stored inside it, in a hidden `.LensLedger` folder. When adding a library, you can choose to store the database in `%LOCALAPPDATA%\LensLedger\Libraries\` instead.

### Verified backups

From **Scan your photos**, click **Create verified database backup**. This creates a SQLite online backup with an integrity check, stored in `%LOCALAPPDATA%\LensLedger\Database Backups\`.

LensLedger also makes copies by itself, in the same folder:

- once a day while it is running, and the first time a new version opens a library (the last 7 are kept)
- before a scan removes 20 or more photos that are no longer in the library, before **Import database**, and before a restore (the last 3 of each are kept)

If the database cannot be backed up before such a removal, the photos stay in the index.

### Restoring a backup

**Settings > Database > Backups** lists the copies for the library that is open, with the date, the number of photos and why each was made. **Restore** puts tags, people and scan results back to how they were in that copy. The current database is backed up first, photo files are not changed, and changes still waiting to be written into photos are dropped.

### Export and import

From **Settings > Database**:

- **Export database** — creates a portable ZIP containing the database, face data, and a manifest. Useful for backups or moving to a new machine.
- **Import database** — asks for confirmation, then restores from a previous export ZIP. File paths are automatically remapped to the current library location. The index being replaced is first saved to the `Database Backups` folder, and the import is refused while a scan or other job is running.

Your photos are not included in exports — only the LensLedger index is transferred.

---

## Settings

Access settings from the navigation menu or hamburger menu. Each change on this page is saved as soon as it is made.

### Photo libraries

Manage your library list: add, switch, relocate, or remove libraries. See [Library Management](#library-management).

### Scan preferences

| Setting | Range | Default | Description |
|---------|-------|---------|-------------|
| Meaning search batch | 1–128 | 16 | Images per CLIP encoding batch |

### Startup

| Setting | Default | Description |
|---------|---------|-------------|
| Open the launcher in a Windows Terminal tab | On | Start LensLedger in a tab of the Windows Terminal window already open. If the tab has not started after 15 seconds, it starts in the original window |
| Start LensLedger from a browser bookmark | On | Windows only. Drag the **LensLedger** link below this setting to the bookmarks toolbar, or make a bookmark with the address `lensledger:start`. See below |
| Keep pip and LensLedger's Python packages up to date | On | About once a week, at startup, update pip and the installed packages to the newest versions LensLedger supports |

The weekly update runs only when LensLedger is not already running, and a failed update is retried the next day. Packages that have a graphics-card version, such as PyTorch, are updated from the download site their installed version came from, so an NVIDIA build is never replaced by the slower processor one. Python itself is not updated.

The bookmark starts LensLedger, or opens its page if it is already running. The browser asks for permission the first time. The link belongs to the copy of LensLedger started most recently, so after moving LensLedger to another folder, start it once with **Start LensLedger.cmd**. Turning the setting off removes the link from Windows.

### Meaning search model

Choose the CLIP model for meaning search. See [Meaning search](#meaning-search-optional).

### Metadata publishing

| Setting | Default | Description |
|---------|---------|-------------|
| Write changes to photos automatically | On | Write each change into the photo a few seconds after it is made. Off leaves everything to **Write outstanding tags** |
| Embed tags in photo files | On | Write metadata inside JPEG, HEIC/HEIF, PNG, WebP and TIFF files |
| Sidecar (.xmp) files for | GIF and BMP | The file types that get an `.xmp` companion file beside each photo |
| Auto-classify photos after meaning search | On | Tag photos with what they show automatically once meaning search finishes (Run all scans, folder watching and Auto-import always tag photos) |
| Keep safety copies after writing tags | Off | Off removes each automatic or **Write outstanding tags** copy once the photo passes its check. On keeps the copies within the limits below |
| Keep photo safety copies for (days) | 30 | Copies older than this are cleared automatically. 0 keeps them forever |
| Total size limit for safety copies (GB) | 20 | When the copies exceed this, the oldest go first. 0 means no limit |

Once a safety copy is cleared, the write it protected can no longer be undone. Current usage is shown on the **Scan your photos** page.

### Folder watching

Automatically detect new and changed photos without manually running a scan.

| Setting | Range | Default | Description |
|---------|-------|---------|-------------|
| Enable watching | On/Off | On | Toggle automatic folder watching |
| Check interval | 5–1440 minutes | 5 | How often to check for new files |

Watching starts only once a library has been chosen; before then nothing is scanned.

After the photo location scan, each automatic check starts text recognition, meaning search or face detection only when photos are waiting for it. Videos do not count, and neither does a photo the scan has already failed on. A photo that text recognition or face detection could not read is tried again the next time that scan runs.

---

## Stopping a Scan

Every scan and the tag writer have a **Pause** or **Stop** button that stops the work at its next safe point, leaving what has already been done in place.

Pressing **Ctrl+C** in the LensLedger window does the same thing: it stops whatever is running and leaves LensLedger open. Press it again within five seconds to close LensLedger instead. With nothing running, Ctrl+C closes LensLedger straight away.

Ctrl+Break always closes LensLedger immediately, whatever is running.

---

## Keyboard and Mouse Shortcuts

| Action | Shortcut |
|--------|----------|
| Next / previous photo | Left / Right arrow keys |
| Rate the photo (or every selected photo) | 1 – 5 |
| Clear the rating | 0, or the same number again |
| Show the keyboard shortcuts | ? |
| Open photo in file explorer | Double-click the main image |
| Toggle 3x zoom | Triple-click the main image |
| Zoom in / out | Scroll wheel on the main image |
| Pan while zoomed | Click and drag |
| Select photo for batch editing | Ctrl+click (or Cmd+click) a thumbnail |
| Select a range of photos | Shift+click a thumbnail |
| Close any panel or dialog | Escape |

---

## Supported File Formats

| Format | Metadata | Faces | Viewable | Publishable |
|--------|----------|-------|----------|-------------|
| JPEG (.jpg, .jpeg) | Yes | Yes | Yes | Yes |
| PNG (.png) | Yes | Yes | Yes | Yes |
| WebP (.webp) | Yes | Yes | Yes | Yes |
| TIFF (.tif, .tiff) | Yes | Yes | Yes | Yes |
| GIF (.gif) | No | No | Yes | No |
| BMP (.bmp) | No | Yes | Yes | No |
| HEIC / HEIF | No | Yes | Yes * | Yes |
| RAW (.dng, .cr2, .cr3, .nef, .arw, .orf, .rw2, .raf) | No | No | No | No |
| Video (.mp4, .mov, .avi, .wmv, .mpg, .mpeg, .mkv) | No | No | No | No |

\* HEIC/HEIF files are converted to JPEG on the fly for viewing. RAW and video files are indexed and searchable but not viewable or face-scanned.

**Publishable** means LensLedger can write people names, tags, and subjects back into the file's embedded metadata.

---

## Advanced Configuration

### Data directory

All application data is stored at `%LOCALAPPDATA%\LensLedger` by default. This includes:

| Folder | Contents |
|--------|----------|
| `Libraries\` | Per-library SQLite databases |
| `Metadata Backups\` | Pre-publish safety backups |
| `Database Backups\` | Verified database backups |
| `Review Bin\` | Trashed photos |
| `Face Data\` | Face detection data |
| `Exports\` | Database export ZIPs |
| `library-state.json` | Library list and current library |
| `settings.json` | Application settings |

Override the data directory by setting the `LENSLEDGER_DATA_DIR` environment variable, or by passing `--data-dir` when starting LensLedger.

`Logs\` holds `LensLedger.log`, a record of everything LensLedger has done — what was started, how far it got, and which files it could not handle. It contains real folder names and photo paths from your computer, so edit it before sending it anywhere.

### Command-line options

| Option | Description |
|--------|-------------|
| `--version` | Print version and exit |
| `--port N` | Set the HTTP port (default: 5309) |
| `--root PATH` | Override the library root path |
| `--db PATH` | Override the database path |
| `--no-open` | Don't auto-open the browser on startup |
| `--data-dir PATH` | Keep settings, safety copies, logs and the library list in this folder instead of the usual one. Use it to try something out without touching your real library or its settings. |

### Updates

LensLedger checks for updates from GitHub automatically. When a new version is available, an update badge appears in the navigation menu. If you're running from a managed installation, updates can be downloaded and installed automatically. If you're running from source code, a banner appears when the on-disk code is newer than the running server, with a **Restart** button to load the new version.

**Start LensLedger.cmd** runs on the newest Python installed on the computer, and on every launch checks the packages listed in `requirements.txt` (Pillow, the image library LensLedger uses to read photos, and pillow-heif for HEIC photos). Any that is missing, too old or broken is installed or updated before LensLedger starts, so an update that needs a newer package needs nothing done by hand. If the Python found is older than 3.11, the launcher says so and stops. An installation whose packages are all current starts without contacting the network.
