# Gallery

![The gallery open in Chrome at localhost:7477: a pinned dashboard and collection above a line, then collections, a video, a CSV table, JSON, Markdown and Python cards](assets/gallery-demo.png)

**Gallery is where you review and manage what your AI makes.** Every web page, chart, document, data file, image and video your AI tools produce appears in one place, in your browser, the moment it is saved. Each card is the actual file on your computer: open it to read it, edit it, export it or file it away. Think of it as File Explorer or Finder, built for AI-generated artifacts.

In this README those files are called **artifacts**. The gallery is a web page on your own computer, usually at **http://localhost:7477**. That address only works on your computer; nobody else can open it.

## Supported file types

| Kind | File types | On the card | When opened |
|---|---|---|---|
| Web pages and vector images | `.html` `.htm` `.svg` | A picture of the page | Shown as it renders; editable with a live preview |
| Images | `.png` `.jpg` `.jpeg` `.gif` `.webp` | The image | Shown in full |
| Video | `.mp4` `.m4v` `.webm` `.mov` `.mkv` | A frame from the video | Player with seeking |
| Audio | `.mp3` `.wav` `.m4a` `.aac` `.ogg` `.flac` | The type | Player |
| Documents | `.md` | The heading and first paragraph | Rendered, side by side with the source; editable |
| Data | `.json` `.csv` | The opening, laid out | JSON formatted, CSV as a table; editable |
| Code and config | `.py` `.js` `.ts` `.css` `.xml` `.yaml` `.yml` | The first lines, coloured | Coloured code; editable |
| Diagrams | `.mermaid` `.mmd` | The first lines | Drawn as a diagram; editable |
| Text | `.txt` `.srt` | The first lines | Plain text; editable |

Any other file in the artifacts folder still gets a card, with its type shown.

## Features

**Getting artifacts in**
- **Your AI saves them.** The gallery watches its folder, so anything saved there appears within a second. Claude Code is set up by the installer, and other AI agents can be set up in one step (see [Connect your AI](#connect-your-ai)).
- **Paste anywhere.** Click the gallery and press **Ctrl+V** (**Cmd+V** on a Mac) to paste text, code, a web page or a copied file straight from a chat. The gallery recognises what you pasted and opens it. It stays unsaved until you choose **Save to gallery**, and the gallery asks before you leave without saving.
- **Drag and drop** files onto the page, or use **Import files**.
- **Link large files instead of copying them.** Paste the path of a video or image (for example `D:\Renders\cut-03.mp4`) and the gallery shows it from where it is.

**Finding and organising**
- **Search** by name, and **filter** by file type with one click.
- **Group by** file type or date, and fold each group.
- **Collections** gather related artifacts under one card, showing a few of the artifacts inside. Open a collection to see only its artifacts. While you look at an artifact, the folder button at the top right adds it to a collection, or moves it to another one.
- **Pins** keep chosen artifacts and collections at the top, above a dividing line.
- **Select…** to act on several artifacts at once: add them to a collection, pin them or delete them.

**Reviewing and editing**
- **Edit** Markdown, HTML, code and data in the gallery, with a live preview beside the text. Each save keeps the previous version, and the last 10 can be undone.
- **Preview** shows only the rendered side of a document, centred for reading.
- **View as** shows a file as a different type, for example a `.txt` that is really Markdown.
- **Export** downloads the file as it is. Markdown can also be saved as HTML, Word or PDF; HTML as PDF or a PNG screenshot; diagrams as SVG or PNG.
- **Open in tab** opens the artifact on its own, and the trash button deletes the one you are looking at.
- **Back** returns to the same place in the grid you left.

## Install

### Windows
1. Download `ClaudeGallery-Setup.exe` from [Releases](https://github.com/HyperBioGhost/claude-gallery/releases/latest) and open it.
2. Windows may show "Windows protected your PC", because the installer is not signed. Click **More info**, then **Run anyway**. On a laptop your company manages, check with your IT team if it is blocked.
3. Click **Next** through the installer and **Finish**.

### Mac
Download `ClaudeGallery.pkg` from [Releases](https://github.com/HyperBioGhost/claude-gallery/releases/latest). macOS blocks it at first because it is not signed by Apple. To open it anyway, use one of these:

**Option A:** right-click (or Control-click) the `.pkg` file and choose **Open**. In the dialog that appears, click **Open**.

**Option B:** if the dialog has no **Open** button, go to **System Settings → Privacy & Security**, scroll down to "ClaudeGallery was blocked" and click **Open Anyway**.

**Option C** (Terminal): type `sudo xattr -r -d com.apple.quarantine ` (with the space at the end), drag the `.pkg` into the Terminal window and press Enter. Type your Mac password when asked; it does not show as you type. Then double-click the `.pkg`.

**OneDrive:** Gallery does not support OneDrive folders, and using one may cause unexpected issues. If your Documents folder is inside OneDrive, the installer says so; the gallery page says so too whenever its folder is inside OneDrive.

### Check it worked
Double-click **Gallery Server Starter** on your Desktop (on Windows it is also in the Start menu). It opens the gallery, starting it first if needed. The gallery runs in the background and starts with your computer, usually at **http://localhost:7477**.

If another program on your computer already uses that address, the gallery takes the next free one (7478, 7479 and so on) and says so at the top of its page. The Gallery Server Starter shortcut always opens the right address.

### Connect your AI

The gallery watches its artifacts folder: **anything saved there appears within a second**, whichever program saved it. Copying files in with File Explorer or Finder works too.

| Your AI | How its artifacts reach the gallery |
|---|---|
| **Claude Code** | Set up by the installer, on Windows and Mac. Claude saves each artifact into the artifacts folder. This works even if you install Claude Code after the gallery. |
| **Another AI agent** (Codex, Kiro, Cursor and similar) | Tell it to save its artifacts into the artifacts folder. For it to do so every time, and to file into collections when you ask, open [the gallery instructions](https://github.com/HyperBioGhost/claude-gallery/blob/main/src/claude-instructions.md), copy all of it, and paste it into the place your agent reads standing instructions from. Common ones: for Codex, a file named `AGENTS.md` in your project folder; for Kiro, a new `.md` file in your project's `.kiro/steering` folder; for Cursor, **Settings → Rules → User Rules**. |
| **A chat AI** that cannot save files (for example a chatbot in your browser) | Copy its output and paste it into the gallery with **Ctrl+V** (**Cmd+V** on a Mac), or drag files onto the page. |

The artifacts folder is `Documents\ClaudeGallery\artifacts` on Windows, and `ClaudeGallery/artifacts` in your home folder on a Mac. To check it works, ask your AI to make a small web page. It should appear in the gallery within a few seconds.

To have an artifact go straight into a collection, say so when you ask for it, for example "make the deck and put it in the Category Playbook collection". An AI with the gallery instructions saves the file and runs the gallery's `notify` command with the collection's name; the gallery creates the collection if it does not exist yet. Otherwise new artifacts land on the gallery's front page.

## Update

When a newer version is out, a **"vX.Y.Z available"** button appears at the top of the gallery page, beside the version number. The gallery checks each time the page opens; a new release can take up to six hours to show.

1. Click it. It opens the release page.
2. Download the installer for your computer and run it, as you did to install. It stops the running gallery, replaces it and starts the new version. It also brings the gallery's instructions for Claude Code up to date, leaving the rest of your instructions as they were.
3. Refresh the gallery page. The version number now shows the new version.

Your artifacts, collections and pins stay as they are. They live in the artifacts folder, which installing never touches: `Documents\ClaudeGallery\artifacts` on Windows, and `ClaudeGallery/artifacts` in your home folder on a Mac.

If you pasted the gallery instructions into another AI agent, paste the latest version of [the instructions](https://github.com/HyperBioGhost/claude-gallery/blob/main/src/claude-instructions.md) over the old ones after updating.

## Uninstall

**Windows:** Settings → Apps → Claude Gallery → Uninstall. This also removes the gallery's instructions from your `CLAUDE.md`. Your artifacts stay in `Documents\ClaudeGallery\artifacts` until you delete the folder.

**Mac:** in Terminal, run these four commands. The first stops the gallery; the others remove what the installer put on your Mac and ask for your password.

```bash
launchctl bootout gui/$(id -u)/com.claude-gallery.server
sudo rm /Library/LaunchAgents/com.claude-gallery.server.plist /usr/local/bin/claude-gallery-server /usr/local/bin/open-claude-gallery
sudo rm -r /Library/ClaudeGallery
sudo pkgutil --forget com.claude-gallery.server
```

Then open your `CLAUDE.md` (see below) and delete everything from `<!-- claude-gallery-start -->` to `<!-- claude-gallery-end -->`. Your artifacts stay in `ClaudeGallery/artifacts` in your home folder until you delete the folder.

If you pasted the gallery instructions into another AI agent, delete them from there too.

## More details

**About CLAUDE.md.** Claude Code reads standing instructions from a file named `CLAUDE.md`, in a folder named `.claude` in your home folder: `C:\Users\<your name>\.claude\CLAUDE.md` on Windows, `~/.claude/CLAUDE.md` on a Mac (`~` means your home folder). The installer adds the gallery's instructions there, between the lines `<!-- claude-gallery-start -->` and `<!-- claude-gallery-end -->`, and leaves the rest of the file alone. The `.claude` folder is hidden: on a Mac, press **Cmd+Shift+G** in Finder and type `~/.claude`; on Windows, paste `%USERPROFILE%\.claude` into the File Explorer address bar.

**Privacy.** The gallery only accepts connections from your own computer, and only the gallery page itself can change artifacts: other websites open in your browser cannot. Checking for a new version is the only request it makes to the internet. To turn that off, set `CLAUDE_GALLERY_NO_UPDATE_CHECK` to `1` and restart the gallery: on Windows run `setx CLAUDE_GALLERY_NO_UPDATE_CHECK 1` in PowerShell, on a Mac run `launchctl setenv CLAUDE_GALLERY_NO_UPDATE_CHECK 1` in Terminal.

**Where things are kept.** Collections and pins never move files on disk; they are kept in `collections.json` in the artifacts folder. Earlier versions of edited files are in a hidden `.history` folder there.

**Reporting a problem.** Activity and errors are logged to `gallery.log`, in `Documents\ClaudeGallery` on Windows and `ClaudeGallery` in your home folder on a Mac. Attach it to a report on the [Issues page](https://github.com/HyperBioGhost/claude-gallery/issues).

[//]: # (そうしろと囁くのよ、私のゴーストが)
