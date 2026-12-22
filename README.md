# AutoLyrics

AutoLyrics is a self-hosted, Docker-ready music library tool. Drop audio files, folders or archives into its bilingual web interface; it enriches missing tags, searches multiple public lyrics catalogues, checks match confidence, writes the result to the audio metadata and reopens the file to verify the write.

> AutoLyrics does not guarantee lyrics for every recording. Coverage depends on the public catalogues, source availability, regional access and each service's rules. It never reports a successful lyrics write until it has read the saved tag back from the output file.

## Highlights

- **Multi-file web app:** drag and drop individual audio files, folders and ZIP/TAR archives; monitor progress and download one result archive.
- **Every file is returned:** files with no match, existing lyrics, unsupported audio formats and other uploaded files remain in the output archive.
- **Three lyrics sources:** LRCLIB, LyricsDB and Lyrics.ovh. No lyrics-provider API key is required by default.
- **Metadata recovery:** MusicBrainz can fill missing artist, album, composer credits, ISRC-related identifiers and soundtrack metadata. Deezer suggestions are used by the Lyrics.ovh fallback to validate candidate tracks.
- **Safer fuzzy matching:** title, artist, album and duration are compared; titles are normalized for search only (e.g. Extended Mix, Radio Edit, Remaster and featured-artist suffixes). Missing or conflicting artist information receives a hard confidence penalty, even when the UI threshold is lowered.
- **Verified lyrics writes:** AutoLyrics backs up the source file, writes the correct tag for the audio container, reopens it and verifies the plain lyrics. Native ID3 synchronized lyrics (`SYLT`) are also checked when the file format supports them. Failed writes are rolled back.
- **Legacy tag repair:** existing ID3 lyrics can be normalized to a conventional empty description and language code without changing their text or timestamps.
- **Duplicate protection:** identical files are recognized by SHA-256. Re-encoded copies can be matched using normalized artist/title and duration. Previously verified lyrics can be transferred to a different encoding without replacing that file's audio stream.
- **Bilingual interface:** French and English, light and dark themes, responsive layout and a small AutoLyrics logo.
- **Persistent preferences:** language, theme and processing options are stored in the browser's `localStorage` (per browser/device; no account required).
- **Persistent duplicate index:** completed attempts (including no-match and low-confidence results) are stored in SQLite under the Docker data volume and survive container restarts. Technical errors can be retried; uncheck duplicate skipping to force a fresh lookup.
- **Safe archive extraction:** path traversal, symlinks, encrypted ZIP entries, suspicious compression ratios, file counts and expanded size are checked.

## Lyrics sources and metadata

| Source | Purpose | Authentication |
|---|---|---|
| [LRCLIB](https://lrclib.net/docs) | Plain and line-synchronized lyrics | No key required; identify the client and respect rate limits / `Retry-After`. |
| [LyricsDB](https://github.com/kollold/lyricsdb) | Fuzzy lookup with a server-provided match score; returns LRC | No key required; its public API applies rate limits, including a lower allowance for new resolutions. |
| [Lyrics.ovh](https://github.com/NTag/lyrics.ovh) | Plain-lyrics fallback after validating Deezer suggestions | No key required. |
| [MusicBrainz](https://musicbrainz.org/doc/MusicBrainz_API) | Artist, album, credits, release and soundtrack metadata | No key required; for non-commercial use, with at least one request per second. |

Provider requests are made from the AutoLyrics server. Only track metadata (title, artist, album and duration, plus an ISRC when available) is sent for lookup; audio file bytes are not sent to lyric providers.

MusicBrainz soundtrack information is only added when the catalogue data identifies a soundtrack release or an explicit soundtrack marker. AutoLyrics will not guess a film from a song title alone. A title can be an album track without being a film soundtrack.

## Quick start with Docker

### Windows 10/11

1. Install [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/) and enable the WSL 2 backend.
2. Start Docker Desktop and wait until the engine is running.
3. Open a new PowerShell window in the folder containing `docker-compose.yml`.
4. Copy `.env.example` to `.env` and replace the sample GitHub URL in `AUTOLYRICS_USER_AGENT` with your own repository URL.
5. Run:

```powershell
docker compose up --build
```

Open <http://localhost:8000>.

### Linux / macOS

```bash
cp .env.example .env
# Edit AUTOLYRICS_USER_AGENT and use your real project URL.
docker compose up --build
```

Open <http://localhost:8000>.

Stop the app:

```bash
docker compose down
```

The named Docker volume `autolyrics-data` stores workspaces, result ZIPs and the SQLite duplicate index. Completed no-match / low-confidence attempts are remembered too, so re-dropping the same song does not trigger repeated API calls. Uncheck **Skip previously processed tracks** for a deliberate retry. Completed no-match / low-confidence attempts are remembered too, so re-dropping the same song does not trigger repeated API calls. Uncheck **Skip previously processed tracks** for a deliberate retry. Removing the volume also deletes this data:

```bash
docker compose down -v
```

The in-memory job registry is reset when the container restarts, so old job download links are no longer available after a restart. The stored duplicate index remains available because it is on the persistent volume.

## Run locally without Docker

Python 3.12 or newer is recommended.

```powershell
# Windows PowerShell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
python -m autolyrics
```

Then open <http://localhost:8000>.

## Processing workflow

1. AutoLyrics safely unpacks supported archives and enumerates audio files recursively.
2. It reads embedded tags and falls back to common file names such as `Artist - Title.mp3` or `01 - Title.mp3`.
3. When enabled, MusicBrainz fills missing metadata. The deep credits option can also query complete tracks for missing credits or soundtrack information.
4. Lyrics providers are tried in order. A candidate must contain usable lyrics (unless the catalogue marks it instrumental) and pass both the provider's confidence, when available, and AutoLyrics' local comparison.
5. Existing lyrics are preserved unless **Overwrite existing lyrics** is selected. Legacy ID3 frames can optionally be normalized.
6. New lyrics are written to the conventional field for the container, then read back. For MP3/ID3 files, timestamped LRC is stored in both `USLT` (plain text) and `SYLT` (synchronized text) when available.
7. A failed write is rolled back. The result archive is created with every uploaded file, regardless of lyrics-search outcome.

For metadata-identical but differently encoded tracks, AutoLyrics transfers previously verified tags to the new copy instead of replacing its audio stream. Exact byte-for-byte duplicates reuse the already processed file.

## Supported audio containers

Mutagen is used to inspect and edit MP3, WAV, AIFF, FLAC, MP4/M4A, Ogg Vorbis, Opus, ASF/WMA, APE, Musepack, WavPack, OptimFROG and True Audio when writable tags are supported by that container.

- MP3, WAV and AIFF use ID3 `USLT`; synchronized MP3 lyrics use ID3 `SYLT`.
- MP4/M4A uses `©lyr`.
- Vorbis-family formats use a `LYRICS` comment field.
- ASF/WMA and APE-family files use their corresponding lyrics fields.

Some containers have no standard synchronized-lyrics frame. In those formats, AutoLyrics writes and verifies the plain-text lyrics and does not claim that timestamps were embedded natively.

ZIP and TAR variants (`.tar`, `.tar.gz`, `.tgz`, `.tar.bz2`, `.tbz2`, `.tar.xz`, `.txz`) are supported. RAR and 7z are not extracted in this version; unsupported uploaded files are retained in the result archive.

## Configuration

Copy `.env.example` to `.env` and adjust as needed.

| Variable | Default | Description |
|---|---:|---|
| `DATA_DIR` | `/data` in Docker | Workspaces, result archives and duplicate database. |
| `AUTOLYRICS_USER_AGENT` | See `.env.example` | Identifies AutoLyrics to LRCLIB and MusicBrainz. Use a real project URL or contact. |
| `LRCLIB_APP_ID` | empty | Optional LRCLIB application ID. |
| `LRCLIB_API_KEY` | empty | Optional server-side LRCLIB API key; keep it secret. |
| `ENABLE_LYRICSDB` | `true` | Enable the LyricsDB fuzzy API. |
| `ENABLE_LYRICS_OVH` | `true` | Enable the Lyrics.ovh / Deezer fallback. |
| `ENABLE_MUSICBRAINZ` | `true` | Enable missing-metadata enrichment. |
| `MUSICBRAINZ_DELAY_SECONDS` | `1.05` | Minimum delay between MusicBrainz requests; do not lower below one second. |
| `PROVIDER_DELAY_SECONDS` | `0.75` | Minimum delay between LRCLIB requests. |
| `HTTP_TIMEOUT_SECONDS` | `12` | HTTP timeout per request. |
| `MAX_UPLOAD_BYTES` | `2147483648` | Maximum total multipart upload size (2 GiB). |
| `MAX_EXTRACTED_BYTES` | `5368709120` | Maximum extracted content (5 GiB). |
| `MAX_ARCHIVE_FILES` | `10000` | Maximum entries extracted per job. |
| `MAX_UPLOAD_FILES` | `5000` | Maximum multipart upload items. |

The public LyricsDB API has stricter limits for newly resolved lyrics than for cached results; AutoLyrics honors `Retry-After` and does not attempt to bypass source limits. Large batches may therefore take time, especially when many tracks need a fresh lookup.

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
mypy autolyrics
pytest --cov=autolyrics --cov-report=term-missing
node --check autolyrics/web/static/app.js
```

A GitHub Actions workflow runs Ruff, formatting, Mypy and tests on pushes and pull requests.

## Operational and privacy notes

- The app has no login system. Docker Compose binds to `127.0.0.1:8000`; do not expose it directly to the public internet. Use an authenticated reverse proxy before remote access.
- The web job registry is in memory and the server intentionally uses one worker so job state and duplicate processing are consistent. The duplicate index and job files live in the Docker volume.
- Language, theme and UI processing preferences are saved in the current browser's `localStorage`, not on the server and not in a user account. Another browser/device starts with its own preferences.
- The app does not guarantee that a lyrics catalogue contains every recording. A `not_found` or `low_confidence` result leaves the source audio unchanged and still returns it. Such completed attempts are remembered by default; disable duplicate skipping to retry later. Such completed attempts are remembered by default; disable duplicate skipping to retry later.
- This project does not scrape Genius pages. Genius' developer API is not used as a raw lyrics source.
- Respect the upstream services' terms and applicable copyright rules. AutoLyrics is designed for personal-library tagging, not for redistributing copyrighted lyrics.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
