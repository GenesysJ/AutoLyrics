# Lyric Batcher

A Docker-ready web application that scans audio files, searches for lyrics, validates likely matches with fuzzy metadata scoring, writes lyrics into audio tags, and returns **all uploaded files** in a ZIP archive. Files are never discarded just because no lyrics were found.

The project is intentionally split into independent modules so that new lyric providers, archive types, audio containers and matching strategies can be added without rewriting the web app.

## Features

- Drag-and-drop upload for individual files, multiple files, folders and archives.
- ZIP, TAR, TAR.GZ, TGZ, TAR.BZ2, TBZ2, TAR.XZ and TXZ extraction.
- Recursive folder scan and filename-based metadata fallback (`Artist - Title.ext`).
- Reads existing lyrics and preserves them unless **Overwrite existing lyrics** is enabled.
- Optional preference for synchronized LRCLIB lyrics; plain lyrics are used when synchronized text is unavailable.
- Title cleanup for common noise such as `Extended Mix`, `Radio Edit`, `Remaster 2021`, `Official Audio` and featured-artist suffixes.
- Fuzzy matching across title, artist, album and track duration. Low-confidence matches are rejected instead of being written.
- LRCLIB first, then Lyrics.ovh as an optional fallback.
- Per-file report, progress updates and a result archive that includes audio files with no match, existing lyrics, unsupported files and other non-audio files.
- Safe tag writes: a temporary backup is restored if a metadata write fails.
- Archive protections for path traversal, symlinks, encrypted ZIP entries, suspicious compression ratios, file counts and expanded size.

## Quick start with Docker

```bash
docker compose up --build
```

Open <http://localhost:8000>.

The default Compose setup stores workspaces and result archives in the named volume `lyric-batcher-data`. The job registry itself is in memory, so old job links are not recoverable after a container restart. Workspaces are not automatically purged; remove the volume to clear them. To stop the service:

```bash
docker compose down
```

To remove stored jobs as well:

```bash
docker compose down -v
```

## Run locally

Python 3.12 or newer is recommended.

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env
python -m lyric_batcher
```

Then open <http://localhost:8000>.

## Configuration

Copy `.env.example` to `.env` and adjust values before starting the container. Docker Compose passes through the variables shown there.

| Variable | Default | Description |
|---|---:|---|
| `DATA_DIR` | `/data` | Workspace and output archive directory. |
| `LRCLIB_APP_ID` | empty | Optional registered LRCLIB application ID. |
| `LRCLIB_API_KEY` | empty | Optional server-side LRCLIB API key. Keep it secret. |
| `LYRIC_BATCHER_USER_AGENT` | built-in | Identifies this client to LRCLIB. Replace the example URL with a real project URL or contact address before regular use. |
| `ENABLE_LYRICS_OVH` | `true` | Enable the second provider. |
| `MAX_UPLOAD_BYTES` | `2147483648` | Maximum total size of uploaded files (2 GiB). |
| `MAX_EXTRACTED_BYTES` | `5368709120` | Maximum extracted content (5 GiB). |
| `MAX_ARCHIVE_FILES` | `10000` | Maximum extracted entries per job. |
| `MAX_UPLOAD_FILES` | `5000` | Maximum multipart upload items. |
| `HTTP_TIMEOUT_SECONDS` | `12` | Provider request timeout. |
| `PROVIDER_DELAY_SECONDS` | `0.75` | Minimum delay between LRCLIB requests. |

LRCLIB documents anonymous access and optional registration. Its current documentation estimates about 90 requests/minute for clients with an identifying User-Agent, recommends sequential requests with a 200–500 ms delay, and requires clients to honor `Retry-After` on HTTP 429/503 responses. This app serializes LRCLIB requests across jobs, uses a conservative 750 ms default spacing, adds retry jitter and honors `Retry-After`. See <https://lrclib.net/docs>.

Lyrics.ovh documents `GET /suggest/{term}` and `GET /v1/{artist}/{title}`; its suggestion endpoint returns Deezer matches. The fallback uses those suggestions to validate artist/title similarity before requesting text. See <https://github.com/NTag/lyrics.ovh>.

## Matching strategy

The matching score is deliberately conservative:

- Title: 56%
- Artist: 34%
- Album: 5% (when available)
- Duration: 5% (when available)

Text comparison combines normalized ratio, token-sort and token-set similarity. Accents, punctuation, casing and common feature labels are normalized. Known release/edit annotations are removed from the **search representation only**; original audio metadata is not renamed or rewritten.

The default acceptance threshold is 88/100. Raise it for large libraries or ambiguous titles. Files below the threshold are returned unchanged and marked as `low_confidence` in the report. Confidence is capped when the local artist tag or the provider's artist metadata is missing, to avoid trusting title-only matches too easily.

## Audio metadata

Mutagen is used to inspect and edit supported containers, including MP3, WAV/AIFF, FLAC, MP4/M4A, Ogg Vorbis, Opus, ASF/WMA, APE, Musepack, WavPack, OptimFROG and True Audio. The supported formats are documented by Mutagen: <https://mutagen.readthedocs.io/en/latest/>.

Lyrics are written to the conventional field for each container: ID3 `USLT` for MP3, WAV and other ID3-backed audio, `©lyr` for MP4, `LYRICS` comments for Vorbis-family containers, and corresponding ASF/APE fields where supported. For MP3/ID3 files, timestamped LRC input is also converted into the native synchronized `SYLT` frame alongside an unsynchronized text companion. Other containers retain LRC timestamps in their lyrics text field. Formats that cannot be written safely are reported instead of being silently modified.

## Development quality checks

```bash
ruff check .
ruff format --check .
mypy lyric_batcher
pytest
```

## License

This project is distributed under GPL-3.0-or-later. Mutagen, the metadata library used here, is GPL-2.0-or-later.

## Important operational notes

- The job registry is in memory and the Compose deployment runs **one Uvicorn worker**. Do not increase `--workers` without moving job state to shared storage (for example Redis/SQL).
- The application has no login system. Keep it on localhost or behind an authenticated reverse proxy; do not expose the upload endpoint directly to the public internet. Local mode binds to `127.0.0.1`; Docker listens inside the container while Compose publishes only on host loopback by default.
- The app does not guarantee that lyrics exist for every recording. Provider availability, regional access, catalogue coverage and upstream policies vary. Only track metadata (title, artist, album and duration) is sent to lyric providers; audio file bytes stay on the application server.
- RAR and 7z archives are not unpacked in this version. Supported ZIP/TAR archives are extracted; an unsupported archive is preserved as an uploaded file inside the result ZIP.
- This is a personal-library metadata tool, not a lyrics redistribution service. Respect the source services' terms and the copyright rules that apply where you use it.
- The project does not scrape Genius pages. Genius's developer API provides song metadata but not raw lyric text; scraping its public pages is not treated as a supported integration here.
