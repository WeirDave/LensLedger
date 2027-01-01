# LensLedger changelog

LensLedger uses semantic versioning: `MAJOR.MINOR.PATCH`.

- **MAJOR** — incompatible database, metadata, or workflow changes
- **MINOR** — new backward-compatible features
- **PATCH** — corrections and small backward-compatible improvements

## 1.70.1 — 2027-01-01

- The manual page in LensLedger now says that LensLedger must be started once after its folder is moved before the browser bookmark works again, and that turning the setting off removes the link from Windows.

## 1.70.0 — 2027-01-01

- A browser bookmark can start LensLedger on Windows. Drag the **LensLedger** link under **Settings → Photo libraries → Start LensLedger from a browser bookmark** to the bookmarks toolbar, or make a bookmark with the address `lensledger:start`. If LensLedger is already running, the bookmark opens its page. The setting is on by default.

## 1.69.10 — 2026-12-28

- LensLedger started slowly on a computer with many Python packages, because every start read the file lists of all of them. It now reads only the packages it needs.
- The daily copy of the database is made after LensLedger opens instead of before. The first start of a new version still makes its copy first.
- The check at startup for photo writes that did not finish no longer looks through every write ever made.

## 1.69.9 — 2026-12-27

- The LensLedger window stayed blank while the daily copy of the database was made at startup, which can take a minute or more with a large library. It now says that the copy is being made, how large the database is, and that LensLedger opens when it finishes.
- A database backup that was cut off, for example by closing the window, was counted as that day's backup, so no complete one was made. An unfinished copy is no longer counted or listed, and is removed later.

## 1.69.8 — 2026-12-27

- Updating a copy installed with git stopped with an error when a release tag had been replaced on GitHub. The update now takes the replaced tags and continues.

## 1.69.7 — 2026-12-12

- Photos imported by Auto-import appeared on the main page only after the page was reloaded by hand. A page opened before the import finished kept its old list, including after the new folders were named.
- The main page now checks for photos added since it opened. It offers **Show them** when there are some, and after a folder is named it reloads to show the new photos.

## 1.69.6 — 2026-11-30

- The note under **Sidecar (.xmp) files for** in Settings no longer said without exception that other apps read sidecar files. The note and the user manual said that Lightroom Classic reads sidecars for raw photos but generally only the tags inside a JPEG.
- The user manual said that a JPEG with incomplete image data is listed without a **Repair** button.

## 1.69.5 — 2026-11-30

- A JPEG that got a sidecar file because its image data is incomplete was no longer written and listed again by every **Write outstanding tags** run. It was written again when its tags, the file or the sidecar file changed.

## 1.69.4 — 2026-11-30

- On the **Publish photos** page, the lists of photos with something to report moved below the **Activity log**, so the log stayed in place while the lists grew.
- The progress bar showed from the first photo written. It had stayed empty until half a percent of a run was done.

## 1.69.3 — 2026-11-30

- The **Publish photos** page used the full width of the browser window instead of a narrow column on the left.

## 1.69.2 — 2026-11-29

- A photo whose write did not finish was checked by LensLedger and written automatically when its picture was intact or no safety copy was left to put back.
- A cut-off write that could not be confirmed offered **Open photo**, **Keep the photo as it is** and **Put back the safety copy** beside the photo on the Publish photos page.
- Other photos listed as not written gained a **Try again** button.

## 1.69.1 — 2026-11-29

- Photos at the top level of a library no longer showed a folder tag that was only "." under **Event / folder tags**, and the tag already saved for them was removed.

## 1.69.0 — 2026-11-29

- A description typed in the photo's side panel was saved when the box was left, and written into the photo a few seconds later like a tag.
- Removing a description asked for confirmation and then took it out of the photo.
- Search found saved descriptions.

## 1.68.1 — 2026-11-29

- **View all photos here** on the **Photo map** listed only the photos at the selected marker; it had listed every photo from a far wider area.
- That list showed a **Place on the map** button under the toolbar, which removed the limit.

## 1.68.0 — 2026-11-29

- **Keep best copies** grayed out the copies it would move before anything moved, and a bar with **Move** and **Cancel** replaced the confirmation box.

## 1.67.0 — 2026-11-29

- A description already in a photo appeared above the **Description** box as a highlighted entry, with **Edit** and a × that removed it after **Preview & publish**.
- An empty **Description** box left the photo's description as it was.
- Added a box and an **Add to folder** button under **Event / folder tags**, and removed the **Add to** menu under **Photo tags**.
- The × on a folder tag removed it from **Only this photo** or from **Every photo in this folder**, and later scans did not add it back.
- Fixed HEIC and HEIF photos showing no location, description or capture details in the side panel.

## 1.66.4 — 2026-11-29

- Restarting while photos were waiting for automatic tag writing showed a warning first, with **Stop and restart** to go ahead.
- The warning for a restart during **Write outstanding tags** explained that the button has to be clicked again afterwards to write the rest.

## 1.66.3 — 2026-11-29

- Fixed the **Photo map** photo window so its arrows stepped through every photo behind a marker, oldest first; only the first photo of each spot could be seen before.
- Videos played in that window, and a RAW file showed a note in place of a broken picture.
- Each photo showed its own file name, date and coordinates.

## 1.66.2 — 2026-11-29

- Fixed text typed in the **Description** box being erased by a subject, tag or person change, or by moving to another photo, before it was published.
- A note under the box showed when the text had not yet been written into the photo.

## 1.66.1 — 2026-11-29

- Photos chosen in **Exact duplicates** were grayed out, so the copies staying stood apart from the ones picked for the Review Bin.

## 1.66.0 — 2026-11-29

- Fixed **Start LensLedger.cmd** sometimes doing nothing when double-clicked on a PC with Windows Terminal: the new tab could be lost as the first window closed.
- A launcher whose tab had not started after 15 seconds ran LensLedger in the original window.
- Added **Start LensLedger.command** for starting LensLedger on macOS and Linux.
- The release ZIP was built with Windows line endings in its `.cmd` files.

## 1.65.0 — 2026-11-29

- A **Meaning (AI)** search listed only strong matches, with a **Show the rest** button that added every other photo, closest first.
- A search with no strong match said so and offered the same button.

## 1.64.0 — 2026-11-29

- No face match was confirmed, tagged or written into a photo without having been shown first; very close matches appeared under **Also looks like** or on People review.
- **Confirm all remaining** asked before confirming matches it did not show, and left out unticked faces.

## 1.63.1 — 2026-11-29

- **Exact duplicates** opened without reading files, which a finished library scan did ahead of time.
- **Scan your photos**, thumbnails and the home page folder list stopped waiting on work that could be done less often or in the background.
- On-screen text, the manual and the README were corrected to match automatic writing into photos, supported formats, database location and safety copies.
- The third-party notices credited the bundled map libraries.

## 1.63.0 — 2026-11-29

- A **Select** button let photos be picked with ordinary clicks, and selected photos could be given a person with **Add person**.
- A search with no results offered to clear the search and filters, or to search everything.
- **Classify photos** and **Re-tag all photos** gained a **Stop** button.
- The first-run screen filled in only a library chosen before and described which later changes are saved into photos.
- The **Meaning search batch** setting took effect.

## 1.62.4 — 2026-11-29

- A library folder that had been moved or renamed found the database inside it, photo paths were updated by the next scan, and **Relocate** worked for it.
- Moves between drives, by **Auto-import** and the Review Bin, removed the original only after the copy was checked.
- A damaged settings file or library record was answered from the copy kept at the last save. With neither readable, LensLedger did not write to photos, clear safety copies or import until settings were saved again.
- **Keep best copies** no longer moved a file listed twice through a folder shortcut.
- **Empty trash** carried on past a file that was in use.
- A second copy of LensLedger on Windows could no longer run on the same port.

## 1.62.3 — 2026-11-29

- **Similar photos** used a small fraction of the memory it did in large libraries and found the same groups.
- Changes were saved sooner while a library scan, face detection or text recognition was running.
- The **People Index** and the other people pages became faster in large libraries.
- **Meaning (AI)** search kept its model loaded, so later searches and further pages answered much sooner.

## 1.62.2 — 2026-11-29

- **Tag faces** showed the next waiting faces after a group was confirmed or dismissed, in place of reporting that none were left.
- Changes on **Settings** were saved as they were made.
- Photos under **Duplicate photos** and **Similar photos** showed their folder and file size.
- Links inside the **Settings** cards became readable in the dark theme.

## 1.62.1 — 2026-11-29

- A move to or from the Review Bin cut off by LensLedger closing was undone at the next start or scan, so the photo kept its record.
- A new file saved at a trashed photo's old place was listed as a separate photo, and the trashed photo kept its tags, people and rating.
- A photo moved back out of the Review Bin by hand was listed again with its record.
- Trashed photos could be restored after their library had been relocated.
- **Delete** and **Empty trash** removed records only for photos still in the Review Bin.

## 1.62.0 — 2026-11-29

- The library database was backed up automatically once a day, before a new version first opened it, and before a scan removed 20 or more photos, an import or a restore.
- **Settings → Database → Backups** listed the copies for the open library and restored one after confirmation.
- **Import database** asked for confirmation first and replaced the database as a single operation, so a failed import left the previous database in place.
- A damaged database could be replaced by an import or a restore, and the damaged file was kept.
- Version 1.61.3 was not published, and its changes were included in this release. The safety copy limits also kept an unfinished write’s copy when its folder was reached through a shortened path or a folder junction.

## 1.61.3 — 2026-11-29

- **Restore last publish** asked before replacing a photo that had changed since LensLedger wrote it. It and **Put back the originals** saved the replaced version with the safety copies.
- **Preview & publish** wrote in one step and recorded the write first, so an interrupted publish no longer left a photo without its keywords and people.
- **Preview & publish** no longer wrote `.` as a keyword for photos in the top folder of a library.
- A write that failed without changing the photo no longer stayed listed as cut off part way.
- The safety copy limits kept the copy of any write that had not finished.

## 1.61.2 — 2026-11-29

- A scan that met a photo held open by another program no longer recorded it as having no keywords or people. The photo was left for the next scan, and a changed photo kept what was already known about it.
- A record saved from a failed read by an earlier version, recognised by its missing file fingerprint, was read again at the next scan and before anything was written to the photo.
- Opening a photo's page while its file was held no longer cleared the keywords and people on record for it.

## 1.61.1 — 2026-11-29

- **Trash & restore** returned to the main menu on every page. The **Review Bin** count on **Scan your photos** opened it too.
- A photo that had been trashed and restored could be trashed again instead of ending in a database error.
- A photo that could not be restored from the list showed the reason beneath its name.
- **Quick guide** and **Check for updates** opened from the menu on **Manage groups**.

## 1.61.0 — 2026-11-29

- Automatic tags could be searched as soon as they were added. Each library's search index was rebuilt once so that automatic tags added earlier were included.
- **Photo contents** searches matched automatic tags.
- **Everything** searches found photos by the date they were taken: a month, a year, a month and year, or a day.
- **Everything** searches matched a word of three or more characters to the start of a longer word when no photo held it whole.
- A hyphen or other punctuation typed on its own no longer stopped a search from finding anything.
- Pictures saved by the browser were checked before being shown again, so that switching libraries no longer showed another library's pictures.

## 1.60.0 — 2026-11-29

- The photo list gained a heading above each folder's photos when sorted by newest or oldest. Clicking a heading showed only that folder.
- Folders filled by auto-import gained an **Add a name** or **Rename** button beside their heading.
- **Name folders** opened a naming window over the main page, with larger previews, one name box, names used on nearby dates, and **Save and next** to step through several folders.
- The **Name your folders** card on the Auto-import page showed folders waiting for a name as photo cards and collapsed the others under **Other imported folders**.

## 1.59.1 — 2026-11-29

- Running the test suite no longer added lines to the LensLedger log in the user's own data folder. Every test file used a temporary data folder, which was removed when the run ended. LensLedger itself was unchanged.

## 1.59.0 — 2026-11-29

- The **Publish photos** page gained a **Garbled keywords** card for the garbled copies of accented names and keywords that versions before 1.57.1 wrote into photos. It appeared only when the library database listed a photo that might hold one.
- **Check photos** listed each keyword that could be removed beside the one that stayed, without writing anything. **Remove garbled keywords** removed the listed keywords after confirmation.
- A keyword was removed only when it was an exact garbled copy of another keyword or person name in the same photo. Each changed photo was copied first and checked afterwards, and the copy was kept within the safety copy limits in Settings.

## 1.58.1 — 2026-11-29

- **Preview & publish** no longer removed a title written by a camera or another program from a photo that had no subject in LensLedger.
- **Preview & publish** no longer removed a caption that the **Description** box had not shown, such as one stored only as XMP in a PNG photo.
- The preview table showed the current value in the **After** column for fields that publishing leaves unchanged, instead of a blank.

## 1.58.0 — 2026-11-29

- Changes were written into photos automatically a few seconds after they were made: names, tags, hidden tags, subjects and star ratings. **Settings → Metadata publishing → Write changes to photos automatically** (on by default) controlled this. **Write outstanding tags** remained for anything not yet written.
- Photos that could not be written were counted in a **not written** badge in the top bar and listed on the **Publish photos** page with the reason.
- Adding, confirming, reviewing, renaming and merging people no longer waited for the photo to be rewritten. The change was saved even when the photo could not be written, wrote all of the photo's tags, followed the embed and sidecar settings, and followed **Keep safety copies after writing tags**.
- **Undo** in People review wrote the corrected names instead of copying the earlier file back.
- Clearing a star rating also removed it from the photo.
- Writing tags kept keywords and names that another program had added to a photo since the last scan.
- A description entered through **Preview & publish** was no longer replaced or cleared by a later write.

## 1.57.2 — 2026-11-28

- A photo's page showed accented letters in an EXIF description, creator or copyright line correctly instead of as garbled characters, including on PNG and WebP photos. Publishing from the **Description** box no longer wrote the garbled text into the photo.

## 1.57.1 — 2026-11-28

- Adding or confirming a person no longer wrote a second, garbled copy of an accented name or keyword into the photo.
- IPTC text written by other software in the Western European character set was shown correctly in the **Description** box and under **Capture details** on a photo's page, so publishing no longer wrote replacement characters over its accented letters.

## 1.57.0 — 2026-11-28

- The **Publish photos** page had one **Write outstanding tags** button in place of **Write all tags** and **Publish all**. It wrote everything outstanding, with newly named people first.
- Writing tags no longer erased a caption or title that a camera or another program had put in a photo. Text found in a picture no longer replaced such a caption. A subject typed in LensLedger still replaced the title.
- **Write outstanding tags** removed each photo's safety copy once the photo passed its check, so only one copy took up room at a time. **Settings → Metadata publishing → Keep safety copies after writing tags** (off by default) kept them.
- The check before writing answered from LensLedger's database without opening the photos, and finished far sooner.
- A photo whose only tag was typed by hand, or whose only information was a subject, was included when writing.
- Names written to a sidecar file by **Write outstanding tags** no longer stayed listed as waiting.

## 1.56.4 — 2026-11-28

- The version badge in the top bar showed its green dot when the version in the LensLedger folder differed from the running one, as happens after a source checkout is updated. Clicking it opened the **LensLedger updates** panel, which offered **Restart to apply**.

## 1.56.3 — 2026-11-28

- A photo changed since the previous scan, then moved or renamed while a scan was running, kept its people, rating and subject once that scan had read the change. Previously the next scan removed them.

## 1.56.2 — 2026-11-28

- A single click on the version badge in the top bar opened the **LensLedger updates** panel and checked for a new release, including when LensLedger was up to date. Previously a single click did nothing unless a newer release had already been found.

## 1.56.1 — 2026-11-28

- Moving or renaming identical copies of a photo together no longer dropped the tags, people, ratings and subject of all but one. Copies were matched by file name, then by the names of the folders above them.
- A photo moved or renamed while a scan was running no longer lost its tags, people, rating and subject.
- A scan that could not find some photos looked through the library's folders a second time before removing them.
- New copies of indexed photos appeared once the scan had looked at every file.

## 1.56.0 — 2026-11-28

- **Write all tags** on the Publish photos page checked every tagged photo first, then asked before writing, showing how many photos needed writing and how many were already up to date. **Stop checking** ended the check.
- Progress during the write counted only the photos that needed writing, not every tagged photo.
- The disk space needed for safety copies included photos that had been written before and were about to be rewritten. Earlier versions counted only photos never written, and could report far less than a run used.

## 1.55.2 — 2026-11-28

- Changes that updated many photos at once became much faster in a large library: adding a tag to **Every photo in this folder**, renaming or merging people, and the scan that read photo file tags again after an update.
- The search index was reorganized once, the first time this version opened a library, so that one photo's entry was found without reading the whole index.
- Database exports made by this version could not be imported by an earlier version. An earlier version still opened the library itself.

## 1.55.1 — 2026-11-28

- Pausing or stopping a library scan after photos had been moved or renamed no longer caused the next scan to drop their tags and people.
- Moved and renamed photos, and copies of photos that had not yet been checked, appeared at their new location once the scan had looked at every file.
- A rescan with no new or changed files no longer made other changes, such as moving a photo to the trash, wait for the scan to finish.

## 1.55.0 — 2026-11-28

- The main page showed a notice, with a few of the photos, when a folder filled by auto-import was still named only for a date. **Name folders** opened the list; **Not now** hid the notice until another folder was filled.
- **Name your folders** listed folders still needing a name first, including ones older than the 20 most recent.
- Renaming a folder with many photos became faster in a large library.

## 1.54.2 — 2026-11-28

- A library scan removed photos that were no longer in the library folder very slowly in a large library. Removal became many times faster.
- Removal was saved in batches, so other changes could be saved while it ran. **Pause scan** stopped it between batches, and the next scan removed the rest.
- Scans that found many photos moved to other folders, **Empty trash**, and the command-line search index rebuild became faster for the same reason.

## 1.54.1 — 2026-11-28

- A folder name entered under **Name your folders** while a scan, tag writing or publishing was running was saved and applied once that work had finished, in place of **Rename** being unavailable. **Cancel** beside the folder dropped it.

## 1.54.0 — 2026-11-28

- The **Auto-import photos** page gained a **Name your folders** panel listing the folders auto-import had filled. A description typed there and applied with **Rename** was added after the folder's date.
- A folder renamed there kept its photos' tags, people, ratings, recognized text and scan results, and later imports for the same date went into it.

## 1.53.7 — 2026-11-28

- A request that LensLedger refused, such as one that was too large, could arrive on Windows as a dropped connection with no explanation. The error message now arrives.

## 1.53.6 — 2026-11-28

- The weekly package update no longer replaced the graphics-card face-detection runtime with the processor one, which had left face detection running on the processor.
- On an affected computer, the **Use my graphics card** button under **Face detection** on **Scan your photos** appeared again. It had been hidden while the status line still asked for it to be pressed.
- **Use my graphics card** removed both face-detection runtimes before installing the graphics-card one, so the switch also repaired a mixed installation.

## 1.53.5 — 2026-11-27

- Face detection no longer printed image decoder warnings, such as **Invalid SOS parameters for sequential JPEG**, to the console. They described harmless oddities in photo files and looked like program errors.
- Reading a JPEG for face detection took slightly longer, about 35–40 ms for a 12-megapixel photo on the test computer.

## 1.53.4 — 2026-11-27

- Automatic checks from folder watching and **Auto-import** now start text recognition, meaning search and face detection only when photos are waiting for them. Videos, camera RAW files, GIFs and photos a scan had already failed on were counted as waiting, so those scans could start on every check with nothing to finish.
- A photo that text recognition or face detection could not read is tried again the next time that scan runs, instead of on every automatic check.
- After a different meaning search model is chosen under **Settings**, the next automatic check indexes the library with it.
- The activity log's **Scan status** line reads "no photos waiting to be scanned" when nothing is left to start.

## 1.53.3 — 2026-11-27

- The scan that follows an **Auto-import** now tags the new photos with what they show, as **Run all scans** does, whether or not **Auto-classify photos after meaning search** under **Settings** is switched on. Scans started by folder watching do the same. Tagging requires meaning search to be set up.
- With folder watching switched off, imported photos are no longer left unscanned when another scan is running. The scan is tried again every five minutes until it can run, and photos imported while it is running are scanned afterwards.

## 1.53.2 — 2026-11-15

- Photos with no capture date in the image and no date in the file or folder name are no longer dated by the day the file was last saved. Scanned prints were listed under the year they were scanned. They now have no date, so they are left out of the **Year** menu and date filters and sort after dated photos. The next library scan re-reads the dates of photos already indexed.

## 1.53.1 — 2026-11-15

- The automated test suite no longer writes to the application's own data folder. Running the tests previously added entries to the import log and the application log in the user's data folder. They now go to a temporary folder that is removed afterwards. Nothing changes for the running application.

## 1.53.0 — 2026-11-15

- A **Year** menu sits beside **Sort** on the home page. It lists every year that has photos, newest first, with the number of photos in each, and choosing a year shows only that year's photos in the grid. **All years** shows everything again.
- Choosing a year fills in **Taken from** and **Taken until** under **Filters** as 1 January to 31 December of that year, clears any single **Date**, and keeps the search, Sort and other filters. The active filter appears as a single **Year** chip that removes it when selected.
- The menu is not shown on the People page.
- The user manual and the in-app manual describe the **Year** menu.

## 1.52.1 — 2026-11-15

- The filmstrip's left and right arrow buttons are larger (52 px) and fully opaque, with a solid light fill on the dark theme and a solid dark fill on the light theme. They are centred vertically on the strip, and highlight in gold on hover or keyboard focus.

## 1.52.0 — 2026-11-15

- The filmstrip along the bottom of the photo viewer has a left and a right arrow button at its edges. Each click scrolls about four-fifths of the visible width. The left arrow is hidden at the start, and the right arrow is hidden at the end once every photo has loaded. Neither shows in the results grid.

## 1.51.0 — 2026-11-15

- The photo viewer's side panel is shorter and easier to scan. The paragraph under each heading is now a single line, and the "Metadata for this photo" block at the top is gone.
- Each section lists what the photo already has and shows **None yet** when it has nothing: **Primary subject**, **Photo tags**, **People in this photo** and **Event / folder tags**. The box for adding more is directly underneath.
- The photo description box is its own **Description** section instead of sitting inside a green "Publish to this photo" box. A line above **Preview & publish** says changes stay in LensLedger until they are published.
- **Trash this photo** is now the **Trash** button beside the file name at the top of the side panel, instead of at the bottom. Its confirmation is unchanged.

## 1.50.2 — 2026-11-15

- The **Photo map** page now shows the version badge at the far right of its top bar, like every other page. Double-clicking it checks for updates, and while a newer release is available a single click opens the updates panel.

## 1.50.1 — 2026-11-15

- The version badge now sits at the far right of the top bar on every page. On the home page, People, Set-aside faces, Publish photos and Manage groups it was previously next to the LensLedger name; it now follows the light/dark theme button, matching Settings, Scan photos, Auto-import, Dev Tools and the User Manual.

## 1.50.0 — 2026-11-15

- Added a **Re-scan everything** button under **Face detection** on the **Scan your photos** page. It looks for faces in every photo again, including ones already scanned, and asks for confirmation first.
- A re-scan keeps every face already found, together with any name given to it, and adds only faces that were missed before.
- **Scan for faces** keeps its role as the everyday button: photos not yet scanned, and photos that failed last time.
- The user manual and the in-app manual describe both face-detection buttons.

## 1.49.0 — 2026-11-15

- The version badge in the top bar of every page now works as an update button. Double-clicking it opens the **LensLedger updates** panel and checks for a new release straight away. Pressing Enter or Space while the badge has keyboard focus does the same.
- While a newer release is available, the badge shows a green dot and a green outline, and a single click opens the updates panel. Hovering over the badge shows the new version number.
- On pages other than the home page, the badge opens the updates panel on the home page.

## 1.48.0 — 2026-11-15

- pip and LensLedger's Python packages are now kept up to date. About once a week, at startup, **Start LensLedger.cmd** updates pip, the packages LensLedger always needs, and any optional feature packages that are installed (meaning search, face detection) to the newest versions LensLedger supports. The check waits for a launch with LensLedger not already running, retries a failed update the next day, and prints what it is doing in the launcher window.
- Packages with a graphics-card version are updated safely: an installed NVIDIA build of PyTorch is updated from PyTorch's NVIDIA download site and the graphics-card face-detection runtime stays in place, so neither is replaced by the slower processor version.
- New setting **Keep pip and LensLedger's Python packages up to date** under **Settings > Startup** (on by default) switches the weekly update off.
- Switching meaning search to an NVIDIA graphics card now installs the matching version of torchvision with PyTorch. Previously torchvision stayed at the version built for the earlier PyTorch; it kept working, but the two were no longer a matching pair.

## 1.47.2 — 2026-11-15

- The version number shown beside the LensLedger name at the top of every page is larger and easier to read: 15px text on a roomier badge, up from 10–11px.

## 1.47.1 — 2026-11-15

- The **Restore people from photo names after each scan** switch under **Settings** > **People** was removed. Missing people links are now always restored after every completed scan. A saved setting left over from 1.45.0 is ignored.

## 1.47.0 — 2026-11-15

- Face detection now uses an NVIDIA graphics card when the computer has one. Setting up face detection on Windows detects the card and installs the graphics-card version of its runtime in place of the processor-only one.
- The status line under **Face detection** on the **Scan your photos** page now says whether it runs on the graphics card or the processor, and the activity log gives the same line when a scan starts.
- A **Use my graphics card** button appears beside **Pause** under **Face detection** when a card was found but face detection is still on the processor. It restarts LensLedger and switches face detection to the graphics-card runtime; faces already found stay as they are.
- A computer whose NVIDIA driver is too old for graphics-card support now gets a status line saying so, instead of a button that cannot work.

## 1.46.0 — 2026-11-15

- Meaning search now uses an NVIDIA graphics card when the computer has one. Setting up meaning search on Windows detects the card and downloads the version of PyTorch that can use it (about 2.5 GB) instead of the processor-only version.
- The **Scan your photos** page and the activity log now say what meaning search is running on: "Using your graphics card (...)" or "Using the processor". When a card was found but the installed PyTorch cannot use it, the line says so.
- A new **Use my graphics card** button beside **Pause** under **Meaning search** appears in that case. It restarts LensLedger, downloads the graphics-card version of PyTorch while the terminal window shows progress, and reopens when done. Photos already indexed stay indexed.
- Indexing on a graphics card is faster: photos are encoded in batches of 64 in half precision, and the photos of a batch are opened side by side.
- Photos in a batch are now opened side by side on the processor too.

## 1.45.1 — 2026-11-15

- The **Restore from photo names** button on the people index was removed. Missing people links are restored automatically after every completed scan, so the button repeated what a scan already does. The switch under **Settings** > **People** > **Restore people from photo names after each scan** is unchanged and still on by default.

## 1.45.0 — 2026-11-15

- People are now restored from photo names automatically after every completed scan. When a photo file carries a person's name as people metadata but LensLedger has no link between the photo and that person, as happens after photos are renamed or moved, the link is added and the person's photos show again. **Settings** > **People** > **Restore people from photo names after each scan** controls it and is on by default. The same action stays available as **Restore from photo names** on the people index.
- A person removed from a photo, a match rejected earlier, a name hidden from a photo with the tag's remove button, and photos in the Review Bin are not restored. No photo file is changed.

## 1.44.0 — 2026-11-15

- Automatic photo tags now come from a built-in list of about 500 subjects, scenes and activities (animals, plants, buildings, vehicles, food, objects, sports and events) instead of about 50 broad categories. A photo of a deer can now be tagged **deer**.
- A photo keeps only the tags that stand out for it: those close to its best match, up to five, and none when nothing matches well.
- **Run all scans** now includes a photo tagging step after meaning search, whatever the **Auto-classify photos after meaning search** setting says. That setting is now on by default for new installs.
- Photos tagged under the earlier 50-category list are tagged again the next time **Classify photos** or **Run all scans** runs; their old automatic tags are replaced.
- The **Publish photos** page has a new **Re-tag all photos** button that replaces the automatic tags on every photo.
- **Classify photos** now reads each photo's meaning data with the model that created it, so photos indexed with a model other than the default are tagged too.
- Photo tagging only loads the meaning-search model when there are photos to tag.

## 1.43.2 — 2026-11-15

- This release contains everything in 1.43.0 and 1.43.1 together with the changes made in 1.42.2. The 1.43.0 and 1.43.1 downloads were built without the 1.42.2 changes, which include the Trash fix, so both should be replaced by this version.

## 1.43.1 — 2026-11-15

- This release contains everything in 1.43.0 together with the changes made in 1.42.1. The 1.43.0 download was built without the 1.42.1 changes, so 1.43.0 should be replaced by this version.

## 1.43.0 — 2026-11-15

- The people index has a new **Restore from photo names** button, next to **Tag faces**. It links photos to the people whose names are saved in the photo files but whose link in LensLedger is missing, so those people show their photos again. It reports how many photos, people and links it would restore, and changes nothing until **Restore** is chosen. No photo file is changed. A match that was rejected earlier, and photos in the Review Bin, are left alone.

## 1.42.2 — 2026-11-15

- Moving a photo to Trash no longer fails with "FOREIGN KEY constraint failed" when a library scan is running at the same time. **Trash this photo**, **Trash selected** and **Keep best copies** wait for the scan to finish, then move the file.
- A library scan no longer removes a photo, together with its tags and people, when the photo was moved to Trash or its file reappeared while the scan was running.

## 1.42.1 — 2026-11-15

- **People to review** on the **Scan your photos** overview now counts the people who have suggested matches waiting, not the individual suggested photos, and clicking it opens **Review suggestions** (`/people/review`). Previously it opened the Tag faces page, which lists unnamed faces. People set aside for now and photos in the review bin are not counted.
- **Unidentified faces** on the same overview no longer counts faces that were skipped, so it matches the total on the Tag faces page.

## 1.42.0 — 2026-11-14

- The **Publish photos** page has a new **Activity log** window that shows what LensLedger is doing as it happens: the same lines the terminal window prints, such as each step of **Classify photos** and **Write all tags**, each photo that could not be handled, and how the run ended. **Copy** and **Clear** buttons sit in its title bar.

## 1.41.3 — 2026-11-14

- The **Tag faces** button on the people index now shows the number of unnamed faces waiting to be tagged, the same number the page it opens reports. Previously it showed the number of suggested matches awaiting review, which is a different and usually much smaller figure. Faces that were skipped are not counted.

## 1.41.2 — 2026-11-14

- **Taken from** and **Taken until** in the **Filters** panel now accept a year (`2015`) or a month (`2015-06`) as well as a full date. Previously anything other than `YYYY-MM-DD` was ignored without any message and the filter had no effect. **Taken until** includes the whole year or month typed.

## 1.41.1 — 2026-11-14

- The **Filters** panel now has an **Apply filters** button, and a **Clear filters** button while any filter is active. **Type**, **Shape** and **Location** apply as soon as they are chosen; the other fields apply with **Apply filters** or Enter.

## 1.41.0 — 2026-11-14

- **Search results now fill the screen as a grid of photos.** A search, filter, date, rating or special view shows large thumbnails of every match; choose one to open it in the viewing screen, and use **Back to results** or **Esc** to return to the grid at the same place. The home page opens as a grid of the newest photos.
- **The search toolbar was reorganised.** The search box has its own row with **Search**, **Filters** and **Collections**. The scope menu became buttons (**Everything**, **Photo contents**, **Folder & event**, **Meaning (AI)**) with **People**, **Exact duplicates**, **Similar photos** and **Needs tags** under **Special views**. Sort sits in the same row, and scope, special view and sort apply as soon as they are chosen.
- **Filters** (formerly "More filters") now holds the date, rating and every other filter in one panel, and the date and rating appear as removable buttons under the toolbar with the other active filters.
- The toolbar now fits phone screens without being cut off.
- Fixed: scrolling for more results with a type, shape, location, camera, folder, date-range or people filter active loaded photos that did not match the filter.

## 1.40.0 — 2026-11-14

- **Videos now show a picture from the video in the thumbnail strip** instead of a plain "VIDEO" label, with a small play button over it so they stay easy to tell from photos. A video whose picture cannot be read on the computer keeps the label.
- Video pictures are read through Windows, which uses the codecs already installed there, and are kept in the same thumbnail folder as photo thumbnails (limited to 1 GB in total).

## 1.39.0 — 2026-11-14

- **Meaning search can now match how a person looks.** Choose **Meaning** as the search scope, select a person under **More filters > People (all of them)** and describe what to find, such as "beard" or "bald head". Photos rank by the better of the whole-photo match and the match against that person's face, so a small detail in a wide shot is no longer lost.
- Faces are prepared for this automatically at the end of a face detection run and of a meaning search run, once meaning search is set up. The first run on an existing library encodes every located face, which takes a while.
- The library database moved to schema version 28 (a new table holding one vector per face crop).

## 1.38.0 — 2026-11-14

- **More filters** on the home page, next to the Rating menu: a date range, several people at once (only photos where all of them are confirmed), type (photos, videos, RAW files), shape (landscape, portrait, square), location (has or has none), camera make or model, and part of a folder name. They combine with each other and with every search scope.
- Each active filter shows as a button under the toolbar; choosing it removes that filter.
- **Collections** save a search and its filters under a name. **Save as collection…** appears under the toolbar when a filter is active, and **Collections** in the toolbar opens, saves and deletes them. Each library keeps its own, up to 100.
- Meaning search now respects the date, rating, people and other filters. Before, it ignored them.
- A search that matches more than about 32,000 photos no longer fails with an error.
- Camera make and model and the picture's size are read from photos during a scan. A library indexed by an earlier version reads them on its next scan.
- **Keep best copies** honours the filters in view.
- The manual and the README describe filters and collections.

## 1.37.0 — 2026-11-14

- The **Exact duplicates** view has a **Keep best copies** button at the top of the page. It shows how many sets of identical photos are in view and how much space the extra copies use, and after confirmation keeps the photo listed first in each set and moves the other copies to the Review Bin, where each can be put back. At most 1,000 copies move per run; running it again continues.
- Ratings, subjects, tags, captions, notes and confirmed people on the other copies, and the tags their folders gave them, are copied onto the photo that stays. Nothing is removed from the other copies, so restoring one from the Review Bin loses nothing.
- The **Exact duplicates** and **Similar photos** views are calculated once and remembered until the library changes, instead of being recalculated for every page of the filmstrip.
- The full-file comparison that confirms two photos are identical is stored in the library's database and reused, so a photo is read once for this check, not on every visit or after every restart.
- The manual describes **Keep best copies**.

## 1.36.0 — 2026-11-14

- **Auto-import** no longer moves a photo or video that is already in the library, byte for byte. The file stays in the source folder and the activity log lists it once as a skipped duplicate. The run summary counts these files separately.
- **Auto-import** files videos and camera RAW files under the date stored inside the file, as the library scan does, instead of the file's modified time. The modified time is used only when no date can be found.
- **Auto-import** waits once for a whole batch to finish uploading, instead of five seconds per file. A batch of 100 new files no longer waits more than eight minutes before the first one is moved.
- The manual describes duplicate skipping, the date used for sorting and the upload wait.

## 1.35.0 — 2026-11-14

- **Start LensLedger.cmd** and **Install LensLedger.cmd** run LensLedger on the newest Python installed on the computer, instead of whichever Python comes first on the PATH. A pre-release Python is never chosen.
- Every launch, and every restart, checks the packages listed in `requirements.txt` and installs or updates any that is missing, too old or broken before LensLedger starts. A package that gains a newer minimum version, or is added to the file, is installed on the next launch with no change to the launcher. An installation whose packages are all current starts without contacting the network.
- A Python older than 3.11 is reported with a download link and the launch stops, instead of failing later.
- The manual and README describe the launch-time checks.

## 1.34.2 — 2026-11-14

- Photos whose embedded metadata block declares XML entities are no longer read for embedded tags, so a crafted photo cannot make that block expand into something very large. Ordinary metadata is read as before.
- Finding similar photos no longer uses a Pillow call that is deprecated and scheduled for removal in Pillow 14. Results are unchanged.
- The release and test workflows use fixed commits of the actions they run, and the release workflow can write to the repository only in the step that publishes the release.
- Removed two functions nothing called.

## 1.34.1 — 2026-11-14

- Changes that arrive from a page on another website are refused. Every request that changes something now has to come from LensLedger's own address, in addition to the request token it already needed.
- Photos, thumbnails and face pictures sent by the server now carry the same protective headers as the pages: they are never reinterpreted as another file type, cannot be shown inside another site's frame or loaded by another site, and a library file opened on its own address cannot run anything.

## 1.34.0 — 2026-11-13

- Photo lists and cards load thumbnails instead of the original files: the strip under the viewer, the photo on each person's card, the **Possible duplicates** comparison, the **Card photo for** picker, the **Manage groups** avatars and the **People review** photos. The viewer and its full-size lightbox still load the original. Thumbnails are made as needed and kept in a new `Thumbnails` folder in the application data folder, limited to about 1 GB; deleting any of them is safe.
- Reading the tags embedded in a photo takes time proportional to its size even when the metadata holds many unclosed tags, and photos in HEIC, PNG, WebP and TIFF are read in pieces rather than into memory whole.
- **Import database** in **Settings** checks the database in the ZIP before replacing the current one, and no longer imports pickle files from an export's `FaceData` folder.
- **Empty trash**, **Delete** and restoring in **Trash & restore** act only on files inside the Review Bin folder; an entry naming a file elsewhere is left alone and reported.
- A person's name on a face box in the viewer is displayed as text.

## 1.33.2 — 2026-11-13

- Meaning search is faster, especially on large libraries and when paging through results. It no longer reads and decodes the whole meaning index on every search; the index is held in memory and read again only after it changes. Results are unchanged.

## 1.33.1 — 2026-11-13

- Confirmations and error messages on every page appear in a panel inside LensLedger instead of a browser dialog, so they still work when the browser has blocked the page's dialogs. This covers **Scan your photos** (putting back originals, reading every photo again for text or meaning search, deleting every safety copy), **Settings** (deleting a model, switching, moving or removing a library, installing meaning search or face detection), **Manage groups** (deleting a group), **Restart** in the menu, merging people, installing an update, restoring a photo from its safety backup, stopping a running job to continue, **Empty trash** and **Delete** in **Trash & restore**, and the failure messages after trashing photos.
- Adding a library in **Settings** asks where to store its database with two buttons, **Inside the photo library folder** and **Application data folder**, instead of a typed 1 or 2.
- The manual describes the **Needs tags** search scope and the **N need tags** button, the collapsible side-panel sections, the **Preview & publish** bar, the **Details** and **Close details** buttons on phones, the **Move to Trash?** panel, and the Pillow 13 install on launch.
- An update is refused if the downloaded release lacks any page script, stylesheet or image, not only the Python files and a few web files.

## 1.33.0 — 2026-11-13

- The photo viewer's side panel has one **Add tags** box under **Photo tags**. The **Add to** menu below it chooses **This photo** or **Every photo in this folder**, which replaces the separate box that was under **Event / folder tags**. The menu returns to **This photo** after each add, so folder-wide additions are always deliberate.
- The seven "i" help buttons in the side panel are gone. Each section shows its explanation as a short line under its heading, and the lines fold away with the section.
- The manual describes the new **Add tags** box.

## 1.32.5 — 2026-11-13

- **Publish all** on the Publish photos page follows the sidecar choices in Settings under Metadata publishing. A file type set to a sidecar file gets an `.xmp` file with its confirmed names and the photo itself is not changed. A file type set to embed and sidecar is written into the photo and its sidecar. A file type set to neither is listed as not written, with the reason, and its names stay unpublished.
- An `.xmp` file created by another program is not replaced by **Publish all**. The photo is listed as not written, with the reason.

## 1.32.4 — 2026-11-12

- The trash button on photos in the People review pages (suggestions, unidentified faces and the enlarged face view) asks for confirmation in a "Move to Trash?" panel inside LensLedger instead of a browser dialog, so it still works when the browser has blocked the page's dialogs. The panel has **Cancel** and **Move to Trash**; pressing Escape or clicking outside it cancels.

## 1.32.3 — 2026-11-12

- Pillow, the image library LensLedger uses to read photos, is updated to version 13. Version 13 fixes the security vulnerabilities published against Pillow 12 and earlier, including several rated critical, in image decoders such as TIFF, GIF, BMP and PDF handling.
- **Start LensLedger.cmd** now installs Pillow 13 on the next launch if an older version is installed. Installations that already have Pillow 13 start without contacting the network.

## 1.32.2 — 2026-11-12

- The browser tab for the main search page shows the version number (for example "LensLedger v1.32.2") instead of the tagline.

## 1.32.1 — 2026-10-31

- **Trash this photo** and **Trash selected** ask for confirmation in a panel inside LensLedger instead of a browser dialog, so they still work when the browser has blocked the page's dialogs.
- **Trash this photo** says "This photo has not finished loading. Try again in a moment." instead of doing nothing when the photo's details are not loaded.
- Moving a photo to Trash no longer drops the wrong photo from the filmstrip when the selected photo is not in the list.

## 1.32.0 — 2026-10-31

- The photo viewer's header shows a **N need tags** button that lists the photos with no tags yet. The same list is available as **Needs tags** in the **Search scope** menu. Folder-derived and hidden tags do not count as tagged.

## 1.31.0 — 2026-10-31

- Menu entries on every page have drawn line icons instead of emoji. The icons follow the light and dark themes.
- In the photo viewer, the side-panel headings (**Primary subject**, **Photo tags**, **People in this photo**, **Event / folder tags**, **Hidden tags**) collapse and expand their sections. A collapsed section shows how many items it holds, and each section's state is remembered.
- The × on a tag chip has a larger clickable area, about 44 pixels on touch screens.

## 1.30.1 — 2026-10-31

- The slide-in menu on every page can no longer be reached with the Tab key while it is closed. Opening it moves keyboard focus to its close button, and closing it returns focus to the menu button, which also reports whether the menu is open.
- The menu is labelled "Main menu" and the photo viewer's filmstrip is labelled "Photos" for screen readers.

## 1.30.0 — 2026-10-31

- In the photo viewer, **Preview & publish**, **Restore last publish** and the status message are in a bar pinned to the bottom of the side panel, so they stay visible without scrolling. The photo description box stays in the "Publish to this photo" section.
- The photo gets more room: the side panel is 32% of the window width (320 to 430 pixels) instead of a fixed 430, and the filmstrip is 134 pixels tall instead of 158. At 1024 by 768 the photo area grows from 594 by 490 to 696 by 514 pixels.
- On phones, the photo details panel has a **Close details** bar at its top, focus moves into the panel when it opens and back to the button when it closes, and the opening button reads "Details" instead of an "i" symbol.
- Fields in the side panel and the toolbar use 16 pixel text and 44 pixel height on touch screens and in windows 768 pixels wide or narrower, which stops phone browsers zooming the page when a field is tapped. The **Capture details** heading is 44 pixels tall there.
- Several colours meet contrast limits: the photo date and status text in the light theme, the **Trash this photo** text in the dark theme, empty rating stars, and the borders of fields in the viewer.
- The side panel's section headings no longer carry the numbers 1 to 4.
- The active item in the menu is shown with a tinted background and an outline instead of a thick left border, on every page. The publish section has a plain green border instead of a thick left one.
- The menu panel follows the visible screen height on phones.

## 1.29.1 — 2026-10-31

- In the photo viewer's side panel, **Save subject**, **Add tags** and **Add to event** are now grey, so **Preview & publish** is the only amber button. The "Publish to this photo" heading matches the other section headings.
- **Trash this photo** moved from the middle of the side panel to the bottom, below Capture details, and is an outlined button instead of a solid one.
- On touch screens and in windows 768 pixels wide or narrower, the toolbar buttons and fields, the menu, theme and photo details buttons, and the buttons in the side panel are at least 44 pixels tall, and the rating stars are 40 pixels. The keyboard shortcut hint is hidden there.
- The "i" help buttons are 24 pixels instead of 16.
- On phones, opening **Filters** now shows Search scope on its own row, then **Day**, the date and **Day**, then Sort, Rating and **View**, without squeezing any field.
- The side panel and menu slide without animation when the system's reduced-motion setting is on.

## 1.29.0 — 2026-10-31

- The photo viewer's search bar no longer runs off the right edge in windows about 950 to 1100 pixels wide. The theme button, **View** and the sidebar buttons stay on screen, and the page no longer clips them without a scrollbar.
- **Sort** and **Rating** are no longer hidden in narrower windows. At 960 pixels wide and below, the search bar shows a **Filters** button that opens Scope, the day and date controls, Sort, Rating and **View**. The button shows a count of the filters in use, such as "Filters · 2".
- The header is shorter, so the photo gets more room: the logo is smaller and the header is about 20 pixels shorter on a desktop window and about 120 pixels shorter on a phone. On narrow screens the filmstrip row is sized to the thumbnails, and the page height follows the visible screen height.
- Screen reader and keyboard improvements in the viewer: the previous and next photo buttons have names, the photo has alt text, the status line and the undo message are announced, the search scope, subject, tag, event tag and batch tag fields have names, the **Filters** and photo details buttons report whether they are open, and the photo details panel cannot be reached with Tab on narrow screens while it is closed. Focused controls show a visible outline.
- Button and placeholder text is easier to read: the main buttons are darker in both themes, placeholder text uses the secondary text colour, the publish note is 12 pixels, and filmstrip captions are 11 pixels.

## 1.28.7 — 2026-10-27

- **Write all tags** and writing tags to one photo no longer write over an `.xmp` sidecar file another program created. The photo is listed under "photos could not carry everything" with the reason, and the file stays as it was. A photo that is also embedded is still written into the file itself.
- Pictures of the same name that share one sidecar (`IMG_0001.jpg` and `IMG_0001.cr2`) no longer overwrite each other's tags. The picture that cannot carry tags itself, such as a RAW file, GIF or BMP, keeps its tags in the shared sidecar; among equals the first name does. The others are listed with the reason.
- Sidecar files are written to a temporary file and swapped in whole, so an interruption leaves the earlier sidecar instead of an empty or partial one. An empty sidecar left behind by an earlier interruption is replaced.
- A **Write all tags** run that stops on an unexpected error now ends as an error with a message, and a new run can be started, instead of staying "running".

## 1.28.6 — 2026-10-26

- **Publish** refuses to start while another publish run is going, and its progress is reset when a run ends, including a failed one. Publishing names and **Write all tags** also refuse to run at the same time, each saying which to wait for.
- **Write all tags** claims itself in the same step that checks it is not already running, so two requests can no longer both start a run. A run that cannot start, for example for lack of disk space, releases its claim.
- Opening another library is refused while tags are being written or names are being published.
- **Auto-classify photos after meaning search** skips itself while a classification is already running, and takes the same lock as **Classify photos** while it runs.
- Restoring a photo from its safety copy marks its confirmed names as not yet published, so **Publish all** offers them again.
- Merging people no longer counts a photo that cannot carry names as rewritten, and undoing a people batch no longer fails on such a photo.
- A downloaded update stays available when the helper that installs it cannot be started, and a git update that cannot restart reports that LensLedger needs to be closed and started again.

## 1.28.5 — 2026-10-26

- Saving **Settings** checks every value first and saves nothing when one is not acceptable. The message names the setting and the allowed range, for example the folder watching **Check interval (minutes)**, which accepts 5 to 1440. Previously a bad value was written to the settings file and the save then failed, which could stop LensLedger starting.
- Saving settings now changes only the settings it is given and leaves the others as stored. Values in an existing settings file that are damaged or out of range are replaced by their defaults when read, so they can no longer break the Settings page or startup.
- **Auto-import** now starts with its saved **Check interval (minutes)** instead of always using 10 minutes until the next save.
- **Import database** is refused while a scan, text recognition, meaning search, face detection, tag writing, classification or publish is running.
- **Import database** rejects an export that holds a face file outside the Face Data folder, before anything is replaced, and reports an export with an unreadable schema version as invalid.
- **Import database** saves the index it replaces with a SQLite online backup in the `Database Backups` folder, which includes recent changes still held in the write-ahead file, and removes the old database's leftover write-ahead files after the replacement.

## 1.28.4 — 2026-10-26

- Merging two people keeps the faces already named with the person that remains. They previously fell back to unidentified faces when the merged name was removed. The merge also rewrites the names stored in every supported photo type (JPEG, HEIC, PNG, WebP and TIFF) instead of JPEG only.
- The **Scan your photos** page refreshes through a single loop. Pressing a start or pause button no longer adds another loop, which multiplied the requests made while a scan ran. Database health and library counts are refreshed every 5 seconds during a scan and every 30 seconds otherwise, safety copy figures every 30 seconds, and a page in a hidden browser tab refreshes every 15 seconds and again as soon as it is shown.
- Removed the Settings controls **OCR worker threads**, **OCR batch size**, **Photos per page**, **Default sort order** and **Filmstrip thumbnail size**, and the **Display preferences** section that held three of them. Their values were saved but never used. The user manual no longer lists them.
- The light and dark button on the **Publish** page is handled by the same script as every other page, so the choice is saved under the same key and applies everywhere.
- A page address with an unusual character where a number is expected, such as a person number, no longer ends the connection without a reply. Any other unexpected error while loading a page is answered with an error message and written to the log.

## 1.28.3 — 2026-10-26

- A scan no longer empties the index when the photo folder cannot be reached, for example an unplugged drive or a disconnected network share. It stops with a message and leaves the index as it was. The same applies when a folder that has photos indexed suddenly contains none.
- A subfolder that cannot be read during a scan is counted under **errors** on the **Scan your photos** page, and its photos stay in the index instead of being removed.
- Safety copies are now aged from when the copy was made, not from the photo's own modified time. Copies of older photos were previously cleared by the next clean-up, so **Undo** and **Restore from safety copy** stopped working before the **Keep photo safety copies for (days)** period ended.
- Saving the current library after a scan no longer forgets where its database is stored, so a library kept in the application data folder reopens with its own database. Libraries on drives that are not connected stay in the list for reconnecting. **Remove** and **Relocate** on the Settings page keep these records too.
- A bulk move to the Review Bin that fails part way now puts the photos already moved back in their folders. Moving a single photo is protected the same way.
- **Report an issue** and **Copy diagnostics** in the navigation menu work again, and **Got it, don't show again** on the People page dismisses its introduction.

## 1.28.1 — 2026-10-23

- The automatic check for a newer release now runs at most once an hour while LensLedger is in use, instead of once every six hours, so a new release is announced sooner.
- After a check fails, for example on a network that blocks GitHub, the next attempt waits 30 minutes. Previously every page load retried the check.
- **Check for updates** in the menu still checks immediately.

## 1.28.0 — 2026-10-21

- New **Set-aside faces** page (navigation menu, and a button at the top of the People page) lists every face marked **Unknown person** or **Not a person**, on separate tabs with counts, most recently marked first.
- A face on that page can be named with **Who is this?**, which removes the mark and tags the face with that person, or put back on the People page with **Put back for review**. **Select** allows several faces to be assigned or put back together.
- Naming a face that was marked Unknown person or Not a person now clears the mark, so the face counts toward that person's matches.

## 1.27.1 — 2026-10-21

- The "This face" box on the enlarged photo (People page, **Enlarge** on a face) is never drawn smaller than 44 pixels. A small face in a large scene used to get a box only a few pixels wide that was easy to overlook.
- A box that was enlarged this way has a dashed outline and pulses, which shows it marks a small detection. The same applies to the "Face being checked" box when reviewing a person's faces.

## 1.27.0 — 2026-10-14

- Each "Also looks like" group on the People page has **Select all** and **Select none** buttons. Every face is still ticked when the group opens, lower matches included.
- **Confirm all** is greyed out while no face is ticked, so unticking everything can no longer skip the whole group by accident. **Not these** still skips them.

## 1.26.0 — 2026-10-14

- `Start LensLedger.cmd` now opens as a tab in the Windows Terminal window you already have open, or starts Windows Terminal if none is open, instead of a console window of its own.
- It stays where it is when you start it from inside Windows Terminal or VS Code, when Windows Terminal is not installed, and on macOS and Linux.
- Added **Open the launcher in a Windows Terminal tab** to Settings, on by default. Turn it off to keep the plain console window.
- A restart that has to start a new launcher window now opens it as a tab too, and no longer force-closes the old window; the old one exits by itself, which closes its tab.
- If a tab cannot be opened, LensLedger logs why and starts in the window you used.

## 1.25.1 — 2026-10-13

- Naming a face on the People page now shows that it is working: a spinner and "Saving the name…", then "Looking for faces that look like … 3s" with a running count of seconds, and after ten seconds "still working, checking N unnamed faces". Before, it showed only "Saving…" with nothing to say it had not hung. The same applies when naming from the enlarged view.
- A group of matches now says "Loading faces… 12 of 200" in its header while its thumbnails load, shows a light placeholder for each one still to come instead of a black square, and marks a face that could not be loaded with a "?".
- Face thumbnails in a group load about twice as fast. Each one opens the whole photo on the server, and a group can now hold 200 faces, so a JPEG is now decoded at a reduced size, never smaller than the thumbnail needs. The group asks for 160-pixel thumbnails, as it shows them at 74 pixels. Face cards and the enlarged view are unchanged.

## 1.25.0 — 2026-10-13

- **Restart server**, **Restart now** and installing an update now restart LensLedger in the same terminal window or tab. Before, each restart opened a new window and closed the old one, so a tab you had arranged in Windows Terminal was lost.
- While an update installs, the window shows "Restarting LensLedger..." and starts the new version when the install is done. If the install fails, the previous version starts again in the same window.
- If an update added a required Python package, the window installs it before starting, as a fresh launch does.
- Only the window you started with `Start LensLedger.cmd` from this version on does this. A window started by an older copy of that file opens a new window for one more restart, then follows the new behavior.

## 1.24.0 — 2026-10-13

- Faces are now offered for you to look at at a lower similarity, 0.60 instead of 0.72. This applies to the "Also looks like …" group after you name a face, to the faces offered for review after "Confirm all", and to the "+N similar" badges and their order on the People page, so a badge still equals the group you get once the card is named. A real library showed that two faces of the same person usually score about 0.6 against each other, so 0.72 reached only a small share of a person's other faces.
- Matches below 0.72 are outlined in a dashed border in the group, and the group's header counts them ("2 lower matches, outlined — check them"). They are ticked like the others, so look at them before "Confirm all".
- Nothing that confirms a face without you looking changed: "Confirm all remaining" still stops at 0.72, the faces confirmed automatically after "Confirm all" still need 0.75, and learned suggestions and automatic learning keep their cutoffs. The count on the "Confirm all remaining" button still counts only the faces it will confirm.
- The cutoff report (`python src\face_threshold_report.py`) now counts up to two million pairs of different people and shows the rate as an upper bound when none were seen, instead of a rounded 0.0%. It adds an "At your scale" table of the wrong faces one face would meet among your unnamed faces, marks the cutoffs the app uses from the app's own values, and says plainly that neither block of named faces is an unbiased sample.

## 1.23.1 — 2026-10-13

- The People page now lists the biggest groups of unnamed faces biggest first. In 1.23.0 the order was worked out from a small sample of the faces, so on a large library the "+N similar" badges could be out of order and some larger groups were missed.
- The failure lists on Publish photos now say in plain words what went wrong and what to do, for a leftover ExifTool temporary file, a file Windows would not let LensLedger replace, a failed picture check, and damaged picture data.
- Added a **Copy list** button to those failure lists (the people metadata publish and the Write all tags report), so the list can be pasted elsewhere.
- **Repair** is now offered only for a JPEG whose picture data is damaged or failed LensLedger's picture check. It is no longer offered for temporary-file or file-in-use errors, where re-saving the picture cannot help, and never for HEIC or HEIF files.
- Fixed **Repair** failing on every JPEG with "Cannot use 'keep' when original image is not a JPEG". It now re-saves the picture keeping its compression settings, EXIF, colour profile and XMP. A backup is still made first. IPTC fields are not carried over.
- `face_threshold_report.py` now finds your current library's catalogue by itself when run without `--db`, and says plainly when the `--db` value is the placeholder from the instructions.

## 1.23.0 — 2026-10-13

- The People page now offers the people who appear in the most photos first. Unnamed faces are grouped by how closely they look alike, and one card is shown per group, largest group first. Previously the cards came in random order, so a stranger seen once was offered as readily as someone in hundreds of photos, and the same person could appear on several cards.
- Each card shows a "+N similar" badge counting the other unnamed faces that look like it. Naming that card offers them together under "Also looks like …".
- "Confirm all", "Confirm all remaining", naming a face and "Learn from confirmed people" now find matching faces much faster, so the wait after each click is short on a large library. They give the same matches as before.
- A face whose stored data is a different size from the others, or is unreadable, is no longer compared on part of its data. It is left out of matching and stays on the People page to be named or dismissed.
- Face matching now uses NumPy when it is installed (it is installed with face detection) and works as before without it, only more slowly; without NumPy the People page keeps its random order and shows no badge.
- Added `src/face_threshold_report.py`, a command-line report that measures how well the face-matching cutoffs fit a library. It reads the faces already named, opens the catalogue read-only, and prints only counts and percentages (no names, paths or ids) of what each cutoff would catch and get wrong.

## 1.22.1 — 2026-10-13

- Auto-import now scans the photos it imports even when folder watching is switched off. Before, the scan was requested only while watching was on, so the photos were moved into the library and then left unscanned.
- **Run now** on the Auto-import page now scans the photos it imports, the same as the timed import. Before, only the timed import asked for a scan.

## 1.22.0 — 2026-10-10

- The update dialog (**Check for updates**, shown as "⬆ Update available" while an update is waiting) now lists what changed in every release newer than the installed version, newest first, above the **Download, install & restart** button. Each release can be collapsed, and the newest is open.
- The text comes from the GitHub release notes. Sections headed "Files changed", "Verified" or "Verification" are not shown. Up to the 30 most recent releases are listed, with a pointer to the release page for anything older.
- The list appears only while an update is available. If it cannot be fetched, the dialog behaves as before.
- Release notes now open with a one-line subtitle, which the update dialog shows next to the version number.

## 1.21.0 — 2026-10-06

- Scanning now reads each photo's star rating from the file (`XMP:Rating`, the one Lightroom and most programs use), so ratings set in other programs show up in LensLedger. This covers JPEG, HEIC, PNG, WebP and TIFF.
- Your first scan after updating reads every photo once, so ratings already in your files come in.
- When the rating in a file and the one here differ, the one that changed since LensLedger last looked at the file wins. If both changed, yours wins and the next **Write all tags** puts it in the file.
- A rating you clear here stays cleared. A rating that disappears from a file never clears yours.
- **Write all tags** now checks the file's rating first, so a rating you changed in another program since the last scan is not overwritten with the older one held here.
- Fixed: renaming or moving a photo could replace a rating you had set here with the one in the file. The rating you set now follows the photo.
- Lightroom's rejected flag, Windows' own percentage rating, and ratings in RAW, video and separate `.xmp` sidecar files are not read.

## 1.20.0 — 2026-10-04

- **Write all tags** now writes a photo's star rating into the file as an XMP star rating (`XMP:Rating`), so other programs can see it. The `.xmp` sidecar carries it too.
- A photo you have not rated never gets a rating written, so a rating another program put in the file is left alone.
- If you have rated a photo and the file holds a different rating, the file takes yours. The safety copy keeps the old file.
- A photo with a star rating and nothing else is now included when you write all tags.
- Changing a photo's rating makes it get written again on the next **Write all tags**. Unrated photos already written are not rewritten.
- The user manual says ratings are written, and that an unrated photo leaves the file's rating alone.

## 1.19.2 — 2026-10-04

- The meaning-search test no longer assumes which photo is numbered first, so it passes on macOS and Linux as well as Windows. The program itself is unchanged.

## 1.19.1 — 2026-10-03

- The automated checks now compile every program file before a release is built. They had listed only 14 of the 25 modules by name, so a syntax error in any of the other 11 would have gone unnoticed until someone launched the app.

## 1.19.0 — 2026-10-03

- Added star ratings. Rate a photo from one to five stars with the stars under its file name or the 1–5 keys; 0, or the same number again, clears it. With several photos selected, the number keys and a new "Rate selected…" menu rate them all. Rated photos show their stars on the filmstrip, and ratings follow a photo that is renamed or moved.
- Added a Rating filter beside Sort that shows only photos with at least the chosen number of stars. It works with search, dates and People.
- Pressing ? on the main page now lists the keyboard and mouse shortcuts.
- On macOS and Linux, text recognition (OCR) is now shown as Windows only. Folder watching and "Run all scans" no longer try it every pass and record an error for every photo, and those errors are cleared on upgrade.

## 1.18.0 — 2026-10-03

- Videos and camera RAW files are now dated by when they were made, read from the file itself, instead of only from a date in the file or folder name. Video dates cover MP4, MOV, M4V and 3GP; an iPhone video is dated by the local day it was shot rather than the UTC day. RAW dates cover DNG, CR2, CR3, NEF, ARW, ORF, RW2 and RAF. Libraries indexed by an earlier version are re-dated on their next scan.

## 1.17.0 — 2026-10-03

- Added a "Similar photos" search scope. It lists photos that look alike without being the same file: a resized, recompressed or lightly edited copy, or a burst of near-identical shots. Each set is shown together with the largest file first, separated like the sets in "Exact duplicates". A set made only of byte-identical files is left to "Exact duplicates".
- The downloadable ZIP now contains every program file. The ZIPs for 1.13.3 and 1.14.0 held only 14 of the program's 23 modules, so a copy installed from them stopped at startup with "No module named 'console_log'". The in-app updater now refuses a download that lacks any of them.
- Every photo is now given a small visual fingerprint during the library scan. Libraries indexed by an earlier version are fingerprinted on their next scan, which decodes each photo once (about 0.05 seconds for a 12-megapixel JPEG), so a large library takes a while the first time.

## 1.16.0 — 2026-10-03

- In the "Exact duplicates" view, a bar now separates one set of copies from the next in the filmstrip, and each photo is labelled with its place in its set, such as "1 of 2". Previously the sets ran together and there was no way to tell where one ended.

## 1.15.0 — 2026-10-03

- "Trash selected" now shows an "Undo" button for 30 seconds, as trashing a single photo already did. It puts every photo of the batch back in one step. A photo that cannot be put back, because something now sits at its old location or the file is gone, is named in a message and stays in "Trash & restore"; the rest are restored.

## 1.14.0 — 2026-10-03

- Photos are now dated by when they were taken, read from the camera's EXIF data. Files named by a camera or phone, such as `IMG_1234.jpg`, previously had no date at all, so the date filter, the day buttons and Newest/Oldest first did nothing for them. Names such as `IMG_20240704_120000.jpg` and `PXL_20240704_…` are also recognised. Existing libraries pick up the dates on their next scan.
- Added an "Exact duplicates" search scope, also in the menu as "Duplicate photos". It lists photos stored more than once, byte for byte, with each set of copies together and the likely original first, so the extra copies can be selected and moved to the review bin.
- On a new installation, nothing is scanned until a library has been chosen. The automatic folder check previously indexed the Pictures folder (or the home folder) about 30 seconds after the first launch and left a `.LensLedger` folder there, after which the app greeted a new user with "Welcome back" for a library they never picked.
- The user manual now gives the real defaults for folder watching: on, every 5 minutes.

## 1.13.3 — 2026-09-29

- "Find duplicates" on the People page now leaves out text after a comma when comparing names, so people named in the form "Name, Band" or "Name, Role" are no longer paired just because they share the band or role. "Name, Band" and "Name" are now listed as the same name. A "Jr." or "Sr." after a comma still counts.

## 1.13.2 — 2026-09-29

- When a tag write has to go through a working copy (a file whose extension does not match its contents, or a very long file name), the photo that copy is written back over is now always the one being tagged. It was previously taken from the end of the ExifTool command; every existing caller put the photo there, so no file was ever written to the wrong place.

## 1.13.1 — 2026-09-29

- A photo that has had tags written into it is now recognised when it is renamed or moved. Previously the library scan treated it as a deleted photo and a new one, and the photo lost its tags, people, faces and search data.

## 1.13.0 — 2026-09-29

- Added a "Find duplicates" button to the People page. It lists pairs of people who may be the same person — names that differ only in punctuation, accents or an initial, one name contained in the other, a small misspelling, or learned faces that look alike — with a one-click choice of which name to keep.
- A pair marked "Not the same person" no longer appears in the list. People confirmed together in the same photo are never suggested as duplicates.

## 1.12.4 — 2026-09-29

- A photo that is renamed or moved to another folder now keeps its subject, its removed tags and its "Restore last publish" option. The library scan recognised the move but left these behind at the old path, so the subject was cleared and removed tags came back.
- A photo renamed to a different extension, such as a PNG renamed from .jpg to .png, is now treated as its new file type.

## 1.12.3 — 2026-09-29

- Tags can now be embedded in a file whose extension does not match its contents, such as a PNG saved with a .jpg name. These files previously failed with "Not a valid JPG (looks more like a PNG)".
- Tags can now be embedded in a photo whose file name is 243 characters or longer. These photos previously failed with "Error creating file".

## 1.12.2 — 2026-09-29

- LensLedger now answers only requests addressed to `localhost`, `127.0.0.1` or `[::1]`. A web page on another site can no longer reach the local server by pointing its own domain name at this computer (DNS rebinding), so it cannot read pages, photos or the request token.
- "Repair" and the open-folder links on the Publish photos and Scan photos pages check that the path they are given stays inside the current library, using the fully resolved path including links and junctions.
- The old `/people-review` address redirects to `/people/review` carrying only the person number.

## 1.12.1 — 2026-09-29

- Changing only which file types get sidecar files no longer rewrites every photo. When the tags inside a photo are already current, "Write all tags" now only writes or moves aside its sidecar, with no rewrite and no safety copy. Previously, turning sidecars off after using "Both" re-embedded every photo and took a safety copy of each one.

## 1.12.0 — 2026-09-29

- Sidecar (.xmp) files are now chosen per file type. Settings → Metadata publishing replaces "Write mode" with an "Embed tags in photo files" switch (on by default) and a "Sidecar (.xmp) files for" checkbox for each file type. By default only GIF and BMP, which cannot carry embedded tags, get sidecars. Saved "Write mode" choices carry over until the settings are next saved.
- When a file type's sidecar box is off, LensLedger's own sidecar for a photo is moved to the safety copies the next time tags are embedded in that photo. Sidecars written by other programs, and sidecars that another file with the same name also uses, are left in place.
- "Write all tags" lists photos whose file type is set to get neither embedded tags nor a sidecar under "photos were skipped".

## 1.11.0 — 2026-09-29

- "Write all tags", "Publish all" and single-photo publishing now embed tags in PNG, WebP and TIFF files. These formats previously always received a sidecar file instead.
- Keywords and people that other programs stored in PNG, WebP and TIFF files are now read into the library. The next scan reads them once for every photo, and a write reads them first if that scan has not happened yet, so they are kept rather than replaced.

## 1.10.12 — 2026-09-29

- "Write all tags" and publishing now write photos whose file names contain characters outside the Windows code page. These photos previously failed with "No matching files".
- Keywords, names, titles and descriptions containing characters outside the Windows code page are now written exactly. Previously such characters were replaced, usually with "?".
- Photos whose EXIF block points at an image that is not in the file are now written. Previously they failed with "Error reading OtherImageStart data in IFD0". Their tags go into XMP and IPTC, and the EXIF block is left as it was.
- JPEGs whose image data has no end marker get a sidecar file from "Write all tags" instead of failing with "JPEG EOI marker not found". They are listed under "got a sidecar file instead" with the reason.
- "Start LensLedger.cmd" now installs any required Python package that is missing, not only on first launch. Installations made before HEIC support was added now get it, so HEIC photos no longer fail with "cannot identify image file".

## 1.10.11 — 2026-09-27

- The About panel (Navigation menu → "About") now displays correctly on every page. On every page except Settings, the logo overflowed the panel and the text ran together.

## 1.10.10 — 2026-09-27

- Photos whose camera maker notes carry offsets ExifTool cannot verify are now written instead of failing with "MakerNotes offsets may be incorrect (fix or ignore?)". This applies to "Write all tags" and "Publish all" on the Publish photos page, and to publishing a single photo.

## 1.10.9 — 2026-09-27

- "Write all tags" on the Publish photos page no longer fails with "too many SQL variables" in libraries with more than about 32,000 tagged photos.

## 1.10.8 — 2026-09-27

- "Show in folder" now brings the Explorer window to the front on Windows. Previously the folder opened behind the browser, so the button appeared to do nothing. Applies to the enlarged-photo view on the People page, double-clicking a photo, and the folder links on the Scan photos and Publish photos pages.

## 1.10.7 — 2026-09-27

- Publishing, "Write all tags" and "Repair" no longer fail on photos whose filenames are close to the 255-character limit. The safety copy's name is shortened to fit instead of being rejected by the operating system.

## 1.10.6 — 2026-09-26

- Long lines in the LensLedger console window now wrap with their continuation lines indented under the message, so the timestamps stay in a column of their own. The log file is unchanged.

## 1.10.5 — 2026-09-26

- Fixed the "photos were being written when LensLedger stopped" warning on the Scan photos page listing photos that had been written successfully. Every photo written by "Publish people metadata" or by publishing a single photo was reported this way. Those records are corrected when the catalog is next opened, so the false list clears on its own.
- The warning now offers two buttons for writes that really were cut off: "Keep the photos as they are" and "Put back the originals", which restores each listed photo from the safety copy taken just before its write. The warning also shows the full count instead of stopping at 200.

## 1.10.4 — 2026-09-26

- Merged requirements-semantic.txt and requirements-face.txt into requirements.txt. The optional meaning-search and face-location packages are listed there in commented, labelled sections, so the first-launch install still installs only the small base set, and the install buttons in Settings install their own section.

## 1.10.3 — 2026-09-26

- When a restart is refused because a job is still running, the "Restart now" button in the "Server is running … on disk" banner becomes "Stop and restart", and the notice from "Restart server" in the menu shows a "Stop and restart" button. It stops the running job at its next safe point, waits for it, and then restarts. "Update now" and "Restart" in the update panel ask whether to stop the job and continue. Previously the message said to stop the job first, with no control to do so for jobs such as the photo location scan that runs at startup.

## 1.10.2 — 2026-09-26

- Removed two files from the repository that nothing uses: CONVENTIONS.md, a duplicate of the coding-assistant instructions kept for the Aider tool, and an old roadmap notes file. LensLedger itself is unchanged.

## 1.10.1 — 2026-09-26

- Fixed "Restart server", "Restart now" and installing an update leaving LensLedger stopped when it ran in Windows Terminal. The old LensLedger tab now stays open for about five seconds after a restart ("Restarting LensLedger in a new window...") and then closes itself, instead of closing at the moment the new window was being opened, which could take the new window down with it.

## 1.10.0 — 2026-09-26

- Added "🔄 Restart server" to the menu (☰), under "Help & Support". It asks for confirmation, stops LensLedger and starts it again in a new window, and reloads the page once the server is back. It works for every kind of install, and is refused with the name of the job while "Write all tags" or another long job is running.
- Fixed "Restart now" and installing an update sometimes leaving LensLedger stopped. The restart closed the new LensLedger window as well as the old one when Windows gave the new window the old window's process number, so the server never started.

## 1.9.0 — 2026-09-26

- "Write all tags" now records each photo once its tags are written, and a later run skips photos that already carry exactly those tags and have not changed on disk. A run that was stopped, or cut off by a restart, carries on where it left off instead of starting from the first photo. Photos whose tags, people, description or title changed since, photos changed on disk, and a change of write mode are written again. The progress line and the finished message show how many photos were already up to date.
- "Restart now" in the "Server is running … on disk" banner, and installing an update, are now refused while "Write all tags" or any other long job is running. The banner shows which job is still busy and leaves the button available for when it has finished or been stopped.

## 1.8.3 — 2026-09-26

- On the People page, a face in an "Also looks like …" group that is named, marked "Unknown person" or "Not a person", or moved to Trash from its "⛶ Enlarge" view now leaves the group. Previously it stayed ticked, and "Confirm all" then assigned it to the suggested person, overwriting the name just chosen.

## 1.8.2 — 2026-09-26

- "Restart now" in the "Server is running … on disk" banner, and installing an update, now close the old LensLedger window instead of leaving it open. When the window was hosted by Windows Terminal, the old tab previously stayed behind with a "process exited" message.

## 1.8.1 — 2026-09-26

- Trash on the main photo screen now takes the photo out of the film strip and moves to the next one immediately, for both the "Move to Trash" button in the sidebar and the batch "Trash" button. The file is moved into the Review Bin in the background and the "Undo" notice appears once the move has finished.

## 1.8.0 — 2026-09-26

- Scanning now reads keywords from all three keyword fields a photo can carry (XMP subject, IPTC Keywords and Microsoft's keyword list), and the names in its "people in image" field, for JPEG and HEIC files. Previously only the XMP subject list was read, and only for JPEG.
- "Write all tags" on the Publish photos page keeps names already stored in a photo that are not confirmed people in LensLedger, instead of clearing them.
- "Write all tags" no longer doubles keywords and names that were already in the photo.
- The next scan after updating re-reads the tags of photos already in the index once; the photos themselves are not changed.

## 1.7.5 — 2026-09-26

- On the People page, the "Also looks like …" panel now shows a spinning shutter icon next to "Confirming N faces…" and "N confirmed. Looking for more…" after "Confirm all" is clicked, so the wait for the next set of matches is visibly in progress.

## 1.7.4 — 2026-09-26

- Removing deleted files from the index during a photo location scan is much faster. Each deleted file previously took a full pass over the stored face data, so a scan after a large clean-up could sit for a long time near the end.
- The "Photo locations (GPS)" card on the Scan photos page and the console now show progress while deleted files are being removed, instead of staying on the last "Discovered … media files" count.

## 1.7.3 — 2026-09-23

- Fixed automatic folder checking speeding up over time. Each time a check was requested while one was already running, an extra timer was left behind, so checks gradually became more frequent than the interval in Settings. Importing photos requests a check, so this built up in normal use.
- Fixed a requested check being cancelled by the one already running as it finished, which left newly imported photos waiting for the next full interval.

## 1.7.2 — 2026-09-23

- Updating LensLedger now clears old copies of itself, keeping the two most recent so an update can still be rolled back. Every update kept a complete copy of the previous installation and nothing ever removed them, so they built up on disk indefinitely.

## 1.7.1 — 2026-09-23

- Fixed a stray backslash introduced in 1.7.0 in the manual's description of the log folder. It produced a warning that would become a hard error on a future version of Python, stopping LensLedger from starting.
- Creating a database backup now records in the log where it went and how large it is.

## 1.7.0 — 2026-09-23

- The user manual now covers everything added recently: "Fill in missing" and "Re-scan everything" for meaning search, re-reading photos for text, "Write all tags", sidecar files, photo safety copies and their limits, stopping a scan with Ctrl+C, and the `--data-dir` option.
- Added a "Stopping a Scan" section explaining the Pause and Stop buttons and what Ctrl+C does.
- The manual now says where the log file lives and warns that it contains real folder names and photo paths.
- Fixed one manual section being called "Viewing and Editing Metadata" in the app and "Viewing and Editing Photo Metadata" in the written manual.

## 1.6.2 — 2026-09-23

- "Restore last publish" on a photo is now offered only when the safety copy it would restore from still exists. Once a copy had been cleared, the button stayed available and failed when pressed.
- The two safety-copy limits in Settings now say plainly that clearing a copy means that write can no longer be undone.

## 1.6.1 — 2026-09-23

- Fixed the explanatory line under "Auto-classify photos after meaning search" in Settings sitting flush against the left edge instead of lining up under the switch it describes. The page's own security rules were blocking the styling.

## 1.6.0 — 2026-09-23

- Ctrl+C now stops the job that is running and leaves LensLedger open, instead of closing the whole program. Pressing it again within five seconds quits, and pressing it when nothing is running quits straight away.
- The log says which job Ctrl+C stopped and that LensLedger is still running.

## 1.5.1 — 2026-09-22

- Moving photos to the Review Bin, restoring them, and deleting them now record each photo by name. Emptying the Review Bin deletes the file and its database entry together, so until now nothing anywhere recorded what had gone.
- Merging two people, adding or removing people from a group, adding tags in bulk, showing skipped faces again, undoing a batch of review decisions, and exporting or importing the database all now record what they did.
- Setting up meaning search or face detection now records that the install started and whether it succeeded. These can run for up to half an hour and previously said nothing.
- "Write all tags" with nothing to write now says so. It logged the request and then went quiet, which looked the same as a run that had died.
- Fixed a completed photo scan being reported as failed when the note of which library is open could not be saved afterwards. The photos were indexed correctly; only the bookkeeping failed.
- Files LensLedger writes to record settings, libraries and their databases now retry briefly if something else has the file open for a moment, instead of failing outright. Cloud sync and virus scanners cause this.

## 1.5.0 — 2026-09-22

- Added a `--data-dir` option, which keeps settings, safety copies, logs and the record of known libraries in a folder you name. Use it to try something out without touching your real library or its settings.
- Fixed settings, the record of known libraries, safety copies and the auto-import log all being fixed to one location the moment LensLedger started. Anything that pointed elsewhere afterwards still read and wrote the original, so a second instance could change the settings and library list of the first.
- Command-line tools no longer decide which database to use before their options are read.

## 1.4.0 — 2026-09-22

- Every action now appears in the log. Running "Fill in missing" — or any of the other scans and writes — previously produced nothing that named what had been started, so there was no way to tell whether it ran.
- The log names which button started a run. The three meaning-search buttons, and a text-recognition re-read, are now told apart rather than all appearing as a generic scan.
- Actions log their outcome, including when there was nothing to do. A run that finds no work now says so instead of ending in silence.
- Long-running work logs progress and elapsed time, and names every file it could not process along with the reason. Failures are never rate-limited away.
- Automatic background checks are labelled as such, so scheduled work is distinguishable from something started by hand.
- The log no longer breaks on consoles that cannot handle the punctuation it uses, and a log line can never interrupt the work it is describing.
- The log file carries a notice that it contains real folder names and photo paths and should be edited before being shared.
- Added a disk-space check before writing tags across a library. Embedded writes keep a full copy of each photo, so the run now refuses up front if the copies will not fit, naming the shortfall and the alternatives.
- Added retention limits for photo safety copies in Settings under "Metadata publishing": an age limit in days and a total size limit in GB, defaulting to 30 days and 20 GB. Copies past the limits are cleared automatically after each run.
- Added a "Photo safety copies" panel to the Scan your photos page showing how many copies exist, how much space they use, and how much is free, with buttons to clear copies past the limit or clear all of them.
- Writes interrupted by the program stopping are now detected and listed by name, saying whether the original can still be restored.
- Safety copies are now verified by their contents rather than by file size alone.
- Photos stored online only are now refused with an explanation instead of being attempted.
- Fixed settings being read from and written to the wrong location when the data folder was set after startup.

## 1.3.0 — 2026-09-21

- "Write all tags" on the Publish photos page now writes auto-classified tags, the subject, and text found in pictures into photo files, not only the names of people. Previously the embedded write mode, which is the default, wrote names alone and dropped the rest without saying so.
- Anything a file cannot carry is now listed by name under the button, with the reason, instead of being dropped silently. Files that cannot take embedded tags at all are named as having received a sidecar file instead.
- Writing tags across a library now runs in the background with a progress bar and a "Stop writing" button, instead of freezing the page until it finishes.
- Meaning search gained "Fill in missing", which indexes every photo that has no meaning data, including photos an earlier run could not read. Photos that failed once were previously skipped by every later run.
- Meaning search gained "Re-scan everything", which reads every photo again from scratch, including photos already indexed.
- The Scan your photos page now shows a "Missing" count for meaning search — photos with no meaning data at all.
- Text recognition gained "Read photos again that have already been read" on the Scan your photos page, for a deliberate re-run rather than new files only.
- Scans that cannot read a photo now name the file and the reason on the page while the scan is still running, rather than reporting only a count.
- Tags consisting only of punctuation are no longer written into photos.
- Fixed the "Set up meaning search in Settings" and "Set up face detection in Settings" links staying visible on the Scan your photos page after those features were already set up.

## 1.2.1 — 2026-09-14

- Replaced real personal names in release notes and test fixtures with fictional equivalents to protect privacy.
- Replaced real group/organization names in release notes with fictional equivalents.

## 1.2.0 — 2026-09-09

- Moved face detection setup from the Scan Photos page to a dedicated section in Settings, matching the existing meaning search pattern.
- Settings now shows face detection model status, including whether the buffalo_l model is downloaded, its size, and file path.
- The Scan Photos page now links to Settings for face detection setup instead of showing an inline install button.

## 1.1.1 — 2026-09-08

- Fixed meaning search and face detection attempting to process image formats PIL cannot decode (e.g. HEIC when pillow-heif is not installed), which generated thousands of spurious errors.
- Unsupported image extensions are now detected at query time and excluded from scan candidate lists.
- Existing "cannot identify image file" errors for unsupported formats are automatically cleared on startup.

## 1.1.0 — 2026-09-08

- Added EXIF/XMP metadata writeback so scan results (tags, people, OCR text) can be written back to photos for other apps to read.
- Added semantic auto-classification that tags photos with categories (landscape, portrait, food, etc.) using CLIP meaning search embeddings.
- Added XMP sidecar file support as a safer alternative to modifying original photo files.
- Added configurable write mode (embedded, sidecar, or both) in Settings under "Metadata publishing."
- Added "Write tags to photos" batch action on the Publish page that combines semantic tags, people names, and OCR text.
- Added "Classify photos" action on the Publish page to run vocabulary classification on demand.
- Added optional auto-classify after meaning search completes (enable in Settings).
- Updated photo_index.py docstring to reflect metadata writeback capability.

## 1.0.1 — 2026-09-08

- Fixed meaning search errors showing stale paths after files were moved or renamed. Moved files are now re-queued for meaning search indexing at their new location.
- Fixed double backslashes in error message paths displayed in the error dialog.

## 1.0.0 — 2026-09-08

- Folder watcher now chains all scan types automatically: library → OCR → meaning search → face detection. New photos are fully processed without manual intervention.
- Added scan status logging after each scan completes, showing how many photos still need OCR, meaning search, or face detection.
- Clarified the OCR date filter label from "Only since" to "Skip photos before" to avoid confusion with scan status dates.

## 0.99.2 — 2026-09-07

- Fixed folder watcher triggering a library scan while another scan (meaning search, OCR, or face detection) was running, which caused "database is locked" errors.

## 0.99.1 — 2026-09-07

- Fixed model download detection to look in the HuggingFace hub cache instead of the legacy `~/.cache/clip/` directory.
- Model deletion now removes the entire HuggingFace hub repo directory for the model.

## 0.99.0 — 2026-09-07

- Added download buttons to each model on the Settings page so models can be pre-downloaded without running a scan.
- Model downloads run in the background with progress shown in the terminal log and status polling.

## 0.98.3 — 2026-09-07

- Fixed CI test failures caused by model management functions not being patchable in tests.

## 0.98.2 — 2026-09-07

- Model download progress now shows in the terminal log and scan page status when a new model is being downloaded for the first time.
- Meaning search now uses the model selected in Settings instead of always using the default ViT-B-32.

## 0.98.1 — 2026-09-07

- Fixed meaning search setup not being detected after installation: the availability check was cached and never refreshed, so the setup button could reappear or the install could silently fail.
- Install button now shows an error toast if the server rejects the install request (e.g. already installed).

## 0.98.0 — 2026-09-07

- Fixed settings page TOC navigation not scrolling to sections when clicked.
- Meaning search model section now shows whether each model is downloaded and its size on disk.
- Added ability to delete unused downloaded models to reclaim disk space.
- TOC navigation now updates the URL hash for bookmarkable deep links.
- Hash-based navigation on page load now works for all settings sections, not just meaning search.

## 0.97.0 — 2026-09-06

- Added lightbox overlay on the Photo Map page: clicking a marker now shows the photo in a full-screen overlay instead of navigating away.
- Lightbox includes prev/next navigation for browsing all photos at a location.
- Action buttons in the lightbox: "Open in viewer" to see the photo in the main viewer, "View all photos here" to browse nearby photos, and "OpenStreetMap" to see the location on OSM.
- Lightbox closes with the × button, Escape key, or clicking the backdrop.
- Keyboard arrow keys navigate between photos in the lightbox.

## 0.96.3 — 2026-09-06

- Fixed vertical globe drag direction to match physical globe behavior: pulling down now reveals the north pole, pushing up reveals the south pole.

## 0.96.2 — 2026-09-06

- Added an extra globe zoom level before the street view transition, giving a more gradual drill-down.
- Fixed the exit transition from street view returning the globe at too close a distance; the globe now returns at a comfortable altitude showing the earth's curvature.

## 0.96.1 — 2026-09-06

- Fixed street map tiles not filling the full viewport on the initial transition from globe to street view.

## 0.96.0 — 2026-09-06

- Added multi-level zoom from globe down to street-level OpenStreetMap view on the Photo Map page.
- Clicking a cluster on the globe progressively zooms in, revealing more markers at each level.
- At close zoom, clicking a cluster transitions seamlessly to an interactive street map powered by Leaflet and OpenStreetMap tiles.
- Street-level markers cluster dynamically and can be clicked to zoom further or view individual photo details.
- The home button exits street view and returns to the globe at the matching position.
- Street map tiles respect dark mode with an automatic brightness/contrast filter.

## 0.95.1 — 2026-09-05

- Fixed photo markers not appearing on initial page load of the 3D globe map.

## 0.95.0 — 2026-09-05

- Replaced the flat equirectangular photo map with an interactive 3D globe using Three.js, providing accurate geographic representation without the distortions of a flat projection.
- Globe supports drag-to-rotate, scroll-to-zoom, marker clustering, and the same details panel for browsing photos by location.
- Added atmospheric glow effect around the globe edges.

## 0.94.4 — 2026-09-05

- Redesigned README badge layout with two tiers: large for-the-badge style for primary badges (release, tests, license, sponsor) and flat-square for secondary info badges (Python, platform).

## 0.94.3 — 2026-09-05

- Updated release workflow to softprops/action-gh-release v3, fixing the Node.js 20 deprecation warning.

## 0.94.2 — 2026-09-05

- Added GitHub Sponsors badge to the README badge row.

## 0.94.1 — 2026-09-05

- Added GitHub Sponsors funding configuration to enable the Sponsor button on the repository.

## 0.94.0 — 2026-09-01

- A source checkout can now update itself from the update panel. Previously it could only tell you to run `git pull` by hand, which made a git install the one shape with no in-app update path.
- Updating a checkout fetches and checks out the newest release tag, then restarts — no download or tree swap.
- A checkout with unpushed commits or edited files is refused with an explanation, so in-progress work is never checked out from under you.
- Files you added yourself are left alone; only tracked files are touched.

## 0.93.10 — 2026-08-31

- Fixed "Check for updates" menu item not opening the update panel — the URL parameter was never read on page load.

## 0.93.9 — 2026-08-30

- Redesigned scan error dialogs: file paths as selectable header text, buttons in a clean toolbar with proper padding, raw error messages in a monospace code box, and hints as styled callouts.
- Changed "Copy path" to "Copy filename" so the copied text works with Explorer/Finder search after clicking Open folder.
- Removed non-functional link styling from file paths — now plain selectable text.

## 0.93.8 — 2026-08-30

- Redesigned the About LensLedger dialog with a centered logo, polished visual hierarchy, version pill, styled library path card, and project links as individual hoverable cards instead of a plain bullet list.

## 0.93.7 — 2026-08-30

- Changed "Copy path" to "Copy filename" in scan error dialogs so the copied text can be pasted into Explorer/Finder search after opening the folder.
- Removed non-functional link styling from file paths in error dialogs — paths are now plain selectable text.

## 0.93.6 — 2026-08-30

- Fixed group tag picker: dropdown no longer auto-opens when the Edit Person modal loads.
- Added full keyboard navigation to the group picker — ArrowDown/Up to navigate, Enter to select, Escape to close dropdown without closing the modal, Backspace to remove the last tag, Tab to move on.
- Fixed Escape key conflict so pressing Escape with the dropdown open closes only the dropdown, not the entire modal.

## 0.93.5 — 2026-08-30

- Fixed polaroid avatar images overflowing their frames by adding explicit height and overflow clipping.

## 0.93.4 — 2026-08-30

- Renaming a person with many confirmed photos no longer freezes the GUI — JPEG metadata publishing now runs in the background.

## 0.93.3 — 2026-08-30

- Fixed polaroid avatars overflowing card boundaries by removing the rotation transform.

## 0.93.2 — 2026-08-30

- Styled avatar thumbnails as polaroid-style frames with white border, thicker at the bottom, and a subtle tilt.
- Fixed inconsistent avatar sizes by enforcing a fixed 36x36 image area inside each frame.

## 0.93.1 — 2026-08-30

- Added face-cropped avatar thumbnails to group manager cards using server-side face cropping.
- Falls back to full photo thumbnail when no face bounding box is available, or a person icon when no photo exists.

## 0.93.0 — 2026-08-30

- Replaced plain-text groups input in the Edit Person modal with a tag/chip picker that shows existing groups in a dropdown and supports creating new groups inline.

## 0.92.6 — 2026-08-30

- Changed group sidebar icon from megaphone to people silhouette emoji (👥).

## 0.92.5 — 2026-08-30

- Changed group membership highlight from background fill to a thick 4px accent border — clean in both themes.
- Fixed film strip stretching full-width under letter headers; now constrained to natural size.
- Fixed light mode in-group cards using dark brown background that made text illegible.

## 0.92.4 — 2026-08-30

- Entire card now highlights when a person belongs to the selected group, making membership instantly visible at a glance.
- Removed avatar thumbnails from group manager cards — at 48px most photos were illegible as identifiers.
- Removed photo count from cards — irrelevant to group management.
- Moved film strip separator below the letter heading instead of beside it.

## 0.92.3 — 2026-08-30

- Added tooltips to truncated person names and group names on the group manager page so hovering reveals the full text.

## 0.92.2 — 2026-08-30

- Added built-in JPEG repair for corrupt or truncated images on the Publish page.
- Repair button appears next to each failed publishable file, re-saves through Pillow to fix common issues (missing EOI marker, PNG-masquerading-as-JPEG).
- A safety backup is always created before repair; the original is restored if repair fails.
- Preserves EXIF data and JPEG subsampling settings when possible.

## 0.92.1 — 2026-08-30

- Widened the Publish page layout from 900px to 1200px max-width to use more screen space.
- Made failed file paths clickable — clicking opens the containing folder in Explorer/Finder.
- Added responsive styles for mobile screens (smaller padding, font sizes, and logo).

## 0.92.0 — 2026-08-30

- Redesigned the group manager page with photo cards showing representative thumbnails, circular avatars, group badges, and a check indicator.
- Added alphabet jump bar with A–Z links for fast navigation to people by first letter.
- Added film strip separators between letter sections, matching the People Index style.
- Replaced flat checkbox list with a responsive card grid layout.
- Added toast notifications for group operations (create, add, remove, delete).
- Sidebar groups now show an icon, styled member count pill, and hover-reveal delete button.
- Verified in both dark and light themes.

## 0.91.0 — 2026-08-30

- Filtered non-publishable file types (PNG, GIF, BMP, TIFF, WebP) out of the Publish page so they no longer appear as failures.
- Publish pending counts and the publish reminder banner now reflect only files that support embedded metadata (JPEG, HEIC/HEIF).
- Added "Not publishable" badge on Tag Faces cards for non-publishable file types, with a tooltip explaining that tagging still works for search.
- Face detection and tagging still work on all image types — only metadata publishing is filtered.

## 0.90.0 — 2026-08-30

- Added bulk group management page at `/people/groups` for mass-assigning people to groups.
- Left sidebar lists all groups with member counts; selecting a group enables "Add to" and "Remove from" actions.
- Main area shows all people with checkboxes, search filtering by name/alias/group, and select-all.
- Create new groups inline from the sidebar.
- Added "Manage groups" button to the People Index alpha bar for quick navigation.
- New API endpoints: `POST /api/groups/bulk-assign`, `POST /api/groups/bulk-remove`, `GET /api/people/all-with-groups`.

## 0.89.0 — 2026-08-30

- Added publish reminder banner to the Tag Faces page showing how many people and photos have been tagged but not yet published to file metadata.
- Banner includes a "Publish now" link to the Publish page for quick action.
- Banner updates on each load and hides when there is nothing to publish.
- Styled for both light and dark themes.

## 0.88.0 — 2026-08-30

- Added person groups feature: tag people with groups like Family, Friends, Coworkers, or band names.
- Group badges displayed as pills on each person's card in the People Index.
- Group filter dropdown in the alpha bar filters the People Index to members of a selected group.
- Groups are searchable: typing a group name in the People Index search bar filters to group members.
- Searching a group name in the Everything scope returns all photos of people in that group.
- Groups managed from the existing Edit Name modal with a new "Groups" input field.
- Added API endpoints for managing groups: set groups per person, list all groups, delete a group.

## 0.87.0 — 2026-08-30

- Added ability to set a custom card photo for each person on the People Index.
- "Change photo" button on People Index cards opens a photo picker modal showing recent confirmed photos.
- "Set as card photo" button in the viewer's person result bar sets the currently viewed photo as the card image.
- Card photo preference is stored in the database and takes priority over the automatic most-recent selection.

## 0.86.0 — 2026-08-30

- Clickable named face boxes: clicking a named bounding box on a photo opens a corrector popover with "Remove" and "Change to" options.
- Optimistic UI for tag and person chip removal: chips disappear instantly on click instead of waiting for the server round-trip.
- Person picker now prioritizes starts-with matches over contains matches, so typing "Ter" shows "Terri" before "Peters".
- Merged person aliases no longer appear as separate entries in person pickers; typing an old name still finds the primary name with a "(was: …)" hint.
- Person picker alias support added to viewer, faces-review, and people-review pages.

## 0.85.3 — 2026-08-30

- Replaced hand-drawn film strip with a proper 35mm film strip image (v2) for letter section dividers.
- Added image serving support (`web/img/`) for PNG, JPG, and SVG assets.
- Fixed film strip rendering in dark mode using `filter: invert(1)` with `mix-blend-mode: screen`.
- Tightened gap between letter character and film strip divider.
- Pushed action buttons to the far right of the alphabet bar with `margin-left: auto`.

## 0.85.2 — 2026-08-30

- Moved action buttons (people count, Merge people, Tag faces) into the alphabet bar for a compact single-bar layout.
- Removed the separate People Index heading section; the bar now serves as the full header.
- Fixed alphabet bar gap by zeroing parent padding when the bar is present.

## 0.85.1 — 2026-08-30

- Attached alphabet bar flush to the page header with no gap.
- Made film-strip dividers a shorter decorative accent instead of full-width.
- Improved film-strip SVG with darker film-stock colors and clearer sprocket holes.

## 0.85.0 — 2026-08-30

- Added People Index page with direct nav-menu access, alphabet jump bar, and film-strip letter dividers.
- Renamed the section from "People" to "People Index" in nav, heading, page title, and back-links.
- Moved alphabet-bar scroll JS to an external file to comply with Content Security Policy.

## 0.84.0 — 2026-08-30

- Unified all user-facing naming to "People" across URLs, page titles, nav, buttons, and text.
- Added server-side skip tracking for dismissed faces so they stop reappearing across sessions.
- Raised face similarity thresholds from 0.65 to 0.72 to reduce false-positive recycling.
- Added old-URL 301 redirects (`/faces-review` → `/people`, `/people-review` → `/people/review`).
- Added Quick tag mode on the People page: select a person, then click face cards to tag rapidly.
- Added Bulk select mode on the People page: multi-select face cards, then assign all to one person.
- Added clickable face boxes in the photo viewer: hover to see labels, click unnamed faces to tag them.
- Added "Show skipped" button to restore previously dismissed faces when needed.

## 0.83.0 — 2026-08-30

- Added cross-platform support for folder and file picker dialogs: native dialogs on macOS (AppleScript) and Linux (zenity/kdialog), with Windows SetForegroundWindow fix for the browse button appearing behind the browser.
- Added cross-platform library root suggestions for macOS (/Volumes) and Linux (/media, /run/media, /mnt).
- Added OCR platform guard with a clear message when attempted on macOS or Linux.
- Added skip-navigation link for keyboard and screen reader users.
- Added ARIA landmark roles to header and search form.
- Added modal focus management: modals save the trigger element and restore focus on close.
- Made the faces review intro card dismissible with localStorage persistence.
- Added example-based placeholder text for the Meaning search scope.
- Updated README with macOS/Linux quick start, platform badge, and data location table.
- Replaced the bug backlog file with a structured roadmap of remaining work.

## 0.82.6 — 2026-08-30

- Fixed JavaScript syntax error in viewer.js caused by Unicode smart quotes (U+2018/U+2019) introduced during the v0.82.5 inline-style refactor, which broke the entire viewer page.

## 0.82.5 — 2026-08-30

- Hardened image processing: set a 300-megapixel decompression bomb limit instead of disabling Pillow's protection entirely.
- Added SQL column allowlist assertion for face disposition updates, preventing future regression into SQL injection.
- Pinned dependency upper bounds in all requirements files to prevent unexpected breaking changes.
- Moved all inline styles from viewer.js into CSS classes — face box overlay, status colors, guide panel, trash bar, toast visibility.
- Replaced hardcoded hex color literals with CSS custom property classes (status-error, status-warning, status-success).
- Reformatted the Quick Guide panel builder from a single 2000+ character line into readable multi-line code.
- Added logging to five silent exception blocks that previously swallowed errors without any record.
- Replaced inline style margin override in Settings template with a CSS modifier class.

## 0.82.4 — 2026-08-29

- Fixed scan error links not opening — browsers block `file:///` links from `http://` pages. Replaced the broken path links with an "Open folder" button that opens the containing folder in Explorer (or Finder on macOS) via the server.

## 0.82.3 — 2026-08-29

- Fixed scan error links not opening files — browsers block `file:///` links from `http://` pages, so clicking a path in the error list now asks the server to reveal the file in Explorer (or Finder on macOS).

## 0.82.2 — 2026-08-29

- Fixed person aliases (alternate names) not appearing in the name picker on the faces review page, so typing an alias now surfaces the person as expected.

## 0.82.1 — 2026-08-29

- Fixed "database is locked" errors that crashed page requests during heavy face-review activity, caused by the broken-data-stream cleanup running on every database connection instead of only once at startup.

## 0.82.0 — 2026-08-29

- Added a "Who is this?" name picker to the enlarged photo lightbox on the faces review page, so faces can be named directly while viewing the full photo for context instead of having to close the lightbox first.

## 0.81.18 — 2026-08-29

- On startup, previously stuck "broken data stream" scan errors are automatically cleared so those photos get retried with the tolerant JPEG decoder from v0.81.17.

## 0.81.17 — 2026-08-29

- Face detection, meaning search, and image serving now tolerate damaged JPEG streams (e.g. panoramas with invalid SOS parameters) instead of failing with "broken data stream" errors.

## 0.81.16 — 2026-08-29

- Error paths in the scan page error modal now display as full Windows paths and are clickable links that open the file location.
- Added a per-row "Copy path" button to each error entry for quick clipboard access.
- "Copy all to clipboard" now copies full absolute paths instead of relative paths.
- Excluded GIF files from meaning search indexing (OpenCV/Pillow cannot reliably decode them).
- Meaning search no longer retries files that previously failed with a permanent error.

## 0.81.15 — 2026-08-29

- Switched scan progress logging from count-based intervals to time-based (every 10 seconds) so progress always appears during long-running scans regardless of batch size.

## 0.81.14 — 2026-08-29

- Each scan phase now identifies itself in the terminal log (e.g., "Photo locations:", "Text recognition (OCR):", "Meaning search:", "Face detection:") instead of generic "Scan started" / "OCR started".
- Each phase logs its total item count at the start so you can see work is happening even for small batches.
- Lowered progress intervals so updates appear more frequently during scans.

## 0.81.13 — 2026-08-29

- Excluded GIF files from face detection to prevent OpenCV 5.0.0 stderr spam from undecodable GIF color tables.

## 0.81.12 — 2026-08-29

- Added periodic progress logging to the terminal for all scan types (library scan, OCR, meaning search, face detection) so the console shows what each scanner is doing, not just "started" and "complete".

## 0.81.11 — 2026-08-29

- Removed unnecessary text truncation from the lightbox file path display; the full path is now always visible.

## 0.81.10 — 2026-08-29

- Fixed garbled file path display in the faces review lightbox caused by CSS `direction: rtl` reordering slashes and dashes via the Unicode bidirectional algorithm.

## 0.81.9 — 2026-08-29

- Fixed faces resurfacing as unidentified when the same person appears multiple times in one photo (e.g. composite/collage photos). Identification is now tracked per face embedding, not per person-per-photo.
- Added `person_id` column to `face_embeddings` so each detected face independently tracks its identification, eliminating the structural limitation where only one face per person per photo could be linked.
- Existing confirmed and suggested face links are automatically backfilled on database upgrade (schema v13).

## 0.81.8 — 2026-08-29

- Added live progress bar to the Publish photos page that updates in real time as each photo is processed, showing count and percentage instead of a static "Starting publish" message.

## 0.81.7 — 2026-08-29

- Fixed confirmed faces resurfacing as unidentified when a person was added from the photo viewer instead of the faces-review page.
- Fixed unidentified-face counts on the search page and scan-photos stats including faces already marked as "unknown person."

## 0.81.6 — 2026-08-29

- Added "Report an issue" button to the Help & Support menu that opens a GitHub issue pre-filled with diagnostics and recent log lines for easier troubleshooting.

## 0.81.5 — 2026-08-29

- Enlarged photo lightbox now shows the photo's file path and a "Show in folder" button to reveal it in Explorer/Finder.

## 0.81.4 — 2026-08-29

- Publish page now shows which photos failed and why, instead of just a count mismatch.
- Server log now records every photo written with the names tagged, plus explicit messages for skipped and failed photos.

## 0.81.3 — 2026-08-29

- Made the "Current library" path in the hamburger menu clickable, linking to the Photo libraries section in Settings.

## 0.81.2 — 2026-08-29

- Moved Dev tools link from the Navigation section to its own "Advanced" section in the hamburger menu, matching the WaxFrame Professional menu layout.

## 0.81.1 — 2026-08-29

- Fixed test suite corrupting the user's library-state.json by writing test library paths to the real config file instead of a temp copy.
- Deleted stray empty photo_index.db left behind by a previous test run.

## 0.81.0 — 2026-08-29

- Improved "Confirm all remaining" to stop iterating when the centroid is stable instead of drip-feeding a few auto-confirms per round indefinitely.
- After confirm-all stops early, remaining borderline faces are now loaded for human review instead of showing a done status.

## 0.80.1 — 2026-08-29

- Removed duplicate title from GitHub release notes — release notes files no longer start with an H1 heading that duplicated the release title GitHub already displays.
- Updated release workflow to extract release title cleanly from the tag.
- Updated CLAUDE.md release notes instructions to match WaxFrame Pro's convention.

## 0.80.0 — 2026-08-29

- Added dev tools page with password-protected screen overrides for testing first-run, reconnection, and library picker flows without changing real library state.
- Added dev tools link to the hamburger navigation menu.

## 0.79.1 — 2026-08-29

- Fixed path comparison in reconnection detection that failed on CI when library paths were resolved differently across environments.

## 0.79.0 — 2026-08-29

- Added "Welcome back" reconnection screen when a library's folder can't be found (drive unplugged, folder moved) — replaces the scary first-run setup screen that made users think they'd lost their data.
- Added library picker page shown at startup when multiple libraries exist and the "Ask which library to open at startup" setting is enabled.
- Added "Ask which library to open at startup" toggle to the Photo libraries section of Settings.

## 0.78.0 — 2026-08-29

- Added live progress indicator for "Confirm all remaining" in People review — a spinning animation and round-by-round count replace the old static "this may take a moment" text.

## 0.77.1 — 2026-08-28

- Added a "Retry" button when naming a face fails due to catalog busy, so users don't have to re-type the person's name.

## 0.77.0 — 2026-08-28

- Added persistent log file (`LensLedger.log`) that captures all activity to disk — scans, imports, people review, publishes, and renames — so troubleshooting is possible even after the terminal is closed.
- Added console logging for person rename operations, showing name changes, alias updates, and how many photos were updated.
- Converted all People review and Publish console output to use the unified logger with timestamps.
- Log file location is now shown on the Settings page.
- Log file rotates automatically at 5 MB with one backup kept.

## 0.76.3 — 2026-08-28

- Hidden the redundant "Confirm all" button when "Confirm all remaining" is available — only one confirmation action shows at a time to avoid confusion.

## 0.76.2 — 2026-08-28

- Updated all user-facing references from "Name faces" and "Review people" to "People review" — Quick guide, Scan photos metrics, user manual, page titles, and button labels.
- "People to review" metric on Scan photos now links to the consolidated People review page instead of the old Review people page.

## 0.76.1 — 2026-08-28

- Fixed accuracy tracking for People Review confirmations — naming a face via the single-face endpoint now correctly records a review action, so accuracy percentages display properly instead of showing -1%.

## 0.76.0 — 2026-08-28

- Renamed "Name faces" to "People review" throughout the app — nav, page title, header, manual, log messages.
- Removed "Review people" from the navigation menu (page still accessible by URL).
- Changed "Confirm all remaining" threshold from 25 confirmed + 75% cohesion to 10+ confirmed with 100% accuracy — based on analysis of real review data showing the system is correct from the very first suggestion for 55 out of 58 people.
- Added progress feedback in match group headers: "5/10 confirmed — keep going" → "ready to confirm all" so users know when to stop reviewing and let the system take over.
- Updated user manual: consolidated two-stage workflow into a single "People review" section with "When to stop" guidance.

## 0.75.0 — 2026-08-28

- Added recognition accuracy percentage to People gallery cards on the search page, calculated from review history (confirmed vs. rejected/corrected suggestions).
- Added "Recognition accuracy" and "Confirm all remaining" sections to the user manual explaining how face recognition works, what accuracy means, and the matching thresholds.
- Removed cohesion-based "confidence" display from Name Faces match group headers — the internal threshold is still used for the "Confirm all remaining" button, but the user-facing label was misleading.
- Fixed cycling bug where unchecked faces in "Also looks like" groups reappeared indefinitely after confirming a batch.

## 0.74.0 — 2026-08-28

- Added recognition confidence percentage to match groups (e.g. "87% confidence").
- Added "Confirm all remaining" button that appears when confidence is 75%+ and at least 25 faces are confirmed — one click confirms every remaining match server-side.
- Match group headers now show confidence alongside auto-confirmed counts.

## 0.73.0 — 2026-08-28

- Added dedicated "Publish photos" page for controlling when JPEG metadata is written.
- Moved metadata publishing out of the Name faces flow — confirming faces now only updates the database.
- Added `published_at` tracking to `asset_people` so the publish page knows what needs writing.
- Added nav link for Publish photos between Review people and Photo map.

## 0.72.1 — 2026-08-28

- Metadata publishing now logs progress every 25 photos (e.g. "Published 'Name' — 25/199") instead of staying silent until all photos are done.
- Publishing no longer holds the database connection for the entire run — each photo opens and closes its own connection, so naming a new person or other operations aren't blocked while a large batch publishes.

## 0.72.0 — 2026-08-28

- High-confidence matches (similarity ≥0.75) are now auto-confirmed without review; only borderline matches (0.65–0.75) are shown for manual review. The match group header shows how many were auto-confirmed alongside the review count.
- Metadata publishing (ExifTool JPEG writes) is now deferred until the matching chain is exhausted, so the interactive confirm-and-find-more loop runs at database speed instead of waiting for file I/O on every batch.

## 0.71.0 — 2026-08-28

- Match groups now show up to 200 faces per round instead of 50, and confirm the entire batch in a single server request instead of one HTTP call per face. Combined with continuous replenishing, this makes it practical to clear thousands of photos of one person in minutes.

## 0.70.1 — 2026-08-28

- Name Faces log messages now show the full relative path instead of just the filename, making it easier to locate photos in the library.

## 0.70.0 — 2026-08-28

- "Also looks like" match groups on Name Faces now continuously replenish: after confirming a batch, the system searches for more matches using a centroid built from all confirmed faces for that person, and keeps going until no more are found. This lets you clear out hundreds of photos of one person in a single flow without leaving the page.

## 0.69.0 — 2026-08-28

- Added "Trash photo" button to the enlarged photo lightbox on Name Faces, so photos can be trashed directly while reviewing them full-size.

## 0.68.1 — 2026-08-28

- Name Faces now randomly samples from all unidentified faces instead of always showing the most recently scanned ones, so each visit surfaces different people from across the entire library.
- Increased the diversity sampling pool from 500 to 2,000 faces for better variety in large libraries (small libraries still load everything).

## 0.68.0 — 2026-08-28

- Added scroll-wheel zoom and drag-to-pan to the enlarged photo lightbox on both the Name Faces and People Review pages, making it possible to zoom in on background faces before deciding who they are.
- Zoom controls (level indicator and reset button) appear automatically when zoomed past 1x.
- Triple-click toggles between 1x and 3x zoom, matching the main viewer behavior.

## 0.67.0 — 2026-08-28

- Lowered face suggestion threshold from 0.76 to 0.70 and margin from 0.04 to 0.02, generating significantly more People Review suggestions from named faces.
- "Also looks like" matches when naming a face now searches 50,000 faces (was 4,000) with a lower similarity bar (0.65 vs 0.76), surfacing up to 50 matches instead of 16.
- Name Faces page now excludes faces that already have pending suggestions in People Review, avoiding duplicate work.
- Unidentified face counts now exclude faces with pending suggestions, giving a more accurate picture of remaining work.

## 0.66.1 — 2026-08-28

- "Checking for more matches" screen now shows a spinner animation and explains what's happening, instead of looking frozen.
- After learning completes, the header briefly shows what was found (e.g. "Found 42 new suggestions, 3 auto-confirmed") before loading the next batch.
- The face learning process now logs to the terminal: profile count, suggestion count, and auto-confirmed count.

## 0.66.0 — 2026-08-28

- Review People header now shows how many unidentified faces remain alongside the existing suggestion counts.
- When People Review finishes but unidentified faces remain, a large "Name faces (N)" button routes to the Name Faces page instead of sending users back to the home page.

## 0.65.4 — 2026-08-28

- Terminal log labels now match their source page: `[People review]` for Review People decisions, `[Name faces]` for Name Faces naming.

## 0.65.3 — 2026-08-28

- Name Faces page now logs to the terminal when a face is named, including "Also looks like" match confirmations.

## 0.65.2 — 2026-08-28

- Review People terminal logging now prints each entry in real time as each photo's metadata is written, instead of batching all log entries at the end.

## 0.65.1 — 2026-08-28

- Review People thumbnails now fall back to the full photo when a face crop is unavailable (faces imported without bounding box data), instead of showing a dark empty box.

## 0.65.0 — 2026-08-28

- Redesigned Review People page with compact face crop thumbnails instead of large full-photo cards, fitting ~60 faces on screen at once for much faster bulk review.
- Click any thumbnail to toggle confirmed/rejected. Enlarge button opens a lightbox with the full photo, filename, date, and correction options.
- Raised batch limit from 8 to 200 suggestions per person.
- Added terminal logging for all people review decisions, labeled `[Name faces]`, showing the action and filename for each confirm, reject, correction, or disposition.

## 0.64.3 — 2026-08-28

- Updated the Name faces intro text, user manual, and Quick guide to explain the recommended two-stage workflow: name a handful of people (5–10), then go to Review people where LensLedger suggests matches across the whole library.
- Face detection completion message now directs users to "Name a few people" then "Review people" instead of the unclear "Find more matches" phrasing.

## 0.64.2 — 2026-08-28

- "Also looks like" match thumbnails now have an Enlarge button below each photo, so you can view the full image in the lightbox before deciding whether to confirm or reject a blurry or ambiguous match.

## 0.64.1 — 2026-08-28

- Name faces page now shows more diverse faces instead of repeating the same person. Raised the diversity sampling threshold from 0.72 to 0.78 to close a gap where similar faces would slip past the diversity filter but not be similar enough for the "Also looks like" auto-grouping.

## 0.64.0 — 2026-08-28

- Auto-import now triggers a library scan 5 seconds after importing new photos, so they get indexed immediately instead of waiting for the next folder watcher cycle.
- "Run all scans" button now resets to its original text after the scan completes (was stuck on "Starting scan...").
- "Run all scans" now logs start and completion to the console with "(manual)" label to distinguish from automatic background scans.
- Overview stats on the Scan page now have tooltips explaining what each number means.
- Face detection model loading no longer dumps raw debug output to the console (Applied providers, model ignore, find model, set det-size lines).
- Renamed "Ingested" to "Imported" in auto-import stats, status page, and console output.

## 0.63.7 — 2026-08-28

- The auto-import status and page say "Imported" instead of "Ingested".

## 0.63.6 — 2026-08-28

- Auto-import now matches existing folders by date prefix — if `2026_08_22 - Beach Day` exists, new photos for that date go there instead of creating a bare `2026_08_22` folder.
- Auto-import now skips files that already exist at the destination with the same name and size instead of creating `_1` copies.

## 0.63.5 — 2026-08-28

- Auto-import no longer scans the entire destination library for duplicates — it just imports files and handles filename collisions with a numeric suffix. Startup is now instant instead of spending minutes hashing 50K+ photos.
- Auto-import errors during processing are now logged to the console instead of being silently swallowed.
- Auto-import now logs cloud-only placeholder files that were skipped (Dropbox smart sync files not yet downloaded).
- Auto-import now logs files still uploading and reports candidate count before processing.
- Removed duplicate-tracking stats from the auto-import status page.

## 0.63.4 — 2026-08-28 (superseded)

- Auto-import now caches the destination file index across cycles instead of rehashing all library photos every check — first run logs progress, subsequent checks are near-instant.
- Auto-import now logs cloud-only placeholder files that were skipped (Dropbox smart sync files not yet downloaded).
- Auto-import now logs files skipped because they are still uploading.
- Auto-import errors during processing are now logged to the console instead of being silently swallowed.
- Auto-import now reports how many candidate photos it found before processing.

## 0.63.3 — 2026-08-28

- Auto-import now fires first on startup (5 seconds) before folder watcher (30 seconds) so new photos are imported before the scan runs.
- Suppressed raw diagnostic output from scans and OCR in the console window — only the clean timestamped `console_log` lines appear now.

## 0.63.2 — 2026-08-28

- Meaning search errors now show the actual reason an image failed (e.g. "cannot identify image file", "truncated JPEG") instead of the generic "Image could not be encoded by the meaning-search model."
- Unindexed images with no stored error now show "Not indexed — no error recorded. Try rebuilding the meaning index." instead of the same generic message.

## 0.63.1 — 2026-08-28

- Settings TOC links now scroll sections to the correct position below the sticky header.

## 0.63.0 — 2026-08-28

- Settings page now has a sticky left-hand table of contents with scroll-spy highlighting.
- Added auto-import toggle and check interval to the Settings page, with a link to the full auto-import configuration page.
- Folder watching now defaults to enabled with a 5-minute interval (was disabled, 30 minutes).
- Both folder watching and auto-import now fire their first check immediately on startup instead of waiting for the full interval.
- Toast notifications are now readable in light mode (was white text on pale beige).
- Nav menu now shows the full library path instead of just the folder name.

## 0.62.2 — 2026-08-28

- Auto-import now logs each file individually as it's imported, skipped as duplicate, or errored — plus "no new photos found" when a check comes up empty.

## 0.62.1 — 2026-08-28

- Console timestamps now use 12-hour format with date (e.g. `[2026-08-28 01:14:08 PM]`) instead of 24-hour time only.

## 0.62.0 — 2026-08-28

- Console window now shows timestamped activity: scan progress, OCR, face detection, meaning search, folder watcher checks, and auto-import results.
- Startup banner now shows current library, database path, and active background services.

## 0.61.0 — 2026-08-28

- Renamed "Auto-ingest" to "Auto-import photos" across the entire application (nav menu, page title, manual, docs).
- Added configurable check interval (5 minutes to 24 hours) to the auto-import page — previously hardcoded at 10 minutes.
- Old `/auto-ingest` URL redirects to `/auto-import` so bookmarks still work.

## 0.60.0 — 2026-08-28

- Settings page now shows the actual database path for the current library, not just the general application data folder.

## 0.59.2 — 2026-08-28

- User Manual now opens in a new browser tab so it can be viewed side-by-side with LensLedger.

## 0.59.1 — 2026-08-28

- Fixed CI test failure caused by Windows short path name mismatch in library path assertions.

## 0.59.0 — 2026-08-28

- Changed default database location: databases now live inside the library in a hidden `.LensLedger` folder (e.g. `Photos\.LensLedger\LensLedger-Photos.sqlite3`). The index travels with the photos — copy the folder to another drive and everything comes with it.
- Database filename convention is `LensLedger-{folder name}.sqlite3` so displaced files are self-identifying.
- Added "How libraries work" explanation to the User Manual, Quick guide, and onboarding page: one library = one root folder, each library has its own separate database, no shared master database.
- Existing libraries with databases in AppData continue to work unchanged.

## 0.58.0 — 2026-08-28

- Added in-app User Manual page at `/manual`, accessible from the navigation menu under Help & Support.
- Covers all 16 sections: getting started, library management, scanning, searching, viewing metadata, people and faces, photo map, auto-ingest, publishing, review bin, batch editing, database and backups, settings, keyboard shortcuts, supported formats, and advanced configuration.

## 0.57.2 — 2026-08-28

- Added comprehensive user manual at `docs/user-manual.md` covering all features: library management, scanning, search, metadata editing, people and faces, photo map, auto-ingest, publishing, review bin, batch editing, database operations, settings, keyboard shortcuts, supported formats, and advanced configuration.

## 0.57.1 — 2026-08-28

- Added library management section to the Quick guide covering adding libraries, switching, relocating, and database location choices.

## 0.57.0 — 2026-08-28

- Fixed folder browse dialog appearing behind the browser window by making it open as a topmost window.
- Added ability to add a new library without immediately starting a scan, so libraries can be registered even while another scan is running.
- Added database location choice: users can now store the database inside the photo library folder (useful for external drives) instead of the default application data folder.
- Added "Relocate" feature for libraries, allowing users to move a library from one location to another (e.g. USB drive to hard drive) while keeping the existing database and index.

## 0.56.0 — 2026-08-18

- Fixed auto-ingest page layout so Browse buttons align inline with their Source/Destination folder input fields instead of wrapping below them.
- Added a "Run now" button to the auto-ingest page that triggers an immediate pipeline run without needing to enable the periodic auto-ingest timer.

## 0.55.1 — 2026-08-18

- Added the "restart now" version banner to all pages — previously only the viewer detected when a newer version was on disk and offered a one-click restart; now every page (Settings, Scan, Map, Auto-ingest, Name faces, Review people) shows the same banner and restart button.

## 0.55.0 — 2026-08-18

- Added a consistent About panel across all pages — version, tagline, current library path, and developer project links are now shown in a unified overlay accessible from the navigation menu on every page.
- Added keyboard and mouse shortcuts table to the viewer's Quick Guide panel, covering arrow-key navigation, double-click to reveal, triple-click to zoom, click-drag to pan, Ctrl/Shift-click for batch and range selection, and Escape to close.

## 0.54.0 — 2026-08-17

- Added active-page highlighting in the navigation menu — the current page is visually marked with an accent border and bold text.
- Added current library name and full path to the bottom of the navigation menu on every page.
- Settings library list now shows the full folder path instead of just the leaf folder name.
- Added confirmation dialogs before switching or removing a library in Settings.
- Added explanatory text to the database export/import section in Settings.
- Added tooltip to the OCR "Only since" date field explaining its purpose.
- Fixed map empty-state link to point to the scan page instead of the home page.

## 0.53.0 — 2026-08-17

- Moved camera upload auto-ingest from a settings section to its own dedicated page (`/auto-ingest`) with status dashboard, activity log, and clear documentation.
- Added configurable date sorting template with live preview and placeholder reference (`{year}`, `{month}`, `{day}`, `{hour}`, `{minute}`).
- Override rules are now clearly documented as optional filename-based overrides, with help text explaining how they interact with the date template.
- Added Auto-ingest link to the navigation menu.
- Added dedicated `/api/ingest/save` endpoint for saving ingest configuration independently from general settings.

## 0.52.0 — 2026-08-17

- Fixed settings page CSS: nav menu panel was unstyled, rendering the logo at full native size and links as raw text.
- Moved meaning search setup from the scan page to the settings page: the "Set up meaning search" button on the scan page now links to Settings, where users can install the model software with progress feedback and choose their preferred CLIP model.
- Added install status polling, progress bar, and install button to the Settings page "Meaning search model" section.

## 0.51.1 — 2026-08-17

- Updated backlog document: all 7 planned features are now implemented and shipped (v0.48.0–v0.51.0).

## 0.51.0 — 2026-08-17

- Added camera upload auto-ingest pipeline: automatically scan, tag, and sort new photos from a camera upload folder (e.g. Dropbox Camera Uploads) into an organized collection.
- Sorting uses configurable rules with template-based destination paths (`{year}/{month}/{day}` etc.). Unmatched photos use a default date-based pattern.
- Duplicate detection using content hashing prevents the same photo from being ingested twice.
- Partial upload protection: files are checked for stability (size unchanged after delay) before processing.
- All actions are logged to `ingest-log.json` for auditability.
- Never deletes originals — files are moved from source to destination.
- Added `/api/ingest/status` and `/api/ingest/log` endpoints for monitoring.
- Pipeline state is saved in settings and restored on server restart.

## 0.50.0 — 2026-08-17

- Added automatic folder watching: LensLedger can now periodically check for new, changed, or moved files without a manual scan. Configurable via the Settings page with an adjustable interval (minimum 5 minutes, default 30).
- The watcher uses scheduled incremental scans rather than filesystem notifications, avoiding false events from cloud-synced folders (OneDrive, Dropbox placeholders).
- Watcher state is saved in settings and restored on server restart.
- Added `/api/watcher/status` endpoint for monitoring watcher state.

## 0.49.0 — 2026-08-17

- Added folder rename and move resilience using content-hash reconciliation. When files are moved or renamed within a library, LensLedger now matches them by content fingerprint instead of deleting the old record and creating a new one, preserving all enrichment data (tags, people, face embeddings, OCR text, review history).
- Added content hashing during library scans: a fast fingerprint (SHA-256 of the first 8 KB + file size) is computed for each file and stored in the database.
- Added stable database filenames: library root paths are now mapped to database files in `library-state.json`, so renaming a library root folder no longer creates a new empty database.
- Added a `library_metadata` table to the database schema for persistent library identification.
- Bumped database schema to version 12 with the new `content_hash` column and `library_metadata` table.

## 0.48.0 — 2026-08-17

- Added a global Settings page accessible from the navigation menu, providing a central place to configure all LensLedger behavior.
- Added photo library management UI: view known libraries, switch between collections without restarting, add new libraries via folder browser, and remove libraries from the list.
- Added configurable scan preferences: OCR worker threads, OCR batch size, and meaning search batch size.
- Added meaning search model selection: choose between ViT-B-32, ViT-B-16, and ViT-L-14 CLIP models with different quality/speed tradeoffs. Changing the model re-indexes on the next meaning search run.
- Added display preferences: configurable photos per page, default sort order, and filmstrip thumbnail size.
- Added folder watching configuration: toggle automatic file detection and set the check interval.
- Added camera upload auto-ingest configuration: enable/disable, set source and destination folders, and define sorting rules.
- Added database export: creates a portable ZIP archive containing the SQLite database, face data, and a manifest with library metadata.
- Added database import: restore from a LensLedger export ZIP, with automatic path remapping if the library root changed and a pre-import backup of the existing database.
- Extended semantic_index.py to support multiple CLIP models (ViT-B-32, ViT-B-16, ViT-L-14) instead of only ViT-B-32.

## 0.47.1 — 2026-08-17

- Added comprehensive backlog document covering planned features: global settings page, folder rename resilience, multiple collections, database import/export, meaning search improvements, growing collection handling, and camera upload auto-ingest pipeline.

## 0.47.0 — 2026-08-17

- Made scan error counts clickable across all scan types — clicking the Errors metric now opens a modal showing which files failed and why.
- Added error visibility to the photo locations scan: errors are now stored per-file in the database, retrievable via a new `/api/library/errors` endpoint, and clickable in the UI.
- Added error visibility to the meaning search scan: failed files are now tracked with a `semantic_error` column, retrievable via a new `/api/semantic/errors` endpoint, and clickable in the UI.
- Fixed the "66 remaining" mystery in meaning search: files that the model cannot encode are now correctly counted as errors rather than remaining, so the Remaining count reaches 0 when the scan is truly done.
- Improved completion messages across all scan types to mention error counts and direct the user to click the Errors metric for details.
- Improved the "Run all scans" completion message to report total errors across all sub-scans.

## 0.46.0 — 2026-08-17

- Unified the navigation menu across all five pages — every page now shows the identical hamburger menu with the same items in the same order.
- Menu order now reflects the user workflow: Home, Scan photos, Name faces, Review people, Photo map.
- Added the hamburger menu to the Scan photos and Photo map pages, replacing the old quick-nav link bar.
- Added Quick guide, Check for updates, and Copy diagnostics to sub-page menus (redirects to the home page for panels that live there).
- Slightly enlarged the menu logo from 32px to 40px.

## 0.45.7 — 2026-08-17

- Renamed "Information already in this photo" to "Capture details" in the sidebar and quick guide.
- Thickened the filmstrip selection border from 4px to 5px for better visibility.

## 0.45.6 — 2026-08-17

- Left-aligned header and content on People Review and Name Faces pages to match the main viewer layout — menu, logo, version, and theme toggle are now in the same position on every page.
- Added "Home" link to the main viewer menu for consistency with sub-pages.
- People Review photo grid now uses auto-fill columns, fitting more review cards on wider screens instead of a fixed 4-column layout.

## 0.45.5 — 2026-08-17

- Replaced small text chevrons (‹ ›) on photo navigation buttons with properly sized SVG arrows, centered inside larger 48px circular buttons.

## 0.45.4 — 2026-08-17

- Renamed "Open photo library" to "Open photo library on disk" for clarity.
- Moved "Check for updates" from the Tools section to Help & Support.
- Fixed small emoji icons for trash (🗑) and update (⬆) buttons by adding variation selectors for consistent sizing across platforms.

## 0.45.3 — 2026-08-17

- Removed the "Find more matches" button from both Name Faces and People Review pages — learning now happens automatically when the review queue empties, so the manual button was redundant and confusing.
- Updated the Name Faces intro text to explain the automatic workflow instead of referencing the removed button.

## 0.45.2 — 2026-08-17

- Renamed "Photo library" to "Home" in the sub-page menu navigation, matching WaxFrame's convention and reflecting that the photo library page is the app's main landing page.

## 0.45.1 — 2026-08-17

- Trash button on review cards now uses a red danger background with a clean SVG trash can icon, making it visually distinct as a destructive action in both light and dark modes.
- Brightened the "Face being checked" label in light mode — uses the same golden yellow as dark mode instead of a muted olive tone.

## 0.45.0 — 2026-08-17

- Name Faces now shows a diverse variety of people instead of repeating the same person — uses greedy diversity sampling to pick one representative face per visual cluster.
- Auto-learns after the review queue empties on both Name Faces and People Review pages, so the system finds more matches without needing to click "Find more matches" manually.
- Name Faces transitions to a "Ready for People Review" prompt when learning generates new suggestions, guiding the user to the next step in the workflow.
- People Review automatically re-learns and reloads when the last suggestion is reviewed, continuing the review cycle until no more matches are found.

## 0.44.1 — 2026-08-17

- Fixed enlarge and trash button text color in light mode — now uses theme text color so buttons are readable against both light and dark backgrounds.
- Replaced the 🗑 emoji trash icon with "✕ Trash" text label to match the "⛶ Enlarge" button style.

## 0.44.0 — 2026-08-17

- Added consistent single-click enlarge button across all review pages — faces review now has the same ⛶ Enlarge button that people review already had.
- Double-click on any photo now reveals the file in Explorer (Windows), Finder (macOS), or the file manager (Linux) instead of enlarging or zooming.
- Triple-click on the main viewer photo toggles the 3× zoom that double-click previously controlled.
- Added trash button (🗑) to both people review and faces review cards, with confirmation prompt and undo toast.

## 0.43.23 — 2026-08-17

- Fixed About button on people review and name faces pages showing "undefined" version and tagline by adding missing bootstrap data.
- Converted menu sections to collapsible `<details>` groups matching the WaxFrame Professional pattern — Navigation opens by default, other sections are collapsed.
- Widened menu panel from 300px to 320px to match WaxFrame.

## 0.43.22 — 2026-08-17

- Fixed review card text layout: filenames, folder descriptions, and confidence percentages now all display fully instead of being truncated or squeezed out on narrow cards.

## 0.43.21 — 2026-08-17

- Fixed "This photo contains ..." button text being cut off on people review cards — long person names now wrap to a second line instead of being truncated.

## 0.43.20 — 2026-08-17

- Fixed "invalid request token" error after server restart — pages now auto-reload to get a fresh session token instead of showing a cryptic error message.

## 0.43.19 — 2026-08-17

- Redesigned main menu as a full-height slide-out panel with branded header, section labels, dividers, and badge counts — consistent with the navigation pattern used in WaxFrame Professional.
- Menu now includes a dimmed backdrop overlay, close button, and smooth slide animation.
- Applied the new menu layout to all three pages that use it: photo library, people review, and name faces.

## 0.43.18 — 2026-08-17

- Fixed people review "Save & publish" failing when the batch contained non-publishable file types (PNG, etc.) — review decisions are now recorded for all photos, and metadata publishing is skipped gracefully for unsupported formats.
- Fixed "This photo contains ..." button label being cut off on narrow review cards — long names now truncate with an ellipsis.

## 0.43.17 — 2026-08-17

- Removed the "Report on GitHub" link from the scan error modal — known errors are explained in-place and don't need a bug report.
- Added a "Help & support" link to the main menu on all pages (photo library, people review, name faces) that opens the GitHub issues page for general support and bug reporting.

## 0.43.16 — 2026-08-17

- Enhanced the scan error modal with human-readable explanations for common errors, a "Copy all to clipboard" button, and a "Report on GitHub" link that pre-fills an issue with version and error details.
- Added the app version to the scan page bootstrap data so error reports include the version number.

## 0.43.15 — 2026-08-17

- Added a centered loading indicator with spinner on the Name faces page so users see "Loading faces..." while the initial batch loads, instead of a seemingly empty page.

## 0.43.14 — 2026-08-17

- Fixed HEIC/HEIF photos not displaying in the lightbox preview on Name faces, Review people, Photo map, and asset detail pages. The server now converts HEIC/HEIF images to JPEG before serving them to the browser.

## 0.43.13 — 2026-08-17

- Cleaned up restart experience: no more "Starting LensLedger..." preamble; console shows the normal banner on fresh start and "new version loaded" on restart.
- Restart no longer opens a duplicate browser tab — the existing tab auto-reloads to the new version.

## 0.43.12 — 2026-08-17

- Standardized headers on the Name faces and People review pages to match the main photo library layout.
- Added hamburger menu button for navigation instead of inline quick-nav links.
- Moved version badge next to the logo/title, theme toggle to the far right, and unidentified count next to it.

## 0.43.11 — 2026-08-17

- Removed the duplicate "Loading LensLedger..." message — the .cmd "Starting LensLedger..." is sufficient.
- Fixed the `--restarted` flag being concatenated into the file path instead of passed as a separate argument, which broke restart on paths with spaces.
- The browser-tab close reminder now appears inside the startup banner only on restart, not as a separate line.

## 0.43.10 — 2026-08-17

- Metadata publishing (people tags and descriptions) now works for HEIC and HEIF images, not just JPEGs.

## 0.43.9 — 2026-08-17

- The "close the previous browser tab" reminder now only appears on restart, not on every normal startup.

## 0.43.8 — 2026-08-17

- Fixed blank console window on restart: the server's stdout was being sent to the updater's log file instead of the console because `stdin=subprocess.DEVNULL` forced Python to wire all three standard handles through `STARTUPINFO`, bypassing the new console. Removed the explicit stdin override so `CREATE_NEW_CONSOLE` works as intended.

## 0.43.7 — 2026-08-17

- Added an early "Loading LensLedger..." message that prints before heavy Python imports begin, so the console window is never blank during startup or restart.
- Added a reminder to close the previous browser tab when restarting.

## 0.43.6 — 2026-08-17

- Moved the Trash button from the top toolbar into the sidebar card and renamed it to "Trash this photo" for clarity.

## 0.43.5 — 2026-08-17

- Updated all third-party dependency version floors to the latest releases: Pillow 12.3, pillow-heif 1.5, onnxruntime 1.28, open_clip_torch 3.3, torch 2.13.

## 0.43.4 — 2026-08-17

- Patched insightface's deprecated `SimilarityTransform.estimate()` call with the newer `from_estimate()` class constructor, preventing a FutureWarning on scikit-image >= 0.26 and a hard error on >= 2.2. Falls back to the old API on older scikit-image versions.

## 0.43.3 — 2026-08-17

- Moved the "Starting LensLedger..." message to the very top of the launcher script so it appears instantly when the console window opens, before the stale-server cleanup and Python loading.

## 0.43.2 — 2026-08-17

- Fixed "Empty trash" and single-item trash deletion hanging: both referenced a nonexistent `faces` table instead of the correct `face_embeddings` table, causing a silent server error with no user feedback.
- Added `search_fts` cleanup when permanently deleting trashed items, preventing orphan search-index rows.
- Added error handling to the trash panel's "Empty trash" and "Delete" buttons so failures now show a status message instead of silently disabling the button.

## 0.43.1 — 2026-08-17

- Fixed HEIC support for face detection and face location recovery: OpenCV cannot decode HEIC natively, so the face scanner now falls back to Pillow when `cv2.imdecode` returns `None`.

## 0.43.0 — 2026-08-17

- Added HEIC/HEIF image support: iPhone photos in HEIC format are now decoded for scanning, meaning search, face detection, and thumbnails. Added `pillow-heif` to base requirements.
- Added `.heif` to recognized media extensions alongside the existing `.heic`.
- Fixed scan-photos page info popovers appearing in the top-left corner instead of next to their info button.

## 0.42.2 — 2026-08-17

- Added "Starting LensLedger..." message to the launcher script so the console window is no longer blank while Python loads — especially noticeable after a version restart.

## 0.42.1 — 2026-08-17

- Suppressed noisy third-party warnings from Hugging Face Hub, OpenCLIP, and Pillow that appeared during semantic search — no data is sent externally; the CLIP model runs entirely locally once downloaded.

## 0.42.0 — 2026-08-17

- Added stale-server detection: the app now checks every 30 seconds whether the running server version matches the on-disk version, and shows a warning banner with a one-click restart button when they differ.
- Added `/api/version` endpoint exposing running version, startup time, on-disk version, and restart readiness.
- Changed server URL from `127.0.0.1` to `localhost` for consistency.

## 0.41.4 — 2026-08-17

- Refined info button styling: uses `currentColor` border to inherit the surrounding text color, standard 16px size, `cursor:help`, and system font — looks like a native part of the page in both themes.

## 0.41.3 — 2026-08-17

- Restyled all info buttons across the app: replaced the hard-to-read ⓘ Unicode character with a clean serif italic "i", added a visible accent-colored border, transparent background, and hover state that fills with the accent color.
- Info buttons are now consistent across the viewer and scan-photos pages.

## 0.41.2 — 2026-08-17

- Added security policy (SECURITY.md) with private vulnerability reporting instructions.
- Added GitHub issue templates for bug reports with structured fields.

## 0.41.1 — 2026-08-17

- Added "Empty trash" button to permanently delete all trashed items at once.

## 0.41.0 — 2026-08-17

- Compacted sidebar layout: smaller chips, tighter section spacing, and smaller action buttons to reduce scrolling.
- Standardized the theme toggle button across all pages: consistent 32px round style and placement.
- Moved the theme toggle to the right side of the viewer header for consistency with other pages.
- Relocated the "Move to Trash" button from the header into the toolbar, after the "View" button.
- Added permanent delete to Trash & Restore: each trashed item now has a "Delete" button for irreversible removal.
- Enriched the About panel with links to the developer's other projects.
- Added cache-busting version parameters to logo and favicon URLs to prevent stale images after updates.
- Fixed tooltip text that referenced "Preview & publish" to match the actual "Publish to this photo" section heading.

## 0.40.2 — 2026-08-17

- Updated logo to new version with "LensLedger" text.
- Added dedicated favicon (shutter with "LL" initials), separate from the header logo.
- All pages now use the new favicon in the browser tab.

## 0.40.1 — 2026-08-17

- Doubled the logo size in the header across all pages.

## 0.40.0 — 2026-08-17

- Switched to vintage monochrome logo (camera shutter in muted grays).
- Redesigned dark theme with warm espresso/leather tones and antique brass accents.
- Redesigned light theme with aged parchment surfaces and antique gold accents.
- Both themes now have a cohesive retro/vintage aesthetic matching the new logo.

## 0.39.1 — 2026-08-17

- Fixed blank space between photo and filmstrip on desktop caused by sidebar backdrop taking a grid row.
- Fixed filmstrip thumbnails being compressed into an auto-sized implicit grid row.
- Redesigned light theme with warm tones and a dark photo stage for better contrast and depth.

## 0.39.0 — 2026-08-17

- Added light mode and theme switching across all pages.
- Theme toggle button in every page header (sun/moon icon).
- Preference saved in localStorage and restored on page load.
- Follows the OS color scheme by default via `prefers-color-scheme`.
- All hardcoded colors replaced with CSS custom properties in a shared theme file.

## 0.38.1 — 2026-08-17

- Fixed desktop layout regression where the sidebar appeared below the photo instead of beside it.

## 0.38.0 — 2026-08-16

- Photo map now uses dynamic clustering: markers re-group automatically as you zoom in and out.
- Clicking a multi-photo cluster zooms into it, splitting it into smaller clusters or individual pins.
- Server returns finer-grained location data (100m grid instead of 11km), enabling much better detail when zoomed in.
- Maximum zoom increased from 8x to 32x for close-range exploration.
- Only markers visible in the current viewport are rendered, improving performance with large libraries.
- Panning and zooming trigger re-clustering with a debounced update for smooth interaction.

## 0.37.0 — 2026-08-16

- Photo locations (GPS) scan now shows a progress bar with percentage and ETA on rescans.
- On first-time scans (empty database), the progress bar shows an indeterminate animation.
- Onboarding library scan now shows a determinate progress bar with percentage and ETA when rescanning, replacing the always-animated indeterminate bar.

## 0.36.0 — 2026-08-16

- Responsive mobile layout: on viewports under 768px, the sidebar becomes a slide-in drawer from the right edge.
- Added an ⓘ toggle button on the photo stage to open/close the sidebar on mobile.
- Tapping the backdrop overlay or pressing Escape closes the mobile sidebar.
- Toolbar controls wrap on narrow screens for better usability.
- Header, filmstrip, and thumbnails use compact spacing on mobile.

## 0.35.0 — 2026-08-16

- Added multi-select in the filmstrip: Ctrl+click to toggle individual photos, Shift+click to select a range.
- Selected photos show a blue border and checkmark badge.
- A floating batch action bar appears when photos are selected, with a count, tag input, "Add tags", "Trash selected", and "Clear" buttons.
- Batch tagging applies tags to all selected photos at once (up to 500).
- Batch trash moves all selected photos to the review bin in one operation.
- Escape key clears the selection. Clicking a photo without Ctrl/Shift also clears the selection and navigates normally.

## 0.34.0 — 2026-08-16

- Added photo zoom and pan to the main viewer stage.
- Scroll wheel zooms in and out on the photo (up to 20x).
- Click-and-drag pans around the photo when zoomed in.
- Double-click zooms to 300%; double-click again resets to fit.
- Zoom level indicator and "Reset zoom" button appear in the bottom-left corner when zoomed.
- Zoom resets automatically when navigating to a different photo.
- Face bounding box overlay repositions correctly when zooming and panning.

## 0.33.2 — 2026-08-14

- Removed a redundant comment above `progressSuffix()` in scan-photos.js
  that described what the function does (the function name and signature
  already make that clear).
- Added AI assistant convention files (CLAUDE.md, CONVENTIONS.md) so
  Claude Code and Aider follow the same release ceremony and commit
  format rules.

## 0.33.1 — 2026-08-14

- "Start Scan All" button now shows "Starting scan..." while the request
  is in flight, so there's visible feedback that the click registered.

## 0.33.0 — 2026-08-14

- Scan photos page: OCR and face-detection errors are now recorded
  per-photo, and clicking an "Errors" count opens a modal listing which
  files failed and why, instead of only showing an opaque total.
- Scan photos page: job descriptions moved from always-on paragraphs to
  compact "i" info popovers, and the database/folder path details are
  now tucked behind a collapsible disclosure — trims the page down to
  what you need at a glance.
- Fixed the face-detection "Errors" tile showing 0 and being unclickable
  whenever the recorded errors came from a previous session (it only
  counted errors from the in-memory job just run, unlike the equivalent
  OCR tile, which already merged in the persisted count).

## 0.32.1 — 2026-08-13

- Tightened the Scan photos page's visual density -- smaller card padding
  and corner radii, a consistent spacing/radius scale, and trimmed
  typography -- it was reported as feeling "chunky and clunky" next to
  the rest of the app.

## 0.32.0 — 2026-08-13

- Name faces: double-click (or the portrait itself) now opens the full
  photo in a lightbox with the detected face boxed, so a turned, blurry,
  or dark face can be identified from its surroundings instead of only
  the small crop.
- Name faces: added an "Unknown person" button alongside "Not a person" —
  for a real face you just can't identify (a stranger in a crowd shot,
  say), distinct from "the detector was wrong, this isn't a face."
- Name faces: "Confirm all" on a match group now shows real per-item
  progress and an honest summary ("2 confirmed, 1 failed") instead of a
  static "Confirming…" that could flip to a stale error message while
  other items were still quietly succeeding in the background.
- Any action that hits "the catalog is busy" (most often while a scan is
  running in the background) now explains why, retries automatically
  once, and no longer shows a merge-specific message for unrelated
  actions like naming a face.

## 0.31.3 — 2026-08-13

- Face detection is dramatically faster on photos with several people in
  them. It was loading and running InsightFace's full model pack —
  including gender/age and 3D/2D landmark models that LensLedger never
  reads — for every face found. Restricting it to just the detection and
  recognition models it actually uses cut a 19-face group photo from ~13s
  to ~1.5s, with identical detections and embeddings.

## 0.31.2 — 2026-08-13

- Replaced the Photo map's placeholder world map with a real one adapted
  from a Wikimedia Commons equirectangular world map (coastlines by TUBS,
  CC BY-SA 3.0 / GFDL), with attribution in the map legend and
  `THIRD_PARTY_NOTICES.md`.
- Added an "Open in OpenStreetMap" link next to marker details on the
  Photo map, and next to any GPS coordinate shown in a photo's embedded
  metadata in the viewer.

## 0.31.1 — 2026-08-13

- The "Run all scans" summary on the Scan photos page now shows the same
  percentage and time-remaining estimate as the individual job cards below
  it (e.g. "step 4 of 4 · 9% · ~45h remaining"), instead of just a step
  count with no sense of progress within that step.

## 0.31.0 — 2026-08-12

- On People review, double-clicking a suggestion's photo now opens the same
  full-size lightbox as the existing "Enlarge" button, for inspecting faces
  that are small, blurry, or in the background before deciding.
- Added two new outcomes for a face suggestion, on both the review card and
  the lightbox: **"Not a person"** (the detector was wrong — this isn't a
  face at all) and **"Unknown person"** (a real face, but not someone you
  can name). Both permanently exclude that exact detected face from ever
  being suggested again for anyone, not just the person currently under
  review, and both are fully undoable like every other review decision.
  "Not a person" reuses the same mechanism the Name-faces page already had
  (`ignored_at` on the face record); "Unknown person" is a new, parallel
  flag (`unknown_at`) since it means something different — a real face,
  deliberately left unidentified rather than a bad detection.

## 0.30.2 — 2026-08-12

- Fixed the update panel misreporting a source checkout run from a git
  worktree (rather than a plain clone) as not being a source checkout at
  all — `.git` is a file in a worktree, not a directory, and the checks
  in `src/photo_search.py` only accepted a directory. `restart_ready`
  now correctly detects on-disk code changes, and "Restart to apply" no
  longer 400s, from a worktree checkout.
- Removed an embedded "people review" modal in the main viewer
  (`web/js/viewer.js`, `web/css/viewer.css`) that had been fully
  unreachable since the real "Review people" entry points were switched
  to link straight to the standalone `/people-review` page — nothing in
  the app ever set the menu-panel key that would have opened it. Also
  removed a handful of smaller strays found in the same sweep: an
  `openLibraryPanel()` left behind after `openLibraryPanelV2()`
  superseded it, an unused HTML-escaping helper, and several CSS rules
  (a leftover pre-`/scan-photos`-split diagnostics-panel block, an old
  sidebar hint style, an unused metadata-grid layout, an unused
  filmstrip pager) with no remaining caller or template anywhere in the
  app. No user-facing behavior changes — everything removed here was
  confirmed dead first.

## 0.30.1 — 2026-08-12

- Fixed the new person picker (v0.30.0) being invisible in practice: its
  dropdown was `position:absolute` nested inside a narrow card that uses
  `overflow:hidden` for its rounded photo corners, so the moment the
  dropdown extended past the card's edge it was silently clipped away —
  the button opened, but nothing showed. The dropdown now renders as its
  own element appended straight to `<body>` and positioned with JS against
  the trigger's actual screen coordinates, so no ancestor's `overflow`
  can clip it, on any of the three pages that use it.

## 0.30.0 — 2026-08-12

- Every "who is this?" field in LensLedger — Name faces, People review's
  correction field, and the main viewer's "Person's name" — was still a
  plain text `<input>`, and `autocomplete="off"` turned out not to reliably
  stop the browser's own address-autofill from popping up over it (Firefox's
  Form Autofill largely ignores `autocomplete="off"`). These are now a
  custom dropdown (`web/js/person-picker.js`, shared by all three pages):
  a `<button>` trigger — never an autofill target — that opens a
  searchable list of known people with type-to-filter, plus a pinned
  "+ New person" entry that reveals a plain text field for typing a brand
  -new name. Choosing an existing name or confirming a new one applies
  immediately; no separate Save button needed.
- Fixed the update panel's "Checking for updates…" getting stuck
  indefinitely for a source checkout or extracted-ZIP copy — clicking
  "Check again" would show "Checking…" and then just sit there instead of
  ever resolving to "current" or "available", because that code path never
  re-polled while the background check was still running (the managed
  -install path already did; this one didn't).

## 0.29.1 — 2026-08-11

- Fixed a restart (whether the update panel's "Restart to apply"/"Download,
  install & restart", or manually re-running `Start LensLedger.cmd` while an
  old instance is still up) leaving the old console window behind. That
  script always ends with `pause`, so its window never closed itself once
  Python exited — every restart left one more dead "Press any key to
  continue" window stacking up. The new copy now starts first, and only
  once it's confirmed running is the old window closed — never the other
  way around, so a failed relaunch can't leave you with no LensLedger
  window at all. The old window is only ever closed when it's positively
  identified as that exact disposable launcher (a `cmd.exe` whose own
  command line names `Start LensLedger.cmd`); anything else, including an
  interactive shell you happened to launch LensLedger from directly, is
  left alone.

## 0.29.0 — 2026-08-11

- Replaced the toolbar's native "Date" filter — a plain `<input type="date">`
  — with a hand-built calendar dropdown. Every browser renders that native
  control's popup differently (and Firefox's, in particular, buries year
  navigation behind clicking the month label), so it's now plain HTML/CSS/JS
  LensLedger fully controls: identical appearance and behavior in every
  browser, plus an explicit Year dropdown for jumping straight to any year
  back to 1900 in one click, alongside a Month dropdown and the usual
  day grid, Today, and Clear.
- Fixed the "Who is this?" field on Name faces (and the equivalent fields on
  People review and the main photo viewer) triggering the browser's own
  address-autofill suggestions — typing a person's name could pop up a
  saved street address instead of, or on top of, the list of known people.
  These fields now set `autocomplete="off"`.
- Fixed the Save button on Name faces silently disappearing on narrower face
  cards. The card's info panel is a CSS grid with an implicit column that
  was sizing itself to its widest content (the un-shrinkable input+button
  row) rather than the card's actual width, and the overflow was being
  clipped rather than shown — a `grid-template-columns:minmax(0,1fr)` fix
  lets the row shrink to fit instead.
- Changed the small caption under each Name faces card to lead with the
  filename instead of date + folder — the filename is what actually
  distinguishes one photo from another (several faces from the same burst
  share a date and folder), so it's now shown first and preserved when the
  caption is too long to fit, with the full date/folder/filename available
  as a hover tooltip.

## 0.28.0 — 2026-08-11

- The update panel now detects when a source checkout's running process is
  stale relative to the code already on disk — the case where `git pull`
  (or any other edit) changed the `.py` files but nobody restarted the
  server yet, which previously showed the confusing "run from an extracted
  download, run Install LensLedger.cmd" message even for a real git
  checkout, because the running process's own APP_VERSION was baked in at
  startup and had no way to notice the file on disk had moved on. It's
  now compared fresh against `product.py` on every status check. When
  they disagree, the panel offers a one-click "Restart to apply" that
  restarts this process in place — no download, no file changes, nothing
  git-related — instead of pointing at `git pull`, which the user had
  usually already run.

## 0.27.0 — 2026-08-11

- Naming a face on "Name faces" now groups other still-unnamed faces that
  look like the same person right under it, with that name pre-filled, so
  confirming a repeat is one click ("Confirm all") instead of picking the
  same name from the dropdown over and over — matching the "is this also
  X?" grouping Google Photos does. Matching runs on direct face-to-face
  embedding similarity (cosine, threshold 0.76, the same value People
  review's "Find more matches" already uses for suggestions), so it works
  from the very first photo named for someone, not just after enough
  confirmed faces exist to build a person profile. Any face in a group can
  be unchecked before confirming, or the whole group dismissed with "Not
  these" to review those faces normally instead.

## 0.26.5 — 2026-08-11

- Documented 0.26.4's install-vs-extracted-ZIP distinction in the README:
  Quick start now flags that step 4 must be `Install LensLedger.cmd`, not
  `Start LensLedger.cmd`, for self-updates to ever work; Updates and
  rollback spells out the two unmanaged cases (extracted ZIP run
  directly, vs. a `git clone` checkout) and what to do about each; and
  Run from source states plainly that a checkout needs `git pull` plus a
  restart for backend changes, while front-end-only changes just need a
  browser refresh.

## 0.26.4 — 2026-08-11

- Clarified the "Check for updates" dead end for anyone who runs LensLedger
  directly from an extracted release ZIP instead of through `Install
  LensLedger.cmd` — previously indistinguishable from a deliberate `git`
  source checkout, and told to `git pull`, which doesn't apply to them.
  The update panel now tells the two cases apart and, for an extracted
  copy, says plainly: run `Install LensLedger.cmd` once from this same
  folder to get automatic updates; your library and catalog are
  unaffected. `Start LensLedger.cmd` also now prints the same heads-up at
  launch, before the browser opens, so it's not something you'd only find
  by opening the update menu.

## 0.26.3 — 2026-08-11

- Fixed 0.26.2's dropdown-autosave fix not actually firing on a real
  datalist pick: it listened for `change`, which only fires on blur —
  clicking a suggestion fires `input` immediately, per the HTML spec.
  Confirmed live: picking a name now saves in well under a second with
  no need to click elsewhere first, while typing a brand-new name
  character by character still correctly waits for Enter or Save (it
  never exactly matches an existing name mid-keystroke).

## 0.26.2 — 2026-08-11

- Fixed "Name faces" requiring an extra Enter press after picking a name
  from the dropdown suggestions. Selecting an existing name from the
  datalist now saves immediately, since the browser fires a `change`
  event the moment a suggestion is picked; typing a brand-new name still
  requires an explicit Enter or Save click, since creating a new person is
  a more deliberate action worth confirming.

## 0.26.1 — 2026-08-11

- Fixed same-day feedback on 0.26.0's new "Name faces" page: a single
  crowd or burst-mode photo (a Grand Prix crowd shot alone had 37
  detections) could flood the entire review batch with crops of itself —
  confirmed live against the real library, a "July 4th Boat and Fireworks"
  burst was supplying 4 of the first 6 cards. `/api/faces/unidentified`
  now caps results to one face per photo per batch (via `ROW_NUMBER() ...
  PARTITION BY asset_id`); a photo's other faces surface on later batches
  once its first face is named or ignored. Verified against the real
  library: a batch of 30 now spans 30 distinct photos instead of a handful
  repeated up to 4 times each.
- Fixed "Name faces" being unreachable from the page most people actually
  land on: the new page was only linked from Scan your photos, People
  review, and Photo map's header nav — never from the main viewer's
  hamburger menu, which is where most sessions start. Added "🙂 Name
  faces (N)" there, next to "Review people," with a live unnamed-face
  count.

## 0.26.0 — 2026-08-11

- Added a real "Name faces" page (`/faces-review`) — a grid of cropped
  thumbnails for every detected face nobody has named yet, with an inline
  name field per face. Face detection previously only filled a database
  table with unlabeled embeddings; there was no screen to browse them, so
  the only way to teach LensLedger a face was to already know who was in a
  photo and type their name onto it elsewhere first. Naming a face here
  links the name directly to that exact face (not just the whole photo),
  which "Find more matches" on People review can then use to train a
  profile even from group photos with several unnamed faces in them.
  Faces can also be marked "Not a person" (pets, statues, reflections) so
  they stop showing up and stop being considered for matching.
- Added real progress: OCR, meaning search, and face detection now show a
  percentage bar and an estimated time remaining on the Scan your photos
  page, computed from the done/total counts each job already reported
  every poll but the UI was discarding. Install buttons for the optional
  face/meaning-search downloads show an animated indeterminate bar while
  installing instead of a bare spinner.
- Fixed "Run all scans" reporting "All scans complete" identically whether
  it ran all four steps or silently skipped meaning search and face
  detection because they were not installed. It now reports exactly which
  steps ran and which were skipped, and the meaning-search/face-detection
  cards state their download size and explain why they're not bundled
  (large downloads, and the face model's license does not permit
  redistribution).
- Fixed several stale/dead-end navigation issues: replaced leftover
  references to the removed "Library health" modal (renamed to "Scan your
  photos" in 0.24.2) across onboarding, error messages, and README with
  the current name, several as real links; added a small nav (Scan
  photos / Review people / Name faces / Photo map) to the header of
  every non-viewer page, since Scan your photos and People review
  previously had no way to reach each other except through the main
  viewer's hamburger menu.
- Renamed the per-person "Edit names" button (plural) to "Edit name" —
  it only ever edits one person's name, and the plural read like a bulk
  action across the whole People grid.

## 0.25.3 — 2026-08-11

- Fixed `database is locked` errors flooding the console and breaking live
  status updates during any real scan. `connect()` unconditionally wrote
  `PRAGMA user_version` and committed on every single connection, including
  the lightweight status checks the Scan your photos page polls every
  700ms — a real write competing for SQLite's single writer lock even when
  nothing needed writing. Invisible before because scans used to finish in
  seconds (thanks to the placeholder bug fixed in 0.25.2 skipping most of
  the library); now that scans do real, sustained work, the five
  concurrently-polling status endpoints collided with the active scan
  writer constantly. The version write is now skipped whenever the schema
  is already current, which is true for nearly every connection.
- Confirmed live: mid-scan, 2,200 files in, the fixed placeholder
  detection was correctly recognizing 1,766 of them (80%) as real,
  previously wrongly-skipped files — direct field confirmation the 0.25.2
  fix works as intended.

## 0.25.2 — 2026-08-10

- Fixed a major face/OCR/meaning-search coverage bug: `is_cloud_placeholder()`
  treated any file carrying OneDrive/Dropbox's cloud-management attribute
  bits as unavailable, even when the file was fully downloaded. Dropbox
  sets those bits on hydrated files too, not just true placeholders, so
  LensLedger had been silently skipping content scans on files that were
  sitting right there on disk — about 48,900 of this library's 50,909
  files. It now checks actual on-disk allocation vs. logical file size
  (queried without ever triggering a download) to tell a genuinely
  un-downloaded placeholder from a fully-synced file. Confirmed against
  real files: a 400MB `.tif` and a 119KB `.jpg` that were both being
  wrongly skipped are now correctly recognized as fully present.
- Added an honest scope notice to the Scan your photos page: it now says
  up front how many files are actually downloaded and scannable vs. still
  cloud-only, so "scan complete" can no longer be misread as "your whole
  library is done."
- Fixed the Photo map's photo preview cropping tall/wide photos to a fixed
  box; it now shows the complete photo, letterboxed if needed.
- Fixed clicking a map marker giving no indication which one you picked;
  the selected marker now stays visibly highlighted until you pick another
  or close the panel.
- Fixed the Photo map's "Back to library" link living in the top-right as
  a button, inconsistent with every other page's top-left "← Photo
  library" link — moved it to match.
- New app logo (transparent background) and a site-wide color pass:
  replaced every remaining blue/purple accent (badges, chips, marker
  colors, background glows) with warm orange/red tones to match.

## 0.25.1 — 2026-08-10

- Clarified the "Scan for text now" message on the setup page: it now
  says the OCR scan runs on your computer and keeps going even if you
  close the browser tab or move on to your library, instead of leaving
  that ambiguous.

## 0.25.0 — 2026-08-10

- Added "Run all scans": one button on the Scan your photos page now runs
  photo locations, OCR, meaning search, and face detection back to back,
  skipping any optional scan you have not set up yet. Previously each scan
  had to be started by hand after the one before it finished. Verified
  live against the real 50,909-file library — all four steps ran and
  completed correctly in sequence.
- Fixed the "Mapped photos" and "People to review" links on Scan your
  photos doing nothing when clicked. A local status variable named
  `location` was shadowing the browser's own `window.location`, so the
  click handler was setting `.href` on the wrong object entirely.
- Fixed a library-loading bug where a leftover path (from a deleted temp
  folder) that no longer existed on disk silently fell back to the OS
  Pictures folder instead of the real, still-known library — with no
  indication anything had changed. `load_library_state()` now falls back
  through every other recently-used library before giving up.
- Replaced the app's blue accent color with a warm amber across every
  page, at the user's request.

## 0.24.2 — 2026-08-10

- Replace the cramped Library health modal with a real, full-width "Scan
  your photos" page (up to 1366px, no forced scrolling). Every background
  job (installs, OCR, meaning search, face detection) now shows a real
  animated spinner and live elapsed time instead of a static message that
  looked frozen. Added a dedicated "Photo locations (GPS)" scan card,
  previously an invisible side effect of "Rescan library" with no control
  of its own.
- Fixed the photo map showing "no mapped photos yet": location scanning
  had never actually been run against the real library. Ran it for real —
  845 photos now located across 58 places.

## 0.24.1 — 2026-08-09

- Fix face detection permanently re-scanning photos with no one in them.
  A photo with zero detected faces never got marked as scanned, so it
  would be reprocessed on every future pass forever, and "remaining"
  would never reach zero even after a fully complete scan. Added
  `assets.face_scanned` (schema v8), tracked independently of whether a
  face was actually found — the same convention `ocr_scanned` already
  uses. Caught live during the first real run against the full library.

## 0.24.0 — 2026-08-09

- Add real full-library face detection. Previously LensLedger could only
  match faces against a fixed, one-time historical import (2,210 faces
  total); it had no way to find a face in a photo outside that original
  set. Library health now has a "Face detection" job that runs actual
  detection (InsightFace, optional, same install pattern as meaning search)
  against every photo that has never been face-scanned, feeding directly
  into the existing suggestion/auto-confirm pipeline with no extra steps.

## 0.23.8 — 2026-08-09

- Documented every top-level file and folder in README.md, and pointed the
  meaning-search instructions at the new in-app one-click setup.

## 0.23.7 — 2026-08-09

- A photo's embedded GPS field now opens LensLedger's own map, centered on
  that photo's location, instead of a generic raw openstreetmap.org page.
- The map's location details panel gained a "View all photos here" action,
  so a multi-photo cluster is no longer limited to a single representative
  photo.

## 0.23.6 — 2026-08-09

- Meaning search's Library health panel now explains in plain language what
  it does and why it's optional, and adds a real one-click "Set up meaning
  search" that installs the required software as a monitored background
  job instead of pointing at a README command.

## 0.23.5 — 2026-08-09

- The first-run setup wizard now plainly states where LensLedger's data
  (index, backups, everything) actually lives, and offers a one-click
  "Scan for text now" right after the initial library scan completes,
  instead of leaving OCR to be discovered later in Library health.

## 0.23.4 — 2026-08-09

- Rename `static/` to `web/` (Python modules already live under `src/`, so
  this finishes the layout cleanup: code, web assets, and launchers are now
  each in their own clearly-named place). Internal-only change with no
  effect on how LensLedger looks or runs.

## 0.23.3 — 2026-08-09

- Fix folder-name tagging silently stopping after 2025 (`generate_historical_folder_tags.py`
  hardcoded a `year <= 2025` cutoff). Scans now infer tags for any folder
  automatically, forever, and fall back to the folder's own descriptive text
  when no curated category matches. Added `database_tools.py
  backfill-folder-tags` to retroactively fix already-indexed folders.

## 0.23.2 — 2026-08-09

- Fix the "Check for updates" flow silently creating a separate managed
  install when triggered from an unmanaged copy (like a source checkout) —
  the install button is now hidden with a clear explanation instead, and
  the backend refuses the request as a backstop.
- Fix the update dialog getting stuck on "Installing and restarting…"
  forever after a real managed-install update — it now polls until the new
  version responds and reloads automatically.
- Show a clear "No matches" message when a search comes up empty, instead
  of a blank filmstrip and a confusing "0–0 of 0" count.

## 0.23.1 — 2026-08-09

- Fix Windows OCR failing on large images ("Image dimensions are too large")
  by downscaling to fit the OCR engine's maximum before recognition, instead
  of erroring out and leaving the photo untagged.
- Reorganize the project layout: all Python modules now live under `src/`,
  and `static/` is split into `static/css/` and `static/js/`. Internal-only
  change with no effect on how LensLedger looks or runs.

## 0.23.0 — 2026-08-09

- Fix "Everything" search: any text search in the default scope raised a
  database error and silently returned zero results, because the query
  combined SQLite FTS5's `MATCH` with an `OR`, which FTS5 refuses to
  evaluate. Everything-scope search now works, and matches are ranked by
  relevance ("Best match") instead of only by date.
- Replace the filmstrip's fixed 250-photo page limit with infinite scroll: a
  new pagination endpoint feeds the filmstrip more photos automatically as
  you scroll, using the same query logic as the initial page so results can
  never drift out of sync.
- Confirm near-certain face matches automatically instead of always waiting
  for a review click. A match at least 90% confident with a wide margin over
  the runner-up is confirmed and published to the photo's metadata right
  away, the same safety-backed way a manual confirmation is; anything less
  certain still goes to the review queue exactly as before.
- Make the Library health panel's "People to review", "Mapped photos", and
  "Review Bin" counts clickable, taking you directly to that screen instead
  of just reporting a number.
- Close a clickjacking gap (missing `X-Frame-Options`/`Content-Security-
  Policy`), switch the CSRF check to a constant-time comparison, and fix a
  narrow race condition where a concurrent request could observe a library
  switch's new root paired with the old catalog.
- Move the viewer, onboarding, people-review, and map pages' CSS and
  JavaScript out of `photo_search.py` into served static files, and add the
  Content-Security-Policy this now makes possible.
- Escape SQL `LIKE` wildcards in the people-name search and standardize
  metadata-backup filename timestamps on microsecond precision.

## 0.22.5 — 2026-08-09

- Preserve the original pre-managed `Start LensLedger.cmd` and replace it with
  a managed-launcher handoff after a successful catalog migration. Existing
  old shortcuts now open the current managed installation instead of running
  an obsolete bundled copy.
- Remember adopted legacy shortcuts and recheck their handoff on every managed
  update, without allowing an unavailable old folder to block the update.
- Make the release workflow reject a tag whose version does not match
  `product.py`, or whose release notes are missing.

## 0.22.4 — 2026-08-09

- Make each person's photo view explicit about confirmed photos, pending face
  matches, and the confirmed photos that retain an exact face location.
- Add a direct, person-specific route into face review and highlight the known
  face in the normal photo viewer when a precise face box is available.
- Preserve all confirmed people on group photos; each remains visible and
  searchable through that person's own photo view.

## 0.22.3 — 2026-08-09

- State explicitly in the People page, Edit names dialog, and README that
  commas separate alternate names.

## 0.22.2 — 2026-08-09

- Make People merges resilient to transient SQLite locks by waiting safely for
  the catalog, taking the write reservation up front, and closing any failed
  connection immediately.
- Prevent a second People merge from running concurrently and require library
  scan, OCR, and meaning-indexing jobs to finish first.
- Explain a genuine catalog conflict clearly and confirm that no names were
  merged, instead of showing an opaque database error.

## 0.22.1 — 2026-08-09

- Create and verify a catalog backup automatically before every People merge,
  providing a recovery point for this intentionally non-automatic-undo action.

## 0.22.0 — 2026-08-09

- Add a People-library merge tool for duplicate names and categories.
- Keep the selected primary name, convert merged primary names and aliases into
  alternate searchable names, and combine each photo's person decision safely.
- Preserve the strongest decision when duplicate records overlap on a photo:
  confirmed, then suggested, then rejected; retain the exact face reference
  when it belongs to the winning record.
- Update confirmed JPEG People Shown metadata through the existing safety-backup
  and pixel-verification path, then rebuild local face profiles and suggestions.
- Preserve prior review decisions as closed history instead of deleting them.

## 0.21.0 — 2026-08-09

- Highlight the exact face being evaluated in People review with a responsive
  bounding box in both the gallery card and enlarged-photo view.
- Store normalized face rectangles with the exact face embedding and expose
  them through the review queue API.
- Recover rectangles for legacy embeddings by comparing regenerated vectors
  and accepting only strong, unambiguous matches.
- Prevent photo-level names on multi-person photos from training a face profile
  until a review decision identifies the exact face.
- Quarantine highly similar profiles from suggestion generation so duplicate or
  historically misassigned names cannot fan out into new false matches.
- Keep the optional face runtime and separately licensed pretrained model out
  of the standard installation and release archive.
- Show an explicit unavailable message for any legacy match that cannot be
  localized safely instead of highlighting a guessed face.

## 0.20.0 — 2026-08-09

- Add a managed per-user installation flow separate from photo and catalog data.
- Check GitHub for updates on launch and at most once every six hours, while
  requiring explicit approval before any installation.
- Authenticate to private releases through an existing GitHub CLI login or an
  explicitly supplied token without storing credentials in LensLedger.
- Verify release asset size and GitHub's SHA-256 digest, reject unsafe ZIP
  entries, and validate required files and versions before installation.
- Replace only updater-managed application folders and preserve the previous
  version as a rollback directory.
- Refuse to overwrite Git working copies, mixed source folders, unsafe target
  paths, or unmanaged existing installations.
- Migrate pre-v0.16 catalogs with SQLite's online backup API, schema migration,
  integrity verification, library registration, and source preservation.
- Add automated coverage for update discovery, verification, traversal defense,
  managed replacement, rollback, unmanaged-folder safety, and legacy migration.

## 0.19.0 — 2026-08-09

- Add opt-in, local-only natural-language image search using OpenCLIP.
- Keep the large machine-learning dependencies out of the standard installation
  and load them only when a user explicitly builds a meaning index.
- Build the meaning index incrementally in pausable background batches and
  expose coverage and progress in Library Health.
- Add a Meaning search scope that ranks locally indexed photos from ordinary
  scene descriptions without uploading photos or search text.
- Allow a person in the face-review queue to be deferred for seven days so the
  same difficult identity does not block later people across sessions.
- Add deterministic semantic-index and background-worker tests that do not
  download a model during CI.
- Separate embedded-metadata reading, pixel-integrity checks, and per-library
  configuration from the HTTP server into independently tested service modules.

## 0.18.0 — 2026-08-09

- Add a read-only, fully local Photo Map built from embedded EXIF GPS coordinates.
- Extract locations during incremental scans and cluster nearby photos without
  contacting an external map or tile service.
- Add a Library Health & OCR panel with database integrity, catalog, map,
  people-review, Review Bin, and text-recognition status.
- Make Windows OCR pausable and resumable, and remember completed images even
  when no visible text was found.
- Create verified database backups directly from the viewer.
- Expand automated coverage to include HTTP endpoints, CSRF rejection, path
  confinement, metadata publish/restore, Review Bin recovery, background OCR,
  GPS migration, mapping, diagnostics, and database backup verification.
- Rename the search scope label from “Search in” to the clearer “Search scope.”

## 0.17.0 — 2026-08-09

- Add a guided first-run experience that suggests likely photo folders, explains
  the private local inventory, and opens LensLedger only after the first scan.
- Show live discovered, indexed, unchanged, cloud-only, and error counts, with a
  safe pause/resume path and a clear completion inventory.
- Remember multiple libraries and provide the same scan controls when switching
  or adding a library later.
- Inventory common camera RAW formats separately from browser-previewable images,
  and stop treating WAV audio as a photo-library asset.
- Make the Windows launcher check for Python and install required packages for a
  new user before starting LensLedger.
- Extend scanner coverage for empty databases, incremental rescans, verified
  backups, cancelled/resumed scans, missing files, RAW files, and ignored audio.

## 0.16.0 — 2026-08-09

- Separate application source from personal library data and store new-user
  databases, settings, safety copies, face data, and review-bin files under the
  per-user LensLedger data directory.
- Add database commands to initialize, inspect, verify, migrate, back up, and
  rebuild search indexes without shipping a populated database.
- Add a clean public-source layout, privacy-focused ignore rules, MIT license,
  third-party notices, automated Windows tests, and versioned ZIP releases.
- Document fresh installation, first-library setup, safety guarantees, database
  maintenance, and source development in a branded README.

## 0.15.0 — 2026-08-08

- Publish every saved People-review decision immediately into the affected JPEG's XMP People Shown and keyword metadata.
- Preserve existing embedded people and keywords while adding all confirmed LensLedger identities and removing rejected or renamed identities.
- Make each batch atomic: create safety copies, verify decoded pixels, and restore already-written files if any photo fails.
- Extend People-review Undo so it restores both the database decision and the exact pre-publish photo file.
- Publish primary-name changes across every confirmed photo so the old name is fully replaced.
- Consolidate the application, database, face data, safety copies, launchers, and notes under `!LensLedger`.

## 0.14.0 — 2026-08-08

- Allow a person's primary display name to be changed from the visual People gallery.
- Rebuild every confirmed photo's local person tags and search data under the replacement name.
- Do not retain the previous primary name unless the user explicitly enters it as an alternate name.
- Hide an outdated embedded name locally when it exists in a confirmed photo; the file itself still changes only through Preview & Publish.
- Reject renames and alternate names that already belong to another identity rather than merging people silently.

## 0.13.0 — 2026-08-08

- Learn conservative face profiles from confirmed person/photo decisions without installing another model runtime.
- Reconstruct the most likely face from older photo-level confirmations and preserve exact face IDs for new decisions.
- Suppress profiles that collide with another named identity and require a strong best-match margin before suggesting a photo.
- Add Find more matches to the full-page People review workflow.
- Keep every learned result review-only; learning never confirms a person automatically.
- Make repeat learning idempotent so replacing prior learned suggestions preserves the same pending queue.

## 0.12.0 — 2026-08-08

- Replace the People review modal with a dedicated full-page review workspace.
- Show up to eight large, fully fitted photos at once with click-to-enlarge viewing.
- Phrase review prompts around whether the complete photo contains the proposed person.
- Confirm likely matches, reject incorrect matches, and optionally correct names in one atomic batch.
- Add whole-batch Undo, Skip group, and Next person controls while preserving individual review APIs.
- Fall back to complete photos because the recovered face vectors do not contain reliable face-position coordinates.
- Re-enable batch saving after each successful group and keep portrait previews inside their card boundaries.

## 0.11.2 — 2026-08-08

- Make the People review modal allocate its fixed height between its header, photo, controls, and footer.
- Scale portrait and landscape review photos fully into the available image area instead of clipping their lower edge.

## 0.11.1 — 2026-08-08

- Re-enable People review decision buttons after each successful save advances to the next suggestion.

## 0.11.0 — 2026-08-08

- Add a continuous People review session that advances through every pending face suggestion person by person.
- Provide Confirm, Reject, Correct name, Skip, Next person, and Undo controls in a focused photo-review interface.
- Persist every review decision immediately and automatically continue with the next person when a queue is completed.
- Record reversible review history so Undo restores confirmed, rejected, and corrected identities exactly.
- Show remaining-photo and remaining-person progress from both the main menu and People gallery.

## 0.10.3 — 2026-08-08

- Make every Windows launcher run stop the existing LensLedger server on port 5309 before starting the current code.
- Reopen the same local address after the clean restart so the browser loads the replacement server.

## 0.10.2 — 2026-08-08

- Make the Windows launcher open the existing LensLedger page when the server is already running.
- Delay automatic browser opening briefly during a fresh launch so the local server is ready first.

## 0.10.1 — 2026-08-08

- Move LensLedger's default local port to 5309 so it does not compete with Wireless Tools.

## 0.10.0 — 2026-08-08

- Add People as a dedicated search scope with an alphabetical visual gallery.
- Show a representative photo, confirmed-photo count, and pending-review count for every known person.
- Open all confirmed photos for a person by clicking their gallery card.
- Support multiple searchable alternate names per person without duplicating identities or publishing aliases as metadata.
- Resolve manual People entries through primary names and aliases while preserving the existing confirmation workflow.

## 0.9.0 — 2026-08-08

- Add a dedicated People in this photo editor with manual entry, autocomplete, and Enter-to-submit.
- Convert recovered face vectors and 55 named references into 522 review suggestions across 408 individual photos.
- Keep face matches non-searchable and non-publishable until explicitly confirmed; provide approve and reject controls with confidence percentages.
- Make confirmed people searchable and publish them to XMP People Shown and Keywords.
- Add Open photo library with a native Windows folder chooser, background indexing, remembered selection, and a separate SQLite index for every library root.
- Preserve the existing default library database and all subject, photo-tag, event-tag, trash, and publishing workflows.

## 0.8.3 — 2026-08-08

- Add an explicit Cancel button beside Publish this photo in the metadata preview footer.
- Keep the existing top-right Close control as an additional way to leave the preview without writing.

## 0.8.2 — 2026-08-08

- Submit Primary Subject, Photo Tags, and Event / Folder Tags with Enter as well as their existing buttons.
- Ignore Enter while an input method editor is still composing text.

## 0.8.1 — 2026-08-08

- Widen the metadata publishing preview without changing the size of other dialogs.
- Keep metadata destination names on one line and devote more table width to descriptions and keywords.

## 0.8.0 — 2026-08-08

- Add explicit, single-photo JPEG metadata publishing with an exact field-by-field before/after preview.
- Write approved descriptions, primary subjects, and visible photo/event tags to standard EXIF, IPTC, and XMP destinations.
- Create a timestamped safety copy before every publish and provide an in-app restore action.
- Verify decoded picture pixels after every metadata write and automatically restore the backup if verification fails.
- Import older Microsoft XMP keyword blocks into removable Photo Tags, including the previously missed `Fast food` example.
- Bundle ExifTool 13.59 for local metadata reading and writing.

## 0.7.0 — 2026-08-08

- Preserve the existing primary-subject, photo-tag, and event/folder-tag workflows while documenting their intended standard metadata destinations.
- Display readable descriptive, ownership, camera, capture, and GPS metadata already embedded in the selected photo.
- Link embedded GPS coordinates to their location on OpenStreetMap.
- Make Everything the default search scope while preserving the narrower visible-image and day/event scopes.
- Add a visible Photo map entry point describing the planned GPS-based world map.

## 0.6.3 — 2026-08-08

- Add a high-contrast bounding box around the filmstrip thumbnail for the photo currently shown in the viewer.
- Mark the current thumbnail semantically for assistive technology.

## 0.6.2 — 2026-08-07

- Preserve real mouse clicks on filmstrip thumbnails by starting pointer capture only after drag movement begins.
- Expire drag-click suppression immediately after the completed drag gesture.

## 0.6.1 — 2026-08-07

- Add grab-hand click-and-drag horizontal scrolling to the bottom filmstrip.
- Preserve ordinary thumbnail selection when the pointer was clicked without dragging.

## 0.6.0 — 2026-08-07

- Replace the verbose scrolling sidebar guidance with compact clickable info popovers.
- Constrain the search field and tighten the application header.
- Move the selected-photo action into the header as **Move to Trash**.
- Add a hamburger menu with functional Trash & restore, Quick guide, and About panels.

## 0.5.0 — 2026-08-07

- Add comma-separated event/folder tags directly from the selected photo.
- Apply new event/folder tags to every photo in that folder and refresh search immediately.
- Suppress duplicate per-photo chips when the same label is already inherited from the folder.

## 0.4.1 — 2026-08-07

- Show the saved primary subject as a removable chip above its editor.
- Clear the subject with its × button and leave the text box ready for replacement text.

## 0.4.0 — 2026-08-07

- Reworked the sidebar into a numbered, plain-language tag-editing workflow.
- Clarified the distinction between one primary-subject phrase, visible photo tags, and inherited event/folder tags.
- Added comma-, semicolon-, and line-separated multi-tag entry.
- Explained that edits apply only to the selected photo and remain external until explicitly published.
- Renamed and fully explained the reversible Review Bin action.
- Widened the editing sidebar for clearer instructions and controls.

## 0.3.2 — 2026-08-07

- Replaced fixed header sizing with a resilient full-viewport application grid.
- Prevented high-resolution portrait media from expanding beyond the preview stage.
- Forced selected images and videos to fit completely inside the available viewer while preserving aspect ratio.
- Added an explicit visual-QA requirement for all future visibility-affecting changes.

## 0.3.1 — 2026-08-07

- Corrected the reported palm-tree search set with three verified per-image annotations.
- Confirmed that seven unrelated water, bird, fish, and vegetation photographs matched only through their shared event-folder name.
- Preserved broad folder matches under the explicit Day/event context search scope while keeping them out of default visible-image search.

## 0.3.0 — 2026-08-07

- Replaced the card grid with a large preview, right-hand metadata sidebar, and horizontal filmstrip.
- Added exact-date selection, previous/next-day controls, keyboard photo navigation, and explicit search scopes.
- Made subject and per-photo tags editable from the sidebar.
- Added per-photo suppression and restoration of incorrect embedded or inherited tags.
- Separated visible-image searching from day/event-context searching.
- Added a reversible Review Bin with an immediate Undo action and preserved-path audit records.
- Added CSRF protection to all localhost metadata-changing actions.

## 0.2.1 — 2026-08-07

- Renamed the Windows launcher to `Start LensLedger.cmd`.
- Added a branded terminal startup banner, local URL, and explicit Ctrl+C stop instruction.
- Added consistent product tagline and identity styling to the HTML viewer.
- Added graceful terminal shutdown messaging.

## 0.2.0 — 2026-08-07

- Named the application LensLedger and added its product logo.
- Turned search into a browsable HTML photo and video library.
- Added date-range filtering, sorting, and pagination.
- Separated visible subject, image-specific tags, and day context.
- Added durable per-photo annotations and corrected the dermatology sequence.

## 0.1.0 — 2026-08-07

- Created the incremental SQLite photo index and full-text search.
- Added local OCR, folder rules, XMP keyword reading, and recovered face embeddings.
- Kept indexing and annotations external to the original media files.
