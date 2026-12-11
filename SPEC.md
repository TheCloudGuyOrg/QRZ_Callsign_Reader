# CallSign Reader: Spec and Working Notes

Status: **design only, nothing built or deployed.** Captured from planning conversation on 2026-10-29 so the build can resume without re-explaining.

## 1. Goal

Read a recording of a ham radio contact (WAV), work out the **other station's callsign**, look that callsign up (name, location, email where available), match the recording to the radio's contact log (frequency, mode, time), and, after the user confirms, **create the entry in the user's QRZ logbook**.

Two input types are in scope:

- **Voice** (FM / SSB speech): callsign is spoken, with or without the NATO phonetic alphabet.
- **CW (Morse)**: callsign is keyed as tones.

Own callsign: **N0CALL** (ignore it when it is heard in a recording; confirm with the user and allow additional own calls).

## 2. Inputs

| Input | What we know | What is still unknown |
|---|---|---|
| WAV recordings from the radio | 16-bit PCM expected, mono or stereo | Which timestamp source the radio writes (header metadata, filename, or only the file-system date) |
| Radio contact log (CSV) | Contains date/time, frequency, mode. **Contains the other station's callsign only for D-STAR contacts.** | Exact column names and date/time format; radio clock time zone |

**Action when samples exist:** read one WAV and one CSV (read-only), report the available timestamp source and the column mapping, and ask the user to decide anything ambiguous.

Timestamp sources, in order of preference: embedded metadata (info chunk or Broadcast WAV `bext` chunk), then the filename, then the file-system modified time (usually the *end* of the recording; copying files can change it). Use the clip length to work out the start/end. QRZ needs **UTC**, so the radio's clock setting is needed for conversion.

## 3. Overall workflow

1. For each recording, get its timestamp and length.
2. Match it to the nearest CSV log row within a small window (about 1 to 2 minutes). Take frequency, mode and exact time from the row. If two rows are close, show both and let the user choose. If none match, ask the user for frequency and mode instead of guessing.
3. If the row is **D-STAR**, take the callsign from the log (optionally confirm against the recording).
4. Otherwise decode the audio (voice or CW) and collect every callsign heard.
5. Filter: drop the user's own callsign(s); drop the **repeater's** callsign (see section 6).
6. Look each remaining candidate up in a callsign database and prefer one that is actually licensed.
7. Show the user the result (name, location, email if published) and the exact ADIF record that would be sent.
8. **Only after explicit confirmation**, add the entry to the QRZ logbook.
9. Anything uncertain is flagged for manual entry. Never silently guess.

## 4. Voice pipeline

- Convert the WAV to mono 16-bit PCM (sample rate 8 to 48 kHz).
- Send to **Amazon Transcribe**, language `en-US`.
  - Single-user and short clips: **streaming** API. No S3 bucket or other resource is needed.
  - Long recordings or a multi-user hosted version: **batch** API, which needs an S3 bucket.
- Parse the transcript into characters:
  - NATO words become letters ("kilo" -> K); number words become digits ("niner" -> 9).
  - Spelled letters ("n 0 c a l l") and glued forms ("n0call") pass through.
  - Ordinary words ("this", "is", "over") end a run of characters.
- Match runs with the callsign pattern: 1-2 character prefix (letters, or letter+digit / digit+letter), one digit, 1-4 letter suffix.
- Return all matches in the order spoken.

**Known weakness:** plain spoken letters (no phonetics) are often misheard (B/D/P/T/E/C, M/N, F/S) or come back as real words. Radio audio (band-limited, static, squelch tails) is harder than studio audio. Accuracy has **not** been tested on real recordings.

**Mitigations (planned):**

1. Custom vocabulary in Transcribe for letter names and callsign spellings.
2. Request alternative transcriptions with confidence scores and keep every candidate that fits the callsign pattern.
3. **Validate candidates against a callsign database and prefer a licensed one** (chosen by the user as the most valuable step).
4. When two candidates are close, show both rather than pick silently.

## 5. CW (Morse) pipeline

No AWS service decodes Morse; Transcribe cannot. This is a local signal-processing job (numpy/scipy), no AWS cost.

1. Find the tone with an FFT (strongest narrow peak, typically 400 to 800 Hz) and band-pass filter around it.
2. Detect tone on/off from the envelope with an **adaptive threshold** (handles fading and noise).
3. Measure on/off run lengths. Cluster tone lengths to find the dot length and words-per-minute (WPM = 1200 / dot length in ms). Dash is about 3 dots; gaps are 1 dot (within a letter), 3 (between letters), 7 (between words). Keep re-estimating speed as the recording goes.
4. Look each dot/dash pattern up in a Morse table.
5. Run the same callsign matcher as voice.

Hard part: noise, fading and uneven hand keying. If signal processing alone is not accurate enough, a small neural network trained for CW could be considered later (for example on SageMaker). Try the plain version first.

An `--mode voice|cw|auto` option picks the decoder. In auto mode: one steady narrow tone switching on/off means CW; wide-band speech means voice.

## 6. Callsign handling

- **Own call:** drop N0CALL (and any others the user lists).
- **Repeater ID:** repeaters announce their callsign by voice or CW about every 10 minutes. The user's optional Icom channel list (a CSV whose path is set in the config) names channels with the repeater callsign (for example W0CRA, K0ESD), so the log frequency can tell the app which callsign to ignore.
- **Several calls in one recording:** rank by database validity, and show close candidates to the user.
- **Long conversations:** both stations' calls are heard; the other station's call is the target.

## 7. Callsign lookup sources

| Source | Notes | Verified? |
|---|---|---|
| QRZ XML Data API | Log in with QRZ username/password to get a session key, then look up calls. Richest data (name, address, email) but only what the operator has published. Some features need an XML subscription. | Partly (from public project docs) |
| FCC amateur license database | Public, US only, name and address. Email field may not be reliably filled in. | Not checked |
| callook.info | Free JSON lookup built on FCC data, no login. | **From memory, not checked** |
| HamQTH | Free, free account required. | **From memory, not checked** |

Plan: check candidates against a free source first, then use QRZ for fuller details.

## 8. QRZ logbook entry

- QRZ's logbook interface accepts ADIF records using a **per-logbook API key** (20 characters as tested on 2026-12-11, shown in the QRZ Logbook API section of Settings; public guides say 16, so do not validate the length).
- Real-time upload needs at least an XML subscription (per Ham Radio Deluxe's guide).
- A QSO record needs: callsign, date/time (UTC), frequency or band, mode. A recording supplies only the callsign; the rest comes from the matched log row, or from the user.
- It writes to the user's **real logbook**: always show the exact entry first and require confirmation. Support a dry-run mode.
- **Never** store the API key in code or chat. Use an environment variable or the macOS Keychain.
- Not yet verified: whether entries can be deleted through the API for undo. Confirm before relying on it.

## 9. Interface options

1. **Command line:** steps through each recording ("Add to QRZ logbook? [y]es / [n]o / [e]dit / [s]kip"). Quickest to build and good for proving the callsign detection works.
2. **Small local web page (recommended after the CLI works):** runs on the Mac. Drop in recordings and the CSV; a review table shows time (UTC), frequency/mode, a play button, the callsign(s) heard with licensed/not-licensed marks, lookup details, a manual-entry box, and a checkbox per contact. A single "Add selected to QRZ" button, with the ADIF preview shown first. Uncertain rows are highlighted.
3. **Possible future hosted version:** for a small group of friends or a ham club. See section 10.

Build order: **CLI first, then web page, then hosting.**

## 10. Possible future hosted version (small pilot: friends or a ham club)

This is an idea only. Nothing is planned or built. A hosted version would need a backend in addition to a static front end.

- **Sign-in:** Amazon Cognito, invite-only signup at first.
- **Backend:** API Gateway + Lambda.
- **Storage:** per-user S3 folders with a lifecycle rule deleting uploads after about a day; job records in DynamoDB.
- **Transcription:** Transcribe batch (needs the S3 bucket).
- **Front end:** a static review page served from any web host.
- **Infrastructure as code:** write CloudFormation or CDK so it can be reviewed before anything is created.

Design rules:

1. **QRZ credentials:** each user uses their own QRZ login/API key. QRZ terms appear to tie lookups to the subscriber's own account, so running everyone's lookups on the host's account could violate them. **Read QRZ's terms before launch.** Safest approach: do not store keys; the user enters the key per session. Storing keys encrypted is possible (for example Secrets Manager, about $0.40 per key per month) but makes the host responsible for them.
2. **Cost abuse:** file length and size caps, per-user daily limits, an AWS Budgets alarm (about $20).
3. **Privacy:** recordings contain other people's conversations, and lookups return names and emails. Show lookup details only to signed-in users, keep nothing longer than needed, and include a short privacy notice.
4. **Lookups:** FCC data is public, so one shared lookup is fine; anything from QRZ uses the user's own login.
5. **Security basics:** upload through time-limited presigned S3 links, with type and size checks, and a WAF in front.

## 11. Cost estimate (small pilot)

About **$1 to $15 per month**, nearly all of it Amazon Transcribe. Treat as approximate.

- Transcribe prices found were **conflicting**: about $0.024/min in one guide, $0.006/min batch and $0.01/min streaming in another. Verify on the official pricing page: https://aws.amazon.com/transcribe/pricing/. The free tier is 60 minutes per month.
- Example: 10 users x 20 one-minute clips = about 200 min = roughly $1.20 to $4.80. A 20-user club at about 500 min = roughly $3 to $12.
- Cognito: reports say a free tier of up to 10,000 monthly users is still offered; a small club should pay nothing. Verify.
- Lambda, API Gateway, DynamoDB, S3: pennies, mostly free tier. Not priced precisely.
- CW decoding is local and costs nothing in AWS.
- Each user needs their own QRZ XML subscription for lookups and logbook upload.

## 12. Existing code

**None.** Two draft files (`callsign_parser.py`, `callsign_reader.py`) were written during planning, but they are no longer on disk (checked 2026-10-29), so treat the build as starting from scratch. They were never run.

State of the environment: no AWS calls were made, no dependencies were installed, no virtual environment exists, and no AWS account check was run (the user declined the `aws sts get-caller-identity` command).

Design carried over from the drafts:

- A parser module that turns a transcript into callsign candidates (NATO words, number words, spelled letters, glued form, then the pattern match from section 4), kept separate from the AWS code so it works without the SDK.
- A CLI that loads a WAV, converts it to mono 16-bit PCM, streams it to Amazon Transcribe (`amazon-transcribe` package, not yet installed or version-pinned), then prints the first matching callsign and lists any others on stderr.

## 13. Open decisions and questions

- [ ] Sample WAV and sample CSV from the radio (needed to confirm timestamp source and CSV columns).
- [ ] Radio clock time zone, for the UTC conversion.
- [ ] Confirm own callsign(s) to ignore beyond N0CALL.
- [ ] Does the user have a QRZ XML subscription and a logbook API key?
- [ ] Confirm QRZ API terms of use, and whether logbook entries can be deleted through the API.
- [ ] Verify callook.info and HamQTH behavior and terms.
- [ ] Check official Transcribe pricing.
- [ ] How to handle long recordings (switch to batch plus S3).
- [ ] Which AWS region to use (the default is us-east-1).
- [ ] Decide on the AWS infrastructure approach (CloudFormation vs CDK) when hosting is reached.

## 14. How to resume

1. Read this file.
2. Ask the user for the sample WAV and CSV, or for permission to run the AWS account check.
3. Build the CLI first (voice), test on real recordings, then add the log matching, database lookup and QRZ upload, each with a confirmation step.
4. Ask before creating any AWS resources or making any call that sends audio or data to a third party.
