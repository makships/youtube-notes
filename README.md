# youtube-notes

Downloads YouTube video transcripts and generates detailed, editorial-style summarized notes. Powered by [Fuel iX](https://api.fuelix.ai) (Claude Haiku/Sonnet) with prompt caching, recipes-as-data, and resumable batch processing.

## Status

**Phase 2 complete (2026-05-18).** All 18 modules shipped. 234 tests passing. Full `yt-notes` CLI with 6 commands. Phase 3 (Google Drive ingestion) and Phase 4 (FastAPI local UI) in backlog.

## What it does

- Fetch transcripts from individual YouTube videos or entire playlists
- Summarize each transcript into structured, detailed editorial notes using a recipes-as-data pipeline
- Render notes as a styled HTML document (clickable timestamps, TOC, callouts, mermaid diagrams)
- Save notes as markdown with structured frontmatter (topic, tags, cost metadata)
- Resumable batch processing with per-video state tracking
- Prompt caching as an invariant — multi-recipe runs pay ~10% cost per subsequent call

## Layout

```
youtube-notes/
├── scripts/        Python modules
│   ├── sources/    Source protocol + YouTube source implementations
│   ├── recipes/    Recipe loader + Fuel iX runner
│   └── renderer/   Markdown → HTML post-processor + editorial template
├── recipes/        Recipe definition files (notes.md, _taxonomy.md)
├── docs/           PRD, architecture, session log, backlog, evals, ideas
├── fixtures/       Synthetic sample inputs for testing
├── tests/          Pytest tests (234 passing)
├── CLAUDE.md       Agent-facing project context
├── LICENSE         MIT
└── README.md       (this file)
```

## Getting started

```bash
# Clone and install
git clone https://github.com/makships/youtube-notes.git
cd youtube-notes
python -m venv .venv && source .venv/bin/activate
pip install -e .                    # installs the yt-notes command
pip install -r requirements-dev.txt # only to run the tests

# Point it at your LLM (see "Use your own LLM" below for the full list)
export LLM_BASE_URL=https://openrouter.ai/api/v1
export LLM_API_KEY=your_key_here
export LLM_MODEL_HAIKU=anthropic/claude-haiku-4.5
export LLM_MODEL_SONNET=anthropic/claude-sonnet-4.5

# Run tests
python -m pytest -q

# Generate notes for a video
yt-notes video https://www.youtube.com/watch?v=<video-id>

# Generate notes from a playlist
yt-notes playlist https://www.youtube.com/playlist?list=<list-id>

# Batch from a file of URLs
yt-notes batch urls.txt

# Check status of a batch job
yt-notes status <job-id>

# Re-derive an existing note (fetches the transcript again; YouTube only)
yt-notes rederive <video-id> --recipe transcript

# Re-tag notes with updated taxonomy
yt-notes retag
```

## Use your own LLM

The pipeline calls any OpenAI-compatible chat-completions endpoint. Fuel iX (https://api.fuelix.ai) is the default; set the variables below to use another endpoint.

| Variable | Needed | What it does |
| --- | --- | --- |
| `LLM_BASE_URL` | yes, for a non-default endpoint | Endpoint root, with or without a trailing `/v1` (e.g. `https://openrouter.ai/api/v1`, `http://localhost:4000` for a LiteLLM proxy, `http://localhost:11434/v1` for Ollama) |
| `LLM_API_KEY` | yes (any non-empty value for local servers) | Bearer key for that endpoint; falls back to `FUELIX_API_KEY`, then the macOS Keychain |
| `LLM_MODEL_HAIKU` | yes | Default model, used for every note |
| `LLM_MODEL_SONNET` | yes | Upgrade model, used with `--sonnet` and automatically for long videos |
| `LLM_PROMPT_CACHE` | optional | Set to `0` if the endpoint rejects Anthropic-style `cache_control` content blocks. Leave on for Claude models: it cuts repeat cost to about 10% |
| `LLM_TRANSCRIBE_MODEL` | only for Google Drive or local audio | Speech-to-text model at `/v1/audio/transcriptions` (default `whisper-1`). YouTube videos use captions and need no speech model |

Example using OpenRouter:

```bash
export LLM_BASE_URL=https://openrouter.ai/api/v1
export LLM_API_KEY=sk-or-...
export LLM_MODEL_HAIKU=anthropic/claude-haiku-4.5
export LLM_MODEL_SONNET=anthropic/claude-sonnet-4.5
yt-notes video "https://www.youtube.com/watch?v=VIDEO_ID"
```

- The endpoint must support JSON mode (`response_format: {"type": "json_object"}`), because each note is extracted as one JSON object.
- Costs printed by the tool come from `config/model-pricing.yaml`. A model not listed there is priced at the most expensive listed rate, so add a row for your model to see accurate costs.
- Smaller models may fail the JSON spec check more often. The pipeline retries once and tells the model what failed.

## Architecture

![Architecture](docs/architecture.png)

A command or the local web page turns a video, playlist or Drive file into a transcript, writes notes through a model gateway, and saves one folder per video that can be mirrored to Google Drive. Re-render with `node docs/design/architecture/render.mjs docs/design/architecture/architecture.layout.mjs --out docs --name architecture`; add `--check` to verify the committed SVG matches the layout.

## Tech stack

| Component | Choice |
|---|---|
| Transcript fetch | `youtube-transcript-api` (primary) + `yt-dlp` (fallback) |
| LLM gateway | [Fuel iX](https://api.fuelix.ai) — OpenAI-compatible |
| Models | `claude-haiku-4-5-20251001` (default), `claude-sonnet-4-6` (`--sonnet`) |
| HTML rendering | `mistune` (markdown → HTML, tables plugin) |
| CLI | `typer` |
| Lint / format | `ruff` (Black-compatible) |

## License

MIT — see [`LICENSE`](LICENSE).
