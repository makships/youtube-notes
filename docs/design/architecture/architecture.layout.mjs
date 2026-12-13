// Architecture of the YouTube notes tool. Facts come from CLAUDE.md, README.md, docs/architecture.md,
// docs/DRIVE-SYNC.md, pyproject.toml and scripts/ (cli.py, server.py, sources/, transcript.py,
// drive_transcript.py, local_transcript.py, recipes/, cost.py, tagging.py, renderer/, index_writer.py, state.py).
// Render: node docs/design/architecture/render.mjs docs/design/architecture/architecture.layout.mjs --out docs --name architecture

const X = [32, 322, 612, 902]; // card columns
const W = 226;

export default {
  ariaLabel:
    "Architecture of a tool that turns videos into study notes. A command-line tool and a local web page both start a run. A source list turns a link, playlist, batch file or Drive link into videos and skips those already finished, using saved per-video state. A YouTube route fetches published captions, and a file route downloads a Drive file with rclone, extracts audio with ffmpeg and transcribes it. The recipe runner sends the transcript to a model gateway, which returns the notes text, and checks a cost cap first. A tag check holds topics to a fixed list, and a renderer builds a styled HTML page. Notes land in one folder per video. A staging copy and index are mirrored to a Google Drive folder with rclone.",
  logos: "./logos",
  panels: [
    { x: 600, y: 44, w: 250, h: 176, title: "Video files", sub: "Google Drive or the disk" },
    { x: 890, y: 44, w: 250, h: 176, title: "Outside service", sub: "model gateway" },
    { x: 20, y: 240, w: 250, h: 270, title: "Entry points", sub: "on the laptop" },
    { x: 310, y: 240, w: 250, h: 370, title: "Plan the run", sub: "on the laptop" },
    { x: 600, y: 240, w: 250, h: 290, title: "Get a transcript", sub: "on the laptop" },
    { x: 890, y: 240, w: 250, h: 400, title: "Write the notes", sub: "on the laptop" },
    { x: 600, y: 560, w: 250, h: 150, title: "Outside service", sub: "video site" },
    { x: 20, y: 745, w: 830, h: 170, title: "Saved on the laptop", sub: "local files are the record" },
    { x: 890, y: 745, w: 250, h: 170, title: "Outside service", sub: "Google Drive" },
  ],
  cards: [
    { id: "vf", x: X[2], y: 120, w: W, h: 80, icon: "bucket", name: "Video file", lines: ["on Drive, or on the", "laptop disk"] },
    { id: "gw", x: X[3], y: 120, w: W, h: 80, icon: "claude", name: "Model gateway", lines: ["Claude Haiku or Sonnet,", "and speech-to-text"] },

    { id: "cli", x: X[0], y: 300, w: W, h: 80, icon: "python", name: "yt-notes CLI", lines: ["video, playlist, batch,", "re-derive, sync"] },
    { id: "web", x: X[0], y: 410, w: W, h: 80, icon: "fastapi", name: "Local web page", lines: ["runs the same pipeline", "with progress and cost"] },

    { id: "src", x: X[1], y: 346, w: W, h: 98, icon: "list", name: "Source list", lines: ["link, playlist, batch", "file or Drive link", "become videos"] },
    { id: "state", x: X[1], y: 510, w: W, h: 80, icon: "json", name: "Resume state", lines: ["one file per video;", "finished ones skipped"] },

    { id: "file", x: X[2], y: 300, w: W, h: 98, icon: "rclone", name: "File route", lines: ["download, pull audio,", "transcribe speech"], tech: ["ffmpeg"] },
    { id: "yt", x: X[2], y: 410, w: W, h: 98, icon: "feed", name: "YouTube route", lines: ["published captions,", "subtitle fallback"] },

    { id: "run", x: X[3], y: 300, w: W, h: 98, icon: "code", name: "Recipe runner", lines: ["recipe file, cost cap", "check, cached transcript", "sent to the gateway"] },
    { id: "tag", x: X[3], y: 425, w: W, h: 80, icon: "list", name: "Tag check", lines: ["fixed topic list,", "five tags at most"] },
    { id: "rend", x: X[3], y: 540, w: W, h: 80, icon: "markdown", name: "Renderer", lines: ["markdown to a styled", "page, linked timestamps"] },

    { id: "ytsite", x: X[2], y: 610, w: W, h: 80, icon: "globe", name: "YouTube", lines: ["captions and playlist", "details"] },

    { id: "notes", x: X[0], y: 805, w: W, h: 98, icon: "bucket", name: "Notes folder", lines: ["one folder per video:", "notes, page, text"], tech: ["markdown"] },
    { id: "stage", x: X[1], y: 805, w: W, h: 98, icon: "db", name: "Drive staging", lines: ["flat-named copies and", "an index of all videos"] },
    { id: "rc", x: X[2], y: 805, w: W, h: 80, icon: "rclone", name: "rclone sync", lines: ["yt-notes sync-drive"] },
    { id: "drive", x: X[3], y: 805, w: W, h: 80, icon: "cloud", name: "Drive folder", lines: ["a mirror; the index", "opens as a sheet"] },
  ],
  edges: [
    // Both entry points start a run through the source list.
    { points: (c) => [[c.cli.r, c.cli.cy], [290, c.cli.cy], [290, c.src.cy], [c.src.l, c.src.cy]], label: "run", labelAt: [276, 332], labelAnchor: "start" },
    { points: (c) => [[c.web.r, c.web.cy], [290, c.web.cy], [290, c.src.cy]], head: false },
    { from: "src", to: "state", label: "skips done", labelAt: [441, 484], labelAnchor: "start" },
    { points: (c) => [[c.src.r, c.src.cy], [580, c.src.cy], [580, c.file.cy], [c.file.l, c.file.cy]] },
    { points: (c) => [[c.src.r, c.src.cy], [580, c.src.cy], [580, c.yt.cy], [c.yt.l, c.yt.cy]] },
    { from: "vf", to: "file", x: 800, label: "video", labelAt: [806, 235], labelAnchor: "start" },
    { from: "ytsite", to: "yt", x: 800, dashed: true, label: "captions", labelAt: [806, 553], labelAnchor: "start" },
    { from: "gw", to: "run", x: 1090, dashed: true, label: "notes text", labelAt: [1084, 235], labelAnchor: "end" },
    { from: "file", to: "run", label: "text", labelAt: [870, 341], labelAnchor: "middle" },
    { points: (c) => [[c.yt.r, c.yt.cy], [870, c.yt.cy], [870, c.run.cy], [c.run.l, c.run.cy]] },
    { from: "run", to: "tag" },
    { from: "tag", to: "rend" },
    { points: (c) => [[c.rend.cx, c.rend.b], [c.rend.cx, 726], [230, 726], [230, c.notes.t]], label: "saves", labelAt: [560, 720], labelAnchor: "middle" },
    { from: "notes", to: "stage", label: "hard links", labelAt: [290, 836], labelAnchor: "middle" },
    { from: "stage", to: "rc" },
    { from: "rc", to: "drive", label: "copies", labelAt: [880, 836], labelAnchor: "middle" },
  ],
  key: { x: 20, y: 44, w: 250, states: ["live"], flowLabel: "data flow; dashed: read or return" },
};
