# Peanut Gallery

*Unsolicited commentary, on repeat.*

Make reaction GIFs with Outtake. Search titles and punchlines, click a movie name to filter, pause loops, heart favorites or download a GIF. **Mine** includes your own cuts. Each browser remembers its Light, Dark or System choice.

[Project site](https://robotdad.github.io/peanut-gallery/) · [MIT license](LICENSE) · [Host on a NAS](deploy/house_apps/README.md) · [Outtake](https://github.com/robotdad/amplifier-smart-tool-outtake)

For an open-ended joke, chat can offer three scenes and original captions. Ask for “scene two with caption three” to combine them. The private dialogue index in the gallery data directory uses adjacent English-tagged SRTs, unambiguous movie-folder English subtitles, and supplemental captions. Search results include the surrounding dialogue. The background indexer fills gaps from embedded English text or uses local Tesseract OCR for DVD, PGS and DVB subtitle images. Timed transcripts are cached under the gallery data directory in `embedded/`; an unchanged video reuses its results across restarts. The hosted image includes English OCR. A workstation needs Tesseract with English language data on its PATH for image tracks.

For a moving card or sign, ask chat to change the printed word. On a short shot with dark text on plain light stock, Outtake reads and follows the lettering locally. A saved version reopens with its track, so “make that word rutabaga instead” keeps the dialogue and cut. If the source is a YouTube link, chat offers the clip for approval before importing it.

## Windows workstation

Use a sibling checkout named `outtake` with Python 3.12 in its `.venv`. Install Outtake with its surface extra (`pip install -e "../outtake[surface]"` from this checkout), FastAPI, Uvicorn, Pillow and pywin32 there. Put FFmpeg and FFprobe on PATH. Configure [your video library](#configure-the-video-library) before starting. The optional Codex CLI uses a personal sign-in on the local machine only.

1. Open **Start Peanut Gallery.cmd** on the Windows media host. If it is already running, visit [Peanut Gallery](http://127.0.0.1:8787).
2. Browse immediately. The launcher uses `server.py --workstation` with one persistent local gallery. It creates no account, password or session. Anyone who can reach this computer's loopback port can use the gallery, media library and any enabled provider as the operator. Never forward or proxy this port. The launcher rejects TROOP_ORIGIN.
3. Choose **Make a GIF → Chat**. Describe the situation, a line or a scene. Gallery search still filters saved GIFs as you type. When there are no matches, Enter or **Start a GIF chat** sends your idea.
4. Peanut Gallery searches for scenes and automatically renders the first timed match. Ask for a different scene, a rewrite or a tighter cut in the same chat. **Library** opens the detailed source picker. **YouTube** starts from a video link.
5. Choose **Save GIF…** to keep a draft. New GIFs use the current caption as their title by default. Choose **Keep in Mine** or **Add to All GIFs** on this workstation. You can move your GIF between these views later. Both stay local and are accessible to anyone using this workstation gallery.

The local command uses the existing sibling Outtake virtual environment. Stop it with Ctrl+C in its console. For a background launch check the listener and process command line before stopping that specific server. No startup service is installed. One Uvicorn process owns the worker lock. Do not run multiple workers against one data directory.

## Start with the bit

Try “IT won't let me install packages” or “Kirk screaming Khan but instead it is Patch!!!”. You can quote a line in double quotes. Chat opens on its own page inside Peanut Gallery. Use **Expand** for more space on desktop. On phones the preview sits above the message box. **Gallery** or the browser Back button leaves the editor.

- **Scenes & captions** shows matched dialogue, proposed captions and thumbnails. Choose an option or say “Try scene 2.” Ask for “three drier captions” and follow up with “use caption 2.” The conversation and unsaved previews stay in memory until you leave the editor.
- **Possible scenes** means the library has a candidate source. The app checks searchable embedded tracks for a match and can ask for a line if the moment is uncertain.
- **Bring your own clip** carries the caption into the source picker. Chat can find a video, inspect its public storyboard and a short excerpt, and preview the requested moment. The manual picker also accepts a link and offset.

The workstation launcher enables subscription chat. Amplifier Agent runs the conversation with a limited set of gallery tools. It searches actual subtitles, optionally uses web search to identify the scene, selects a verified match and edits the current draft. The app displays the Agent's reply without adding a greeting or narration. A bare remembered quote keeps the source dialogue. A new joke or replacement caption requires a creative request.

Chat uses GPT-6.1 Sol with low reasoning. The signed-in ChatGPT provider supplies native web search alongside gallery tools. Search references identify scenes, while local subtitle evidence determines the actual source and timestamps. There are no general shell or file tools. See [editor setup](deploy/editor.md). Search and edit results are validated in the gallery under the requesting member's account.

The Windows launcher uses `--warm-library` to index Movies and TV in the background at startup and refresh every 25 minutes. Without that flag, discovery builds the index on demand and reuses it for 30 minutes. Gallery browsing is independent of the scan. A first scene search can wait for indexing. The scanner visits at most 25,000 entries and 1,500 folders up to three levels below each root. It reads up to 32 MiB of same-name SRT sidecars, each up to 512,000 bytes and 5,000 blocks. These bounds are shared across the roots. Embedded tracks are searchable from the editor. No full-library audio transcription or visual recognition runs. Each suggested file must resolve through the viewer's Outtake catalog. Model output never supplies file paths or timestamps. Always check the preview for the right reaction.

## Another take

Open a GIF and choose **Make a version**. Try “Cut the car, we don't need that.” Then ask for another punchline. **Undo** steps back through the last six previews. Only an explicit save adds the GIF to your gallery.

Every chat turn goes to Amplifier Agent, including exact requests like `Caption it "Nope!"`. The model receives the current message, up to ten recent dialogue entries, the active scene options, the unresolved title if any, editable text, relative timing, position and cut constraints. Chat may request relevant subtitle matches through its tools. Media frames, source paths and video stay local. Each request uses its own context. The Agent calls gallery tools to propose and validate edits. The local matcher chooses the actual shot boundaries and Outtake renders the result. Only explicit gallery controls can save, hide or share.

### Local visual edits

For optional matching on a workstation run `python deploy/setup_vision.py` once with the server’s Python and uv available, then restart. This installs CPU inference dependencies in the ignored `.venv/vision` folder and verifies pinned CLIP weights under `TROOP_DATA/vision`. Set `TROOP_VISION` to use a separate model directory. The running app makes no network calls for shot recognition.

The host samples only the current cut, locates transitions and ranks the shots against a description. Try “cut the car at the end” or “keep the woman at the beginning” to pick a particular shot when a subject appears more than once. Shot detection runs locally after the model identifies the requested edit. Matching is approximate. Outtake keeps a single continuous segment, choosing the longer remaining side for an interior removal. It cannot erase a moving object from within the picture. Review the looping preview before saving.

Ask chat to “put the question on the left and the answer on the right, with a pause between them.” Each line can have its own placement. In **Adjust timing or text**, choose a side and height for each line or open **Fine-tune placement** to place its anchor by percentage. The editor keeps the words inside the frame. Lines set to **Default** follow the caption defaults.

When the source is available, the editor reopens the footage at the original times. Trimming keeps timed lines aligned with the footage. Use **Undo** to recover dialogue cut from a preview. **Fine-tune manually** opens the latest preview in the detailed editor for direct control of timing, title and subtitle tracks. A standalone GIF, a missing source or someone else's private YouTube excerpt opens as the saved animation. In that case you can trim or add text, but existing lettering is part of the picture.

**Save edit** keeps a private GIF private. **Save family edit** keeps a shared GIF shared. Each creates a new take and hides the previous one only after a successful save. When you edit someone else’s GIF, the old take is hidden only for you. Favorites stay on the exact version people chose. Follow **Original** to the previous take while you have access to it, or restore it from **Hidden**.

**Save as new…** keeps both GIFs. You can also say “Keep both” in chat. For a new GIF, member accounts get a choice between **Keep private** (the default) and **Add to family**. Cancel to keep working. Only the save buttons commit changes.

## Hidden and delete review

- **Hide** takes a cut out of regular browsing and search. Open **Hidden** to restore it. The tab appears when there is something to show. **Hide for me** affects your own view of another person's GIF.
- Creators and admins can **Hide from family**. People who favorited that version still have it in **Favorites**. The creator and admins can restore it. While it is hidden, its sharing setting is locked.
- Only admins see **Hidden → Delete review**. It lists family GIFs hidden for everyone with zero favorites. The server checks again at confirmation. Nothing expires from review automatically. Removing a curated starter excludes it from this gallery and preserves the shared master file.
- You can permanently **Delete** any of your own private cuts after confirmation, including favorites. An admin cannot see or delete another person's private GIFs. Deleting an export removes its GIF and receipt through Outtake. Source media, separate versions and retained Outtake plans remain.

The workstation operator manages the local gallery. The first profile in the separate account test harness is its admin.

## Sending a reaction

Tap the arrow on a GIF to choose Messages or another app in the phone's share sheet. Peanut Gallery passes the original animated file alone. It never sends a gallery URL or changes household visibility. The recipient gets their own copy. Choose **Share with family** separately in member mode to list a GIF in the household gallery.

Choose **Copy** on the card or in Share to copy the original animated GIF. If an app ignores pasted files, use **Save GIF** or **Save MP4** and attach the download. Peanut Gallery uses FFmpeg locally to turn one pass of the animation into a silent H.264 video with its captions intact. Saving a video leaves the clipboard unchanged.

The Windows workstation uses pywin32 to place a file on the system clipboard. It stages a separate copy in `workstation/clipboard`, removed on replacement, gallery deletion or the next cleanup after 24 hours. The endpoint only accepts local, same-origin workstation requests for a gallery GIF. A network deployment never touches the server’s clipboard. On other devices direct copying depends on browser support for `image/gif`. Use the file sharing or download option when the browser cannot copy the animation.

For phone access, serve the authenticated deployment over trusted HTTPS. See [Web Share file support](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/share) and [WebKit's clipboard formats](https://webkit.org/blog/10855/async-clipboard-api/). Test both iOS and Android with an actual message draft before release. Check that the animation and captions survive, then dismiss the draft. Browser tests emulate touch and intercept file transfers in memory.

## Personalize the gallery

The flying tomato peanut stays to the left of **Peanut Gallery**. Add an optional family image to the right of the name by placing `logo.png` in the `branding` folder under `TROOP_DATA`. Keep the image with the deployment data outside Git.

Use a square transparent PNG up to 2 MiB and 2048 pixels per side. Reload the page to see both images together. The family image doubles as the tab icon and is visible before sign-in. Remove the file to return to the built-in mark alone. No rebuild or restart is needed.

## Separate sharing tests

Running `server.py --port 8788` without the workstation flag keeps the existing account test harness. Use disposable profiles there. **Create test code** invites a second browser profile for 24 hours. GIFs start private. **Family** lists shared cuts. Making a GIF private again blocks future requests, but recipients may have saved copies. The harness has separate accounts, sessions, favorites and exports.

## Configure the video library

Put [library.example.toml](deploy/library.example.toml) in the top-level `TROOP_DATA` directory as `library.toml`. Both launch modes read it there before choosing their own database. Restart the server after changing paths. Use absolute paths readable by the server account. Single quotes preserve backslashes in TOML.

~~~toml
root = '\\fileserver\video'
~~~

This selects `Movies` and `TV` beneath the root. Set `movies` and `tv` individually instead for other folder names, separate disks or a single collection. For example:

~~~toml
movies = '/srv/Films'
tv = '/mnt/Shows'
~~~

`TROOP_NAS` selects a root instead of reading the file. `TROOP_MOVIES` and `TROOP_TV` override either choice per folder. The app has no machine-specific fallback. The gallery and imported clips remain available if the media server is offline. Only grant read access to the video directories. Keep the app's writable data tree separate.

Title search, scene discovery, thumbnails, rendering and version editing use these directories. For new cuts the app also stores the source collection and relative filename so a new mount can find the footage. Example recipes can carry the same information under `media`, e.g. `{"kind":"Movies","relative":"Film/Film.mkv"}`. Keep the original filename and file size. Source access remains subject to Outtake's root checks. Private imports stay within their owner's data tree.

## Hosted family gallery

Follow the [Linux host guide](deploy/house_apps/README.md). Use a separate HTTPS origin, the NAS account broker and one container per gallery. The database and exports live on the server. The read-only library mounts use /media/Movies and /media/TV inside the container. Workstation sessions and test accounts stay local. New galleries are empty. Add a personal logo or examples separately in the private data directory if desired.

The base container provides local search, subtitle matching, editing and rendering. Chat needs a model. The [optional private editor worker](deploy/editor.md) runs GIF jobs separately from the web service. Without a connection the UI marks chat offline. A request for social context needs the relevant text pasted into chat. A kept draft lives only in its tab until you choose **Save GIF**. NAS users can use the account menu for passkeys and sign-out. Administrators also have an Updates link.

Inviting someone gives them search, preview and GIF-making access to **all** configured Movies and TV sources. Choose a smaller curated root with the same two subfolders using TROOP_NAS if desired. This app separates people at the HTTP layer. Anyone with host access to the data directory can read the files. Protect it and backups with OS permissions.

## Optional scene search

The app owns the narrow editing conversation. Outtake already runs Amplifier Agent for its bounded find operation. There is no second agent, shell tool, arbitrary file access through chat or general chat endpoint.

- **Use Amplifier.cmd** enables personal ChatGPT search on this workstation. It reads the model name from Amplifier settings and runs Amplifier Agent’s credential resolver. The resolver can copy an earlier login into Agent’s current OAuth cache. It preserves the original. Outtake checks the current cache. Only the model name goes into workstation/owner-model.txt. Refresh the gallery. No login is launched by this path or by a search. If reauthentication really is needed, `server.py --workstation --chatgpt-login` starts Outtake’s device login. TROOP_CHATGPT_MODEL overrides the model name. Remove the saved name and unset that variable to disable the integration.
- **Family Gemini**. Set TROOP_GEMINI_MODEL and GOOGLE_API_KEY (or GEMINI_API_KEY) in the server process environment, then restart. Use an API project with appropriate access and spending limits. The owner continues to use personal ChatGPT when configured. This setting is separate from the private worker. A failed provider request never silently switches providers.
- **Disclosure**. In the editor, only the explicit smart search button sends a request. Each search gets the entered clue and one selected file's label, metadata and permitted subtitle excerpts. Frames are off by default and require an extra check. A request allows at most 12 sampled stills, six model calls and 16 tool calls. Outtake retains evidence and proposals for review. Raw audio and video stay local. Check each proposal and its uncertainty. Manual edits operate on the cut. Further smart queries are new searches.

The Outtake smart search button uses its own provider settings. Personal Amplifier credentials are unavailable to other users. Review [Codex authentication](https://developers.openai.com/codex/auth/) and [Gemini API billing](https://ai.google.dev/gemini-api/docs/billing) when selecting a provider.

## Storage and retention

Data defaults to the sibling projects/loop-troop folder. TROOP_DATA overrides it. Keep this outside any source root and outside Git. Back up the entire directory with the server stopped, including SQLite, export directories and retained state. Preserve paths when restoring because Outtake receipts and plans reference absolute files.

| Location | Contents and lifetime |
| --- | --- |
| gallery.db | Account password hashes, invitations, session hashes, favorites, visibility, hidden items, removed starters, version links, editor settings and title/caption index. Session and invite expiry is checked on use. |
| workstation/ | Separate gallery.db and people/workstation/ tree for local use. Curated examples and their recipes are common to both galleries. |
| examples | Optional curated GIFs visible in All GIFs and, for signed-in members, Family. Basenames are display titles. An optional same-name JSON file supplies film, caption and keywords for search. Keep source paths, plans and receipts outside this folder. Open `/?q=your%20phrase` to filter the gallery without sending a model request. |
| recipes | Optional server-only starter cut information. After verifying a GIF against its receipt, save the plan fields start, end, source, overlay, cues and captions_enabled as JSON named with the lowercase SHA-256 digest of the exact GIF bytes plus .json. Back up these records with the gallery. |
| people/<user>/recuts | Private silent MP4s made from saved animations when the original source is unavailable. The host expires these working files after seven days. |
| people/<user>/exports | Outtake publishes each saved GIF and receipt together. The app serves the same bytes after an access check. Startup adds missing receipts back into the gallery as private. Keep the DB for visibility and favorites. |
| people/<user>/state | Per-source Outtake discovery, plans, caption evidence, findings and review state. Retained independently of preview media. |
| people/<user>/imports | Private, keyed YouTube excerpts. The video ID, offset and import time remain in source.json for provenance. Unused source MP4s expire after seven days. Saving a tracked-word edit retains its private original for reopening. |
| Temporary directories | Previews disappear after the response bytes are read. Download staging is removed on normal exit. |

Outtake takes local files. For a [permitted YouTube download](https://www.youtube.com/t/terms), paste an HTTPS video or Shorts URL and set the offset. The app rebuilds a single canonical URL, requests up to 20 seconds, and normalizes to silent H.264. It uses no cookies, playlist, login or access-control bypass. Repeating the same video and start time reuses that person's file. Recent clips appear on the YouTube tab. Limit 30 cached segments per person, 32 MiB each. The host checks expiry on startup, hourly and on access to imports. Seven-day expiry leaves saved GIFs, metadata and Outtake evidence intact. A new download may be needed to edit the source again. Some videos and older yt-dlp versions will not work.

Big files may take time to fingerprint. Outtake rejects HDR and rotated video. Output is a silent mobile GIF up to 12 seconds, 480 pixels wide, 10 fps and 32 MiB. A long caption wraps or prompts for shorter text. The gallery works without the NAS. Rendering, smart search and downloads share one lock. Closing a dialog does not cancel in-flight server work.

## Local development

The reference development environment uses Python 3.12, Outtake 261ee78 with the smart and surface extras, FastAPI 0.162.5, Uvicorn 0.54.0, FFmpeg/FFprobe and yt-dlp on PATH. For a separate environment install the sibling Outtake package with its smart and surface extras, FastAPI, Pillow, Uvicorn and httpx for tests. Runtime web assets have no CDN or JS build dependency.

Run from this checkout in PowerShell.

~~~powershell
..\outtake\.venv\Scripts\python.exe -m unittest discover -s tests -v
$env:NODE_PATH = (npm root -g)
node tests/browser.cjs
node tests/browser.cjs --workstation
node tests/browser.cjs --phones
node tests/browser.cjs --phones --webkit
~~~

The browser tests use Node, Playwright and disposable sibling projects/loop-troop-checks data roots on ports 18787 through 18790. FFmpeg supplies a test video in each isolated library. They never seed the running gallery.

The optional Windows paste test **replaces your clipboard** with a disposable GIF. Run `node tests/windows-copy.cjs --replace-clipboard --edge` with Edge installed, or omit `--edge` for Chromium. It exercises the workstation on port 18797 and checks that Ctrl+V in a second local tab delivers the original GIF before and after saving an MP4. It does not open a social network or post anything.

The phone tests check startup with the built-in mark alone, then add a temporary PNG and exercise portrait and landscape. Chromium emulates Galaxy S9+, Galaxy S24, Pixel 5 and Pixel 7. WebKit emulates iPhone SE, SE (3rd generation), 15 Pro and 15 Pro Max. The tests check the header, search, GIF actions, preview and access to Save. Each run writes screenshots under its temporary directory. These are browser profiles. A real device is still needed to check the native share sheet, software keyboard and messaging app.

The integration suite uses disposable SDR footage, real subtitle hits, Outtake rendering, GIF decode, access checks, receipt recovery and a simulated network download with real FFmpeg processing. Provider calls are stubbed. The browser suite exercises two isolated accounts, invitations, phone and desktop layouts, re-captioning, timing, export, filtering, favorites and revocation. Neither suite proves live model access or live YouTube availability.

For movies without searchable subtitles, put a verified SRT in the gallery data directory under `captions/Movies/` or `captions/TV/`, mirroring the video’s relative path and replacing the extension with `.srt`. These captions are available for family scene search and take precedence over automatic extraction.
