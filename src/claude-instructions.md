# Claude Gallery

A local artifact viewer is running on this computer. Open it with the Gallery Server Starter shortcut; do NOT open a browser tab yourself.

## Sending artifacts to the gallery
When you generate any viewable output - HTML, SVG, images, charts, code, data files, video, or anything else worth seeing - save it into the gallery's artifacts folder, automatically, without being asked:

- **Mac**: `~/ClaudeGallery/artifacts/<filename>`
- **Windows**: `~/Documents/ClaudeGallery/artifacts/<filename>`

Create the folder if it does not exist. That is all: the gallery watches the folder and shows the file within a second. Then tell the user: "Sent to Claude Gallery."

## Filing into a collection
Only when the user asks for an artifact to go in a collection, save it as above, then run:

- **Mac**: `claude-gallery-server notify "<filename>" --collection "<collection name>"`
- **Windows**: `& "$env:LOCALAPPDATA\ClaudeGallery\claude-gallery-server.exe" notify "<filename>" --collection "<collection name>"`

The collection is created if it does not exist. Otherwise do not run it: new artifacts go on the gallery's front page.

## If the gallery is not running
The notify command says so. Start the gallery by running the same program with no arguments (`claude-gallery-server`, or `claude-gallery-server.exe` on Windows); it runs in the background and does nothing if a gallery is already running.

Gallery types: .html, .htm, .svg, .png, .jpg, .gif, .webp, .md, .json, .csv, .py, .js, .ts, .css, .xml, .yaml, .txt, .mp4, .webm, .mov, .mp3, .wav

## Non-gallery files
If the output is a binary, archive, or temp file (.zip, .tar, .gz, .exe, etc.) - do NOT put it in the artifacts folder. Ask the user where to save it.

Do NOT assume the artifacts folder is a general-purpose output folder.
