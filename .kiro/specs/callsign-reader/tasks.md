# Implementation Plan: CallSign Reader

## Overview

Python 3 command-line tool, built bottom-up: pure modules first (with property tests), then the network edges behind interfaces, then the CLI and review loop. Tasks marked `*` are optional tests. Integration tests with real AWS or QRZ run only on request. Do not create AWS resources.

## Tasks

- [x] 1. Set up the project
  - Create the `callsign_reader` package, `tests/`, `pyproject.toml`, and a pinned `requirements.txt` (amazon-transcribe, keyring, requests, pytest, hypothesis) under `_My_Projects/CallSign_Reader/`
  - Create a virtual environment and a `.gitignore` that excludes `.venv`, `history.db`, and any file holding secrets
  - Add copies of a few sample WAV files and CSV logs as read-only test fixtures
  - _Requirements: 7.7, 13.4_

- [x] 2. Config and time utilities
  - [x] 2.1 Implement `config.py` (TOML load, validation, defaults: region `us-east-1`, concurrency 5, window 120 s) and `timeutil.py` (filename and log date parse/format, `to_utc`)
    - Missing or invalid values name the setting and stop; missing offset blocks upload
    - _Requirements: 2.1, 2.5, 2.6, 3.4, 13.1, 13.2, 13.3_
  - [ ]* 2.2 Write property tests for time and config
    - **Property 3: Filename timestamp round trip**
    - **Property 5: UTC conversion shifts by the offset**
    - **Property 6: Log date round trip**
    - **Property 25: Config round trip**
    - **Validates: Requirements 2.1, 2.5, 3.4, 13.1**
  - [ ]* 2.3 Write example tests for config errors and defaults
    - _Requirements: 2.6, 13.2, 13.3_

- [x] 3. Recording scanner
  - [x] 3.1 Implement `scanner.py`: recursive `.wav` search for both the Voice and VoiceTx folders, copy-suffix duplicate detection by name and SHA-256, filename timestamp with mtime-minus-length fallback (marked estimated, needed for VoiceTx clips), WAV length, unsupported-format reporting, counts
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 15.1, 15.2_
  - [ ]* 3.2 Write property tests for the scanner
    - **Property 1: Scanner finds all recordings**
    - **Property 2: Duplicate detection needs both name and content**
    - **Property 4: WAV length from header**
    - **Validates: Requirements 1.1, 1.2, 1.3, 1.4, 2.3**
  - [ ]* 3.3 Write example tests for counts, mtime fallback, and unsupported WAV
    - _Requirements: 1.5, 2.2, 2.4_

- [x] 4. Log parser and matcher
  - [x] 4.1 Implement `logparser.py`: layout A/B detection, row normalization to `LogRow` including direction (TX/RX from layout A, unknown for layout B), `clean_call`, identical-copy skipping, row and header error reporting
    - _Requirements: 3.1, 3.2, 3.3, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10_
  - [ ]* 4.2 Write property tests for the log parser
    - **Property 7: Layout detection and normalization agree**
    - **Property 8: Identical log copies are ignored**
    - **Property 9: Callsign cleaning is idempotent and trimmed**
    - **Validates: Requirements 3.2, 3.3, 3.7, 3.8, 3.10**
  - [ ]* 4.3 Write example and edge tests using the real sample CSVs (unknown header, bad date row, DV callsign kept)
    - _Requirements: 3.1, 3.5, 3.6, 3.9_
  - [x] 4.4 Implement `matcher.py`: nearest row in window, 10-second ambiguity, no-match result, frequency and mode taken from the row
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_
  - [ ]* 4.5 Write property test for the matcher
    - **Property 10: Matcher agrees with a brute-force reference**
    - **Validates: Requirements 4.1, 4.2, 4.3, 4.4**
  - [x] 4.6 Implement eligibility and VoiceTx association in `matcher.py`: `is_eligible` (same-frequency TX row within the window, unknown and RX rows ignored) and `associate_voicetx`, plus counts of excluded recordings and unassociated clips
    - _Requirements: 14.1, 14.3, 14.4, 15.3, 15.6_
  - [ ]* 4.7 Write property tests for eligibility and association
    - **Property 26: Eligibility agrees with a reference model**
    - **Property 28: VoiceTx association agrees with a reference model**
    - **Validates: Requirements 14.1, 14.4, 15.3, 15.6**

- [x] 5. Checkpoint: pure ingest layer
  - Run all tests, confirm the real sample recordings and logs load and match, and ask the user if questions come up.

- [x] 6. Callsign extraction and filtering
  - [x] 6.1 Implement `callsign_parser.py`: NATO and number-word tables, run building, pattern match, order kept, all alternatives; no AWS imports
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7_
  - [ ]* 6.2 Write property tests for the parser
    - **Property 12: Callsign parse round trip across spoken forms**
    - **Property 13: Parser keeps order and splits on filler words**
    - **Property 14: Every alternative contributes candidates**
    - **Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5, 7.6**
  - [x] 6.3 Implement `filtering.py`: `normalize_call`, Ignore_List (configured own calls, repeater call), optional channel-list lookup by frequency
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6_
  - [ ]* 6.4 Write property tests for filtering
    - **Property 15: Callsign normalization is idempotent and format-insensitive**
    - **Property 16: Ignore list removes exactly the ignored calls**
    - **Validates: Requirements 8.1, 8.2, 8.3, 8.5, 8.6**
  - [ ]* 6.5 Write an example test for repeater lookup using an Icom channel-list CSV
    - _Requirements: 8.4_
  - [x] 6.6 Implement `ranking.py`: licensed above not found, all licensed shown, manual-entry flag when none
    - _Requirements: 9.6, 9.7, 9.8_
  - [ ]* 6.7 Write property test for ranking
    - **Property 17: Ranking puts licensed first and never picks among several**
    - **Validates: Requirements 9.6, 9.7**

- [x] 7. Audio conversion and Transcribe client
  - [x] 7.1 Implement `audio.py`: convert to mono 16-bit PCM
    - _Requirements: 6.2_
  - [ ]* 7.2 Write property test for audio conversion
    - **Property 11: Audio conversion yields mono 16-bit PCM**
    - **Validates: Requirements 6.2**
  - [x] 7.3 Implement `transcriber.py` behind the `Transcriber` protocol: streaming client with `en-US`, alternatives, optional custom vocabulary, bounded concurrency, per-clip error capture
    - _Requirements: 6.1, 6.3, 6.4, 6.5, 6.6, 6.8_
  - [x] 7.4 Implement the pre-send summary: clip count, total minutes, estimated cost at $0.01 per minute, and a required confirmation
    - _Requirements: 6.7, 12.4_
  - [ ]* 7.5 Write example tests with a fake Transcriber for batch-before-review, failure continuation, concurrency limit, and confirmation
    - _Requirements: 6.5, 6.6, 6.7, 6.8_
  - [ ]* 7.6 Write property test that only eligible recordings and their associated VoiceTx clips reach the Transcriber
    - **Property 27: Only eligible recordings are transcribed**
    - **Validates: Requirements 14.2, 15.4**

- [x] 8. Lookup service
  - [x] 8.1 Check the free lookup source (callook.info, FCC data, or HamQTH) against its current documentation and terms, and record the choice in the design
    - _Requirements: 9.1_
  - [x] 8.2 Implement `lookup.py`: free-source lookup first, optional QRZ XML detail lookup, licensed / not found / unknown with reason
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5_
  - [ ]* 8.3 Write example tests with a fake HTTP layer for licensed, not found, and unreachable cases
    - _Requirements: 9.2, 9.3, 9.5, 9.8_

- [x] 9. ADIF, QRZ upload, and history
  - [x] 9.1 Implement `adif.py`: build and parse records, required-field check
    - _Requirements: 11.2, 11.3_
  - [ ]* 9.2 Write property test for ADIF
    - **Property 20: ADIF round trip and required fields**
    - **Validates: Requirements 11.2, 11.3**
  - [x] 9.3 Confirm QRZ logbook endpoint, request format, and terms of use against current QRZ documentation, and record findings in the design
    - _Requirements: 11.1_
  - [x] 9.4 Implement `qrz.py`: upload with key from `QRZ_API_KEY` or macOS Keychain service `callsign-reader-qrz`; error text surfaced; secret redaction on all output
    - _Requirements: 11.1, 11.4, 11.5, 11.6_
  - [ ]* 9.5 Write property test for redaction
    - **Property 21: Secrets never appear in output**
    - **Validates: Requirements 11.6**
  - [x] 9.6 Implement `history.py` (SQLite): store results, query by recording hash and by call, UTC time, frequency
    - _Requirements: 11.7, 12.1, 12.2_
  - [ ]* 9.7 Write property tests for history and duplicate warning
    - **Property 22: Duplicate upload always warns**
    - **Property 23: Run history round trip and skip-already-added**
    - **Validates: Requirements 11.7, 12.1, 12.2**
  - [ ]* 9.8 Write example tests for QRZ error handling and key source
    - _Requirements: 11.4, 11.5_

- [x] 10. Checkpoint: edges ready
  - Run all tests and ask the user if questions come up.

- [x] 11. Review loop and CLI
  - [x] 11.1 Implement `review.py`: view with local and UTC time, frequency, mode, candidates with their source (log, transcript, voicetx), lookup details, exact ADIF; not-confirmed marking for excluded recordings; add / edit / skip / quit; highlights for estimated times and manual-entry flags; Dry_Run
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.7, 14.5, 15.5_
  - [ ]* 11.2 Write property tests for the review loop
    - **Property 18: Dry run never uploads**
    - **Property 19: Upload only follows add**
    - **Validates: Requirements 10.5, 10.6**
  - [ ]* 11.3 Write example tests with a scripted Prompter for display, edit, and highlights
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.7_
  - [x] 11.4 Implement `cli.py`: wire scan (Voice and VoiceTx), log parse, match, eligibility gate, VoiceTx association, DV log candidates, transcribe-all, filter, lookup, review, upload, history, and the final counts (including excluded recordings and unassociated clips); add `--dry-run`, `--reprocess`, and `--include-unconfirmed`
    - _Requirements: 4.4, 5.1, 5.2, 5.3, 5.4, 12.2, 12.3, 14.2, 14.3, 14.5, 15.4, 15.6_
  - [ ]* 11.5 Write property test for counts and example tests for the DV skip path
    - **Property 24: Result counts add up**
    - **Validates: Requirements 12.3**
    - _Requirements: 5.1, 5.2, 5.3, 5.4_

- [x] 12. Final checkpoint
  - Run the full test suite. Run the CLI with `--dry-run` on the sample folders and review the output with the user. Do not upload to QRZ until the user confirms.

- [x] 13. Results file, cleanup, and configurable callsign
  - [x] 13.1 Add a results writer: after a non-dry run, write `results/callsigns_<timestamp>.csv` with recording name, UTC time, frequency, mode, chosen callsign, and outcome for every reviewed recording
    - _Requirements: 16.2_
  - [x] 13.2 Add a `--cleanup` option: after the results file is written, list recordings (and their duplicate copies) with final outcomes (added, skipped by operator, excluded) and the log files when every recording is final, ask for confirmation, then delete only inside the configured folders; never in dry-run; keep the content hashes in history
    - _Requirements: 16.3, 16.4, 16.5, 16.6, 16.7_
  - [x] 13.3 Remove every hard-coded callsign from the code: require non-empty `own_calls` in the Config, and derive the ignore list, the QRZ station callsign, the Keychain account name, and the user agent from the first own call
    - _Requirements: 17.4_
  - [ ]* 13.4 Write example tests for the results file, cleanup selection and confirmation, the dry-run guard, and the callsign config
    - _Requirements: 16.2, 16.3, 16.4, 16.5, 16.6, 16.7, 17.4_

- [x] 14. Prepare the project for GitHub
  - [x] 14.1 Scan the whole project (code, tests, fixtures, docs, SPEC.md, .kiro specs) for AWS account IDs, keys, profile names, and references to the owner's sites or hosting; remove or generalize them; blank latitude, longitude, and altitude in the test fixtures
    - _Requirements: 17.1, 17.2, 17.6_
  - [x] 14.2 Update `.gitignore` to exclude the contents of `Recordings` and `QRZ_Logs`, `results`, `config.toml`, `history.db`, `.venv`, and secrets, with `.gitkeep` files keeping the empty folders; add a `run.sh` that runs the tool with the project venv
    - _Requirements: 17.5_
  - [x] 14.3 Rewrite the README: AWS account and credential setup with the minimum permission for Transcribe streaming, QRZ logbook key in the Keychain, config setup, placing logs and recordings in the folders, running from Kiro's terminal or any terminal (dry-run first), the cleanup option, cost notes, and a privacy note about recordings and logs
    - _Requirements: 17.3, 17.7_
  - [x] 14.4 Final check: run the full test suite, run a dry run, and grep once more for personal data
    - _Requirements: 17.1, 17.2, 17.6_

- [x] 15. Support Windows and Linux
  - [x] 15.1 Review the code for platform assumptions (paths, file times, keyring backends, line endings, config path strings), fix any real problems, add a Windows launcher `run.bat` next to `run.sh`, and make the README give setup, QRZ key, and run instructions for macOS, Linux, and Windows
    - _Requirements: 17.3, 17.7, 17.8_

- [x] 16. Fix Transcribe streaming frame size
  - [x] 16.1 Send audio to Amazon Transcribe in short frames (about 100 ms each, computed from the sample rate) instead of 16 KB chunks, because the first live dry run failed 111 of 127 clips with "Your stream is too big"; retry only the clips that failed, and add a test that checks the frame size for 8 kHz and 16 kHz audio
    - _Requirements: 6.1, 6.6_

- [x] 17. Review by contact session, usable without scripted answers
  - [x] 17.1 Add `sessions.py`: group eligible recordings on the same frequency into contact sessions using `session_gap_seconds` (add to Config with default 300), merge their candidates, and keep the first recording's start time; add the Contact_Session type
    - _Requirements: 18.1, 18.3_
  - [x] 17.2 Extend `ranking.py`: near-match detection between candidates (equal, one contains the other, or one character apart), a conflict list per session, and pre-selection only when exactly one licensed candidate has no near match
    - _Requirements: 18.6, 18.7_
  - [x] 17.3 Rework `review.py` and `cli.py` to review per session with numbered candidates, conflict warnings, no-candidate sessions counted and written to the results file as "no callsign found" (shown with `--review-all`), blank match-choice answer taking the nearest row, a clean stop with a count when input ends, and a closing summary with next steps
    - _Requirements: 18.2, 18.3, 18.4, 18.5, 18.8, 18.10, 18.11_
  - [x] 17.4 Add `--save-transcripts` writing `results/transcripts_<timestamp>.csv` with recording, text, and confidence for every transcript
    - _Requirements: 18.9_
  - [x] 17.5 Update the README (options, how a review works, what the results file holds) and add tests for sessions, near-match pre-selection, no-candidate counting, and the end-of-input stop
    - _Requirements: 18.1, 18.4, 18.6, 18.7, 18.11_
  - [x] 17.6 Final check: full test suite, then a dry run on the real folders with blank answers only, and confirm the number of sessions shown, that KM4PE and KM4PEH raise a conflict warning, and that nothing is pre-selected for it
    - _Requirements: 18.2, 18.6, 18.7_

## Notes

- Integration tests (real Transcribe, real QRZ) run only when the user asks and always start in dry-run.
- Store the QRZ logbook key in the Keychain yourself with `security add-generic-password -s callsign-reader-qrz -a N0CALL -w` (it prompts for the key, so it stays out of shell history).

## Task Dependency Graph

```json
{
"waves": [
  { "id": 0, "tasks": ["1"] },
  { "id": 1, "tasks": ["2.1", "3.1", "4.1", "6.1", "7.1", "9.1"] },
  { "id": 2, "tasks": ["2.2", "2.3", "3.2", "3.3", "4.2", "4.3", "4.4", "6.2", "6.3", "6.6", "7.2", "7.3", "8.1", "9.2", "9.3", "9.6"] },
  { "id": 3, "tasks": ["4.5", "4.6", "6.4", "6.5", "6.7", "7.4", "8.2", "9.4", "9.7"] },
  { "id": 4, "tasks": ["4.7", "7.5", "7.6", "8.3", "9.5", "9.8"] },
  { "id": 5, "tasks": ["5", "10", "11.1"] },
  { "id": 6, "tasks": ["11.2", "11.3", "11.4"] },
  { "id": 7, "tasks": ["11.5"] },
  { "id": 8, "tasks": ["12"] },
  { "id": 9, "tasks": ["13.1", "13.3"] },
  { "id": 10, "tasks": ["13.2", "13.4"] },
  { "id": 11, "tasks": ["14.1"] },
  { "id": 12, "tasks": ["14.2", "14.3"] },
  { "id": 13, "tasks": ["14.4"] },
  { "id": 14, "tasks": ["15.1"] },
  { "id": 15, "tasks": ["16.1"] },
  { "id": 16, "tasks": ["17.1", "17.2"] },
  { "id": 17, "tasks": ["17.3"] },
  { "id": 18, "tasks": ["17.4"] },
  { "id": 19, "tasks": ["17.5"] },
  { "id": 20, "tasks": ["17.6"] }
]
}
```
