# Design Document

## Overview

CallSign Reader is a Python 3 command-line tool. It reads radio WAV recordings and CSV contact logs, finds the other station's callsign, and after confirmation adds the contact to the QRZ logbook.

Key decisions:

- **Pure core, thin edges.** Parsing, matching, filtering, ranking, and ADIF building are pure functions with no network or file access. AWS, QRZ, lookup, keychain, and the terminal are behind small interfaces. This keeps the property tests fast and keeps the Callsign_Parser free of the AWS SDK (Req 7.7).
- **Log first, audio second.** A DV row with a callsign skips Transcribe (Req 5), which avoids cost and mishearing.
- **Transcribe everything first, then review.** A run scans, matches, and transcribes every recording that needs it (up to `transcribe_concurrency` streams at once) before the review starts (Req 6.5, 6.8). The sample set is 227 unique clips, 26.7 minutes in total. Streaming Transcribe handles clips this short without S3, so the tool creates no AWS resources (Req 13.4).
- **Cost shown before sending.** The confirmation prompt lists the clip count, total minutes, and estimated cost at $0.01 per minute streaming (Req 6.7). At that rate the whole sample set plus the VoiceTx clips (about 28 minutes) costs at most $0.28, and less once ineligible recordings and DV rows with a log callsign are skipped. The AWS free tier may cover it.
- **Radio clock is local time.** File modified times on the Mac match the file name times, so the radio writes local time. The Config holds a fixed offset (`-7` for Mountain Standard Time). The review shows local and UTC times so the operator can check them. Contacts from 27 to 31 October 2026 fall in daylight time, so their offset needs a check against the radio setting before upload.
- **Never choose silently.** Ambiguous matches or several licensed candidates go to the operator (Req 4.3, 9.7).
- **Sends only after confirmation.** Audio is sent to Transcribe only after a per-run confirmation (Req 6.7, 12.4). QRZ upload happens only after `add` (Req 10.6).
- **Dependencies:** `amazon-transcribe` (streaming), `keyring` (macOS Keychain), `requests` (lookups and QRZ), `hypothesis` and `pytest` for tests. Versions are pinned in `requirements.txt` when the project is created. Standard library `wave`, `csv`, `hashlib`, `sqlite3`, `datetime`, and `zoneinfo` cover the rest.
- **Only contacts the operator took part in.** A recording is eligible only when the log has a TX row on the same frequency within the Match_Window of the recording start (Req 14). Ineligible recordings are counted, not transcribed, and not offered for upload, which also lowers the Transcribe cost. Layout B rows have no TX/RX column, so their direction is `unknown` and they never make a recording eligible. The `--include-unconfirmed` option shows excluded recordings, marked, for manual decisions (Req 14.5).
- **VoiceTx clips add callsign evidence.** The 7 unique VoiceTx clips (about 1 minute in total) have no timestamp in the name, so their start is the modified time minus the length, marked estimated (Req 15.2). A clip is associated with an eligible recording when its start is within the Match_Window. Candidates found in it carry the source `voicetx`. Because the modified time may reflect when the file was copied, the association is only as good as that time, and unassociated clips are reported (Req 15.6). The meaning of the `A` and `B` letters at the end of Voice file names is not known and is not used.

Lookup source choice: callook.info is the first free source (verified, see "Lookup Source Decision" below). The `Lookup_Service` is an interface so the first implementation can be swapped. Verifying the QRZ terms is still a task before the first real upload.

### Lookup Source Decision

Checked on 11 December 2026 against the callook.info API reference (https://callook.info/api_reference.php, last updated May 15, 2026) and one live request.

| Option | Free, no login | Format | Coverage | Status, name, location | Verdict |
|---|---|---|---|---|---|
| callook.info | Yes, no key or login | JSON, XML, text | US only | Status (VALID/INVALID), name, address, expiry; lat/lon/grid sometimes empty | Chosen |
| FCC ULS data | Free, no login, but bulk weekly/daily snapshot files, no per-call API | Pipe-delimited files in zip | US only | Full record, but the tool would have to download, parse, and refresh the files | Not for the first version |
| HamQTH | Free but needs an account and session login | XML | Worldwide, community data | Name and location; no license status | Rejected (login, no status) |

**Decision.** `lookup.py` (task 8.2) uses callook.info.

**Endpoint.** `GET https://callook.info/{CALLSIGN}/json`. Plain HTTPS GET, no key, no authentication. Send a clear `User-Agent` and use a request timeout.

**Response fields used.**

- `status`: `VALID`, `INVALID`, or `UPDATING`. When it is not `VALID`, `status` is the only field in the body.
- `type`: `PERSON`, `CLUB`, `MILITARY`, `RACES`, or `RECREATION`.
- `current.callsign` and `current.operClass` (class can be an empty string, for example for clubs).
- `previous.callsign`: set when the requested call is an old call of a current licensee.
- `name`, `address.line1`, `address.line2`.
- `otherInfo.grantDate`, `otherInfo.expiryDate` (MM/DD/YYYY), `otherInfo.frn`, `otherInfo.ulsUrl`.
- `location.latitude`, `longitude`, `gridsquare`: calculated by the site from the mailing address and may be empty strings.

**Mapping to Lookup results (Req 9).**

- `VALID` maps to licensed. Use `current.callsign` as the licensed call, and keep the requested call if it differs.
- `INVALID` maps to not found. The API does not separate "expired" from "never issued", so the reason text must say "not in the current FCC data" and must not say "expired".
- `UPDATING`, HTTP errors, timeouts, and unparsable bodies map to unknown with a reason. Never treat them as not found.
- Non-US calls come back `INVALID`. They must show as "not in US data", not as unlicensed, because callook.info covers only the US (Req 9.5).

**Verified live response.** A request for a valid callsign returned HTTP 200, `application/json; charset=utf-8`, with `status` `VALID`, `type` `PERSON`, the fields listed above, and empty `location` values. A request for `INVALID0` returned HTTP 200 with the body `{"status": "INVALID"}`. Not-found is therefore signalled in the body, not by an HTTP status code.

**Caveats.**

- Data comes from a daily FCC snapshot (updated about 11:00 AM ET, offline for a few minutes), so new or just-changed licenses can lag.
- No documented rate limit and no uptime or accuracy guarantee. The terms say the API is free to use however you wish. The tool should make one request per candidate, cache results per run, and stay sequential.
- The site is run by one person and funded by donations, so the tool should degrade to unknown, not fail.
- The response holds a name and a home address. Do not write the address to logs or the run history.
- The per-call JSON path takes a callsign with letters and digits only. Normalize and URL-encode it first (a `/` in a portable call such as `W1AW/7` would change the URL path).

Out of scope for this spec: web page, CW decoding, AWS hosting.

## Architecture

```mermaid
flowchart TD
    CLI[cli.py] --> CFG[config]
    CLI --> SCAN[Recording_Scanner]
    CLI --> LOGP[Log_Parser]
    SCAN --> MATCH[Matcher]
    LOGP --> MATCH
    MATCH --> ELIG{Same-frequency TX row within window?}
    ELIG -- no --> EXCL[Excluded and counted]
    ELIG -- yes --> DECIDE{DV row has callsign?}
    SCAN -- VoiceTx clips --> ASSOC[Associate VoiceTx by time]
    ELIG -- yes --> ASSOC
    DECIDE -- yes --> CAND[Candidates from log]
    DECIDE -- no --> TR[Transcriber]
    ASSOC --> TR
    TR --> PARSE[Callsign_Parser]
    PARSE --> CAND
    CAND --> FILT[Ignore_List filter]
    FILT --> LOOK[Lookup_Service]
    LOOK --> RANK[Rank candidates]
    RANK --> REV[Review_Session]
    REV -- add --> ADIF[ADIF builder]
    ADIF --> QRZ[QRZ_Client]
    REV --> HIST[(Run history, SQLite)]
    QRZ --> HIST
```

Package layout (`_My_Projects/CallSign_Reader/callsign_reader/`):

| Module | Responsibility | Pure? |
|---|---|---|
| `config.py` | Load and validate Config | yes (loading is I/O) |
| `scanner.py` | Find WAVs, detect duplicates, read timestamp and length | file I/O |
| `timeutil.py` | Parse and format timestamps, UTC conversion | yes |
| `logparser.py` | Detect layout, normalize rows | yes |
| `matcher.py` | Nearest row within window, eligibility (own TX row), VoiceTx association | yes |
| `audio.py` | Convert to mono 16-bit PCM | yes |
| `transcriber.py` | Streaming Transcribe client | network |
| `callsign_parser.py` | Transcript to candidates | yes |
| `filtering.py` | Normalize callsigns, apply Ignore_List | yes |
| `lookup.py` | Lookup interface and implementations | network |
| `ranking.py` | Rank candidates | yes |
| `adif.py` | Build and parse ADIF | yes |
| `qrz.py` | Upload to QRZ logbook | network |
| `history.py` | SQLite run history | file I/O |
| `review.py` | Interactive loop | terminal |
| `cli.py` | Wiring and arguments | - |

## Components and Interfaces

```python
@dataclass(frozen=True)
class Recording:
    path: Path
    start_utc: datetime
    length_s: float
    estimated: bool

@dataclass(frozen=True)
class LogRow:
    time_utc: datetime
    frequency_mhz: float
    mode: str                 # "DV", "FM", ...
    direction: Literal["TX", "RX", "unknown"]
    repeater_call: str | None
    station_calls: tuple[str, ...]
    source_file: str
    line: int

@dataclass(frozen=True)
class Candidate:
    call: str
    source: Literal["log", "transcript", "voicetx", "manual"]
    confidence: float | None

@dataclass(frozen=True)
class LookupResult:
    call: str
    status: Literal["licensed", "not_found", "unknown"]
    name: str | None
    location: str | None
    email: str | None
    reason: str | None        # set when status is "unknown"
```

Core functions:

```python
# scanner.py
def scan(folder: Path) -> ScanResult           # recordings, skipped duplicates, name conflicts, unsupported
def is_duplicate(copy: Path, original: Path) -> bool
def parse_filename_time(name: str) -> datetime | None

# timeutil.py
def to_utc(local: datetime, offset: timedelta) -> datetime
def parse_log_date(text: str) -> datetime        # MM/DD/YYYY HH:MM:SS
def format_log_date(dt: datetime) -> str

# logparser.py
def detect_layout(header: list[str]) -> Literal["A", "B"] | None
def parse_logs(folder: Path, offset: timedelta) -> ParseResult   # rows, warnings
def clean_call(raw: str) -> str | None

# matcher.py
def match(rec_start: datetime, rows: Sequence[LogRow], window: timedelta,
          tie: timedelta = timedelta(seconds=10)) -> MatchResult
# MatchResult.kind is "single", "ambiguous" (rows list), or "none"
def is_eligible(rec_start: datetime, rec_freq_mhz: float,
                rows: Sequence[LogRow], window: timedelta) -> bool
def associate_voicetx(eligible_starts: Mapping[Path, datetime],
                      tx_clips: Sequence[Recording],
                      window: timedelta) -> dict[Path, list[Recording]]

# callsign_parser.py
def extract_candidates(transcripts: Sequence[Transcript]) -> list[Candidate]
CALLSIGN_RE = r"[A-Z]{1,2}\d[A-Z]{1,4}|[A-Z]\d[A-Z]\d[A-Z]{1,4}|\d[A-Z]\d[A-Z]{1,4}"

# filtering.py
def normalize_call(raw: str) -> str            # upper-case, no spaces, no /suffix
def apply_ignore(cands: Sequence[Candidate], ignore: Set[str]) -> list[Candidate]

# ranking.py
def rank(cands: Sequence[Candidate], lookups: Mapping[str, LookupResult]) -> Ranked

# adif.py
def build_adif(call, time_utc, freq_mhz, mode) -> str   # raises MissingField
def parse_adif(text: str) -> dict[str, str]

# Edge interfaces
class Transcriber(Protocol):
    def transcribe(self, pcm: bytes, rate: int) -> list[Transcript]
class LookupService(Protocol):
    def lookup(self, call: str) -> LookupResult
class QrzClient(Protocol):
    def upload(self, adif: str) -> UploadResult
class Prompter(Protocol):
    def choose(self, view: ReviewView) -> Decision
```

Transcript handling:

- `Transcript` holds alternative text strings with confidences. The parser keeps a Candidate from every alternative that fits the pattern (Req 7.6).
- Phonetic table: NATO words (alfa/alpha through yankee, zulu) to letters, and number words (zero, one to nine, niner, "oh" is not mapped) to digits.
- A run of characters ends at any token that is not a letter, digit, or phonetic word (Req 7.4). Single-letter tokens, NATO words, number words, and glued tokens all feed the run.

Matching rule: compute the absolute time difference between the recording start and every row. Rows within the window are in the result. If the best row and any other row differ by 10 seconds or less in distance, the result is `ambiguous` with those rows. The CLI then collapses an ambiguous result whose rows all share the same frequency and mode, because one contact often appears in several log files within a few seconds, and uses the nearest row's values; it asks the operator to choose only when frequency or mode differ. If no row is in the window the result is `none` and the CLI prompts for frequency and mode.

Review loop: for each recording the view shows name, UTC time, frequency, mode, ranked candidates with status, lookup details, and the ADIF text. Decisions are `add`, `edit`, `skip`, `quit`. Estimated timestamps and manual-entry flags are highlighted (Req 10.7). In Dry_Run the upload call is never made.

QRZ upload: `POST` ADIF with the logbook API key to the QRZ logbook endpoint. The key comes from an environment variable or Keychain, and is never printed or logged. The exact endpoint and response format are confirmed against QRZ documentation before the first upload.

Duplicate-upload check: the history table is queried by callsign, UTC time, and frequency before upload (Req 11.7).

### QRZ Logbook API Findings

Checked against the QRZ Logbook API Developer Guide (https://www.qrz.com/docs/logbook/QRZLogbookAPI.html), the QRZ XML specification v1.34 (https://www.qrz.com/page/current_spec.html), and the QRZ callbook service page (https://docs.qrz.com/development/callbook-data-service/). Documentation only; no QRZ call was made for this check (Req 11.1).

**Endpoint and format**

- URL: `https://logbook.qrz.com/api`. HTTP POST with URL-encoded `name=value` pairs. The response body is also `name=value` pairs joined by `&`.
- Every request needs `KEY` (the logbook access key) and `ACTION`. The server rejects unrecognized parameters, so send only documented fields.
- The key is opaque and identifies both the QRZ member and the logbook (bookid). One logbook serves exactly one callsign, and `/M` or `/P` count as different callsigns.

**User-Agent (mandatory)**

- Every request must carry an identifiable `User-Agent` of 128 characters or fewer. Generic agents such as `python-requests` may be rate limited or restricted.
- For a personal script QRZ asks for script name, version, and the operator callsign. Use `CallSignReader/<version> (N0CALL)`. Set it explicitly on every request, because the `requests` default is the generic agent QRZ warns about.

**ACTION=INSERT** (subscription required)

- Fields: `KEY`, `ACTION=INSERT`, `ADIF=<one record>`, optional `OPTION=REPLACE`. Inserts one record per call.
- The guide lists the required QSO attributes as: sending station callsign, receiving station callsign, date and time, band, and mode. Build the ADIF with `STATION_CALLSIGN` (N0CALL) in addition to `CALL`, `QSO_DATE`, `TIME_ON`, `BAND`, `MODE`. The QRZ example includes `station_callsign`. `adif.py` (task 9.1) currently lists no `STATION_CALLSIGN`, so task 9.4 must add it when building the upload payload.
- Result values: `OK` (inserted), `REPLACE` (duplicate overwritten, only with `OPTION=REPLACE`), `FAIL` (not inserted, with `REASON`). `AUTH` means the key lacks privileges. `COUNT` is 1 or 0. `LOGID` is the new record id.
- The guide's example response shows `LOGIDS=...` (plural) while the field table says `LOGID` (singular) for INSERT. The parser must accept either name.
- Do not send `OPTION=REPLACE` by default. QRZ warns that it overwrites confirmed QSOs with the unconfirmed upload. Without it, a duplicate returns `FAIL` with a `REASON`, which fits the duplicate warning in Req 11.7. The CLI should treat that `FAIL` as "already in QRZ" and surface the reason.
- Records dated outside the logbook's configured date range are rejected. The `STATUS` result shows `START_DATE` and `END_DATE`.

**ACTION=STATUS** (subscription required)

- `RESULT=OK` returns logbook parameters in `DATA` as `&`-separated pairs. `RESULT=FAIL` means the key is invalid. The guide lists total QSOs, confirmed total, DXCC total, start and end date, owner, bookid, book name, and authorized users as possible items.
- The user's earlier test returned `BOOK_NAME`, `OWNER`, `COUNT`, `CALLSIGN`, `START_DATE`, `END_DATE`, `BOOKID`, which agrees with the guide. `STATUS` is a cheap key check and is safe to run before an upload batch.
- The guide's request table lists a `LOGIDS` parameter for `STATUS`, but its description does not say what it does. Do not send it.

**ACTION=DELETE** (subscription required)

- Fields: `KEY`, `ACTION=DELETE`, `LOGIDS=<comma-separated ids>`. Results: `OK` (all deleted), `PARTIAL` (some not found, with the missing ids in `LOGIDS`), `FAIL` (none found). `COUNT` is the number deleted.
- Deletion is permanent and QRZ states there is no undo. Delete is supported by API, so a record the tool just inserted can be removed by the `LOGID` returned from `INSERT`. It cannot restore a record that `OPTION=REPLACE` overwrote. Decision: do not build an undo feature in v1. Store the returned `LOGID` in history so a later delete is possible, and delete only on an explicit operator command.

**Subscription and access**

- `INSERT`, `DELETE`, `STATUS`, and `FETCH` are marked as requiring a subscription. The guide states that most logbook operations are free on the website, but API access needs the subscription. The user's key already worked for `STATUS`.
- The XML callsign lookup (`https://xmldata.qrz.com/xml/`) is a separate service that uses a QRZ username and password with a session key, not the logbook key. The full data fields need a subscription. Non-subscriber access is limited and intended for testing. This matters for the optional QRZ detail lookup in task 8.2.

**Terms of use: lookups and automation**

- The Logbook API guide sets no stated rate limit. It says only that agents without an identifiable User-Agent may be rate limited or restricted.
- The XML specification asks clients to log in once, cache the session key, and reuse it. It asks clients to use `dxcc=all` sparingly. A `Connection refused` error means the account is blocked for at least 24 hours. The `Count` field in the session reports lookups in the current 24-hour period.
- Unverified: the QRZ Website Terms and Conditions page and the QRZ Compatibility Policy could not be retrieved. `https://www.qrz.com/page/terms.html` returned page-not-found, and the `docs.qrz.com` terms and compatibility pages returned 404. Nothing was found that bans personal-use automation through the documented API. The user should read the terms in a browser from the `docs.qrz.com` table of contents before relying on any automated lookup beyond the documented XML service.

**Implications for task 9.4**

- Send a POST with form fields `KEY`, `ACTION`, `ADIF` only, and the explicit `User-Agent`. Do not use `OPTION=REPLACE` unless the operator asks.
- Parse the response by splitting on `&` and `=` and URL-decoding values. Map `RESULT=OK` to success, `REPLACE` to a warning, `FAIL` to an error showing `REASON`, and `AUTH` to a key or privilege error.
- Redact the key from all output and from any logged request body (Req 11.6). The key is never written to config or the design.
- Run `STATUS` once before a batch to confirm the key and read `START_DATE`/`END_DATE`. Do this only when the operator is ready to upload, never in tests.
- Store `LOGID` from each successful insert in history.

### Contact Sessions and Review Without Scripted Answers

The first live run showed that one prompt per recording is unusable by hand: 212 prompts for 29 real TX sessions, and a pre-selected call that was a clipped version of the true one (KM4PE for KM4PEH). The tool now works in sessions (Req 18).

- `sessions.py` (pure) groups eligible recordings on the same frequency into a `ContactSession` when the gap between consecutive start times is at most `session_gap_seconds` (Config, default 300). A session holds its recordings, the merged ranked candidates, and the start time of its first recording.
- `ranking.py` gains a near-match test (equal, one contains the other, or edit distance 1) and a conflict list. A candidate is pre-selected only when exactly one is licensed and none conflicts with it.
- `review.py` shows one view per session with numbered candidates. Choices: a number, `e` to type a call, `s` to skip, `q` to quit. Sessions without candidates are counted and written to the results file as "no callsign found", and shown only with `--review-all`.
- A blank answer to a match-choice prompt takes the nearest row.
- `--save-transcripts` writes `results/transcripts_<timestamp>.csv` (opt-in, because transcripts hold conversation text; the folder is git-ignored).
- The run summary ends with what to do next, and end of input stops cleanly with a count of unreviewed sessions.

### Working Folders, Results, and Cleanup

The operator drops files into `Recordings/Voice`, `Recordings/VoiceTx`, and `QRZ_Logs`, runs the tool, and optionally uses `--cleanup`. Before any deletion the tool writes `results/callsigns_<timestamp>.csv` so the extracted callsigns survive. Cleanup deletes only files with a final outcome (added, skipped by the operator, or excluded for no operator transmission), plus their duplicate copies, and deletes log files only when every recording in the run is final. It lists the files, asks for confirmation, never runs in a dry run, and never touches paths outside the configured folders. History keeps the content hashes, so a file copied back is recognised as already handled (Req 16).

Transcribe cost is limited by three filters before any audio is sent: the TX-row eligibility gate, the DV log-callsign skip, and the operator confirmation that shows minutes and cost. On the sample data this leaves 127 clips, 14.0 minutes, about $0.14. Batch transcription costs less per minute ($0.006) but needs an S3 bucket, so it stays out of scope.

### Publishing Hygiene

The project must be publishable without personal data (Req 17). The operator's callsign comes only from the Config (`own_calls`, first entry is the station callsign, Keychain account, and user agent identifier). AWS credentials come from the standard credential chain and the QRZ key from the environment or Keychain. `.gitignore` excludes recordings, logs, results, config, history, and secrets while `.gitkeep` files keep the folders. Fixtures carry no coordinates. The README covers AWS account setup, the QRZ key, the folders, and how to run from Kiro or a terminal.

## Data Models

Config (`config.toml` in the project folder, secrets excluded):

```toml
own_calls = ["N0CALL"]
radio_utc_offset_hours = -7      # required, radio clock is Mountain Standard Time
match_window_seconds = 120
recordings_dir = "Recordings/Voice"
voicetx_dir = "Recordings/VoiceTx"
logs_dir = "QRZ_Logs"
# channel_list = "path/to/channel_list.csv"   # optional
aws_profile = "default"
aws_region = "us-east-1"
transcribe_concurrency = 5
qrz_keychain_service = "callsign-reader-qrz"
```

Run history (SQLite `history.db`):

| Column | Type | Note |
|---|---|---|
| `recording` | TEXT | file name, key part |
| `content_hash` | TEXT | SHA-256, key part |
| `status` | TEXT | added, skipped, flagged, failed |
| `call` | TEXT | chosen callsign, nullable |
| `time_utc` | TEXT | ISO 8601 |
| `frequency_mhz` | REAL | |
| `mode` | TEXT | |
| `updated_at` | TEXT | ISO 8601 |

Log layouts:

- Layout A columns used: `Date`, `Frequency`, `Mode`, `RPT Call Sign`, `TX Call Sign`, `RX Call Sign`.
- Layout B columns used: `Received date`, `Frequency`, `Mode`, `Caller`, `Called`, `Rx RPT1`.

Both are normalized to `LogRow`. `clean_call` strips whitespace and drops fragments that are one character long, so `KC0CVU C` and a stray `U` are handled. A repeater module letter (the trailing `B` or `C`) is kept separate from the base call; the Ignore_List compares base calls.

ADIF record fields: `CALL`, `QSO_DATE` (YYYYMMDD), `TIME_ON` (HHMMSS), `FREQ` (MHz), `BAND`, `MODE`. Each field is written as `<NAME:length>value`, ended by `<EOR>`.

## Error Handling

| Condition | Behavior |
|---|---|
| Missing or invalid Config value | Name it, stop before processing (Req 13.3) |
| Missing time zone offset | Stop before any upload (Req 2.6) |
| WAV not 16-bit PCM | Report unsupported, continue (Req 2.4) |
| Filename has no timestamp | Use mtime minus length, mark estimated (Req 2.2) |
| Unknown CSV header | Report file, skip (Req 3.5) |
| Bad date or frequency in row | Report file and line, skip row (Req 3.6) |
| No log row in window | Ask operator for frequency and mode (Req 4.4) |
| No same-frequency TX row near a recording | Exclude, count, do not transcribe (Req 14.2, 14.3) |
| VoiceTx clip matches no eligible recording | Count as unassociated, do not transcribe (Req 15.6) |
| Transcribe stream fails for one clip | Report, continue with the rest of the batch (Req 6.5, 6.6) |
| Transcribe error | Report with recording name, continue (Req 6.6) |
| Lookup source unreachable | Status `unknown` with reason (Req 9.5) |
| No licensed candidate | Flag for manual entry (Req 9.8) |
| Missing ADIF field | Refuse upload, name field (Req 11.3) |
| QRZ error response | Show text, leave unlogged (Req 11.4) |
| Same call, time, frequency already uploaded | Warn before upload (Req 11.7) |

Secrets (API key, QRZ password) are held in memory only, and output passes through a redaction function that replaces known secret values (Req 11.6).

## Testing Strategy

- **Property-based tests** use Hypothesis, at least 100 examples per property (`settings(max_examples=100)` or higher). Each test carries the tag comment `# Feature: callsign-reader, Property N: <title>`.
- **Example tests** (pytest) cover the CLI wiring, review loop with a scripted `Prompter`, and each error path in the table above, using fakes for `Transcriber`, `LookupService`, and `QrzClient`.
- **Integration tests** cover Transcribe streaming, QRZ upload, and QRZ lookup. They run only on request with real credentials and a small sample clip, and never against the real logbook without the operator's confirmation. Dry_Run is the default for these tests.
- **Fixtures** come from the real samples in `Recordings/Voice` and `QRZ_Logs` (copied, never modified), plus generated data.
- **Smoke tests** check that `callsign_parser` imports with the AWS SDK absent, and that no AWS resource-creation call exists in the code.

## Correctness Properties

*A property is a characteristic that holds across all valid inputs. It links the human-readable requirements to machine-checked tests.*

### Property 1: Scanner finds all recordings

*For any* folder tree containing `.wav` files and other files, the scanner's recordings plus skipped duplicates equal exactly the set of `.wav` files in the tree.

**Validates: Requirements 1.1**

### Property 2: Duplicate detection needs both name and content

*For any* original file and any other file in the same folder, the other file is excluded as a duplicate if and only if its name matches the copy-suffix pattern for the original and its content hash equals the original's. A file with a copy-suffix name and different content is kept and reported as a name conflict.

**Validates: Requirements 1.2, 1.3, 1.4**

### Property 3: Filename timestamp round trip

*For any* valid datetime, formatting it as `YYYYMMDD_HHMMSS` and parsing the result returns the original datetime.

**Validates: Requirements 2.1**

### Property 4: WAV length from header

*For any* generated 16-bit PCM WAV with N frames at sample rate R, the reported length equals N divided by R.

**Validates: Requirements 2.3**

### Property 5: UTC conversion shifts by the offset

*For any* local datetime and offset, `to_utc` returns the local time shifted by exactly that offset, and shifting back returns the original.

**Validates: Requirements 2.5**

### Property 6: Log date round trip

*For any* valid datetime (second precision), formatting it as `MM/DD/YYYY HH:MM:SS` and parsing it returns the original datetime.

**Validates: Requirements 3.4**

### Property 7: Layout detection and normalization agree

*For any* logical contact (time, frequency, mode, repeater call, station call) rendered as a Layout A row or a Layout B row, `detect_layout` returns the matching layout and the parsed `LogRow` has the same field values in both cases, except direction. Direction is TX or RX from a Layout A row's TX/RX column and unknown for every Layout B row.

**Validates: Requirements 3.2, 3.3, 3.10**

### Property 8: Identical log copies are ignored

*For any* set of log files where some are byte-identical copies of others, the parsed rows equal the rows of the set with the copies removed.

**Validates: Requirements 3.7**

### Property 9: Callsign cleaning is idempotent and trimmed

*For any* raw callsign field, `clean_call` output has no leading or trailing whitespace, contains no one-character fragment tokens, and cleaning it again returns the same value.

**Validates: Requirements 3.8**

### Property 10: Matcher agrees with a brute-force reference

*For any* recording start, set of rows, and window, the matcher returns `none` if and only if no row is within the window. Otherwise it returns the row with the smallest time difference, and returns `ambiguous` with every row within 10 seconds of that best difference when more than one exists.

**Validates: Requirements 4.1, 4.2, 4.3, 4.4**

### Property 11: Audio conversion yields mono 16-bit PCM

*For any* generated audio of 1 or 2 channels and 8 to 48 kHz, the converted output is mono 16-bit PCM and keeps the same duration within one frame.

**Validates: Requirements 6.2**

### Property 12: Callsign parse round trip across spoken forms

*For any* callsign that fits the Callsign_Pattern, rendering it as NATO words with number words, as spaced letters, or as a joined string and running the parser returns that callsign.

**Validates: Requirements 7.1, 7.2, 7.3**

### Property 13: Parser keeps order and splits on filler words

*For any* list of valid callsigns separated by non-character filler words, the parser returns them in the order given and does not merge neighbours.

**Validates: Requirements 7.4, 7.5**

### Property 14: Every alternative contributes candidates

*For any* set of alternative transcriptions, the parser's result contains every pattern-matching callsign from every alternative.

**Validates: Requirements 7.6**

### Property 15: Callsign normalization is idempotent and format-insensitive

*For any* callsign, `normalize_call` of any variation in case, spacing, or `/suffix` gives the same value, and normalizing twice equals normalizing once.

**Validates: Requirements 8.5**

### Property 16: Ignore list removes exactly the ignored calls

*For any* candidate list and Ignore_List (containing the configured own calls and the repeater call), the filtered list contains no candidate whose normalized call is in the Ignore_List and keeps every other candidate in its original order.

**Validates: Requirements 8.1, 8.2, 8.3, 8.6**

### Property 17: Ranking puts licensed first and never picks among several

*For any* candidates and lookup results, every licensed candidate appears before every not-found candidate, and when two or more are licensed all of them are returned for review.

**Validates: Requirements 9.6, 9.7**

### Property 18: Dry run never uploads

*For any* sequence of operator decisions, when Dry_Run is on the number of upload calls is zero.

**Validates: Requirements 10.5**

### Property 19: Upload only follows add

*For any* sequence of operator decisions, the set of records uploaded is a subset of the records for which the operator chose `add`.

**Validates: Requirements 10.6**

### Property 20: ADIF round trip and required fields

*For any* record with callsign, UTC time, frequency, and mode, parsing the built ADIF text returns the same values. *For any* record with a required field missing, `build_adif` raises an error naming that field.

**Validates: Requirements 11.2, 11.3**

### Property 21: Secrets never appear in output

*For any* secret string and any run output, the redacted output does not contain the secret.

**Validates: Requirements 11.6**

### Property 22: Duplicate upload always warns

*For any* record, after it is recorded as uploaded, a second upload of a record with the same callsign, UTC time, and frequency triggers the warning.

**Validates: Requirements 11.7**

### Property 23: Run history round trip and skip-already-added

*For any* set of recordings with statuses saved to history, loading returns the same statuses, and a second run over the same recordings processes none of those marked `added`.

**Validates: Requirements 12.1, 12.2**

### Property 24: Result counts add up

*For any* run, the counts of added, skipped, flagged, and failed equal the number of recordings processed.

**Validates: Requirements 12.3**

### Property 25: Config round trip

*For any* valid Config, writing it to TOML and loading it returns an equal Config.

**Validates: Requirements 13.1**

### Property 26: Eligibility agrees with a reference model

*For any* recording start, frequency, set of log rows (with directions TX, RX, and unknown), and window, `is_eligible` is true if and only if some row has direction TX, the same frequency, and a time within the window of the recording start. Rows with direction RX or unknown never make a recording eligible.

**Validates: Requirements 14.1, 14.4**

### Property 27: Only eligible recordings are transcribed

*For any* set of recordings and log rows, the fake Transcriber receives calls for exactly the eligible recordings plus the VoiceTx clips associated with them, and no others.

**Validates: Requirements 14.2, 15.4**

### Property 28: VoiceTx association agrees with a reference model

*For any* eligible recording starts, VoiceTx clip starts, and window, a clip is associated with an eligible recording if and only if the absolute difference between their start times is within the window. Clips with no such recording are unassociated.

**Validates: Requirements 15.3, 15.6**

### Requirements coverage by non-property tests

| Requirement | Test type |
|---|---|
| 1.5, 2.2, 2.4, 2.6 | Example |
| 3.1, 3.5, 3.6, 3.9 | Example and edge case |
| 4.5, 5.1 to 5.4 | Example with fake Transcriber |
| 14.3, 14.5, 15.2, 15.5, 15.6 | Example with scripted Prompter and sample VoiceTx clips |
| 15.1 | Property 2 applied to the VoiceTx folder |
| 6.1, 6.3, 6.4 | Integration (real Transcribe, on request) |
| 6.5 to 6.8 | Example with fake Transcriber |
| 7.7, 13.4 | Smoke |
| 8.4 | Example with sample channel list |
| 9.1 to 9.5, 9.8 | Example with fake LookupService |
| 9.4, 11.1 | Integration (QRZ, on request) |
| 10.1 to 10.4, 10.7 | Example with scripted Prompter |
| 11.4, 11.5 | Example |
| 12.4, 13.2, 13.3 | Example and edge case |
