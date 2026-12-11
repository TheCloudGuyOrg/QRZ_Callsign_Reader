# CallSign Reader

## What It Does

CallSign Reader reads your radio's WAV recordings and CSV contact logs, finds the other station's callsign, and adds contacts you personally talked to to your QRZ logbook after you confirm each one.

Only recordings that fall near a TX row in the radio log are processed. That filter keeps out traffic you only listened to.

Nothing is sent to QRZ unless you choose `add` for that contact, and never with `--dry-run`.

## Requirements

- Python 3.10 or newer.
- macOS, Linux, or Windows.
- An AWS account. The tool uses Amazon Transcribe streaming to turn audio into text.
- A QRZ account with an XML subscription, and a QRZ logbook API key.
- A place to keep the QRZ key: the system keyring (macOS Keychain, Windows Credential Manager, or a Linux Secret Service such as GNOME Keyring or KWallet), or the `QRZ_API_KEY` environment variable.

## Setup

### 1. Install Python 3.10 or newer

| System | How |
|---|---|
| macOS | Installer from https://www.python.org/downloads/, or `brew install python` |
| Linux | `sudo apt install python3 python3-venv python3-pip` (Debian, Ubuntu) or `sudo dnf install python3 python3-pip` (Fedora) |
| Windows | Installer from https://www.python.org/downloads/ (tick "Add python.exe to PATH"). The `py -3` launcher comes with it. |

### 2. Get the code, create the virtual environment, and copy the config

macOS and Linux:

```
git clone https://github.com/TheCloudGuyOrg/QRZ_Callsign_Reader
cd QRZ_Callsign_Reader
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp config.example.toml config.toml
```

Windows (Command Prompt or PowerShell):

```
git clone https://github.com/TheCloudGuyOrg/QRZ_Callsign_Reader
cd QRZ_Callsign_Reader
py -3 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy config.example.toml config.toml
```

### 3. Edit `config.toml`

Two settings are required:

- `own_calls`: your callsigns, for example `["N0CALL"]`. The first one is your station call. Your own calls are never offered as the other station.
- `radio_utc_offset_hours`: the offset of the radio's clock from UTC. Check the radio's clock setting, because the tool trusts this number to match recordings to log rows and to set the contact time sent to QRZ. For example, use `-7` if the radio is set to Mountain Standard Time. Remember that the radio does not change for daylight saving time on its own.

`config.toml` is ignored by git and holds no secrets. The other settings have defaults and are described in `config.example.toml`.

One of those settings is `session_gap_seconds` (default `300`). Recordings on the same frequency that start no more than this many seconds apart are reviewed together as one contact session. Raise it if one conversation is split into several sessions. Lower it if separate contacts are merged.

Paths in `config.toml` are relative to the folder that holds it. For an absolute path on Windows, use forward slashes, for example `recordings_dir = "C:/radio/Recordings/Voice"`, or a single-quoted string such as `'C:\radio\Recordings\Voice'`. A backslash inside double quotes is an escape character and makes the file invalid.

## AWS Setup

Skip any step you have already done.

1. Create an AWS account at https://aws.amazon.com/.
2. In the IAM console, create an IAM user (or a role) for this tool. Attach a policy that allows only this action:

   ```
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Effect": "Allow",
         "Action": "transcribe:StartStreamTranscription",
         "Resource": "*"
       }
     ]
   }
   ```

   The tool uses the HTTP/2 streaming API, so `StartStreamTranscription` is the action it needs. The separate `StartStreamTranscriptionWebSocket` action is only for WebSocket clients and is not needed here. See the [Amazon Transcribe action list](https://docs.aws.amazon.com/service-authorization/latest/reference/list_transcribe.html).
3. Install the [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html). It works the same on macOS, Linux, and Windows. Then give your computer credentials for that user. Either run `aws configure` with an access key for the IAM user, or sign in with an SSO profile (`aws configure sso`).
4. In `config.toml`, set `aws_profile` (uncomment it) to the profile name and `aws_region` to the region you want, for example `us-east-1`.

Never commit access keys. `config.toml` and any key files are git-ignored.

The tool creates no AWS resources. It does not use S3 or any other service.

### AWS Cost

Streaming Transcribe costs about $0.01 per minute of audio at the time of writing. New AWS accounts get a free tier of 60 minutes per month for the first 12 months. Check the current prices at https://aws.amazon.com/transcribe/pricing/.

Before it sends any audio, the tool shows the number of clips, the total minutes, and the estimated cost, and asks you to confirm.

## QRZ Key

Find your logbook API key in QRZ: Logbook, Settings, QRZ Logbook API section.

The tool looks for the key in the `QRZ_API_KEY` environment variable first, then in the system keyring under the service `callsign-reader-qrz` and your callsign (the first entry in `own_calls`, shown here as `YOURCALL`). If neither has it, the tool names both options and stops. It does not print a traceback.

### macOS

Store the key in the Keychain. The command prompts for the key, so it stays out of your shell history:

```
security add-generic-password -s callsign-reader-qrz -a YOURCALL -w
```

### Windows

Store the key in Windows Credential Manager. Run this with the venv's Python. It prompts for the key without showing it:

```
.venv\Scripts\python -c "import keyring, getpass; keyring.set_password('callsign-reader-qrz', 'YOURCALL', getpass.getpass('QRZ key: '))"
```

Or use an environment variable. In PowerShell, for the current window only:

```
$env:QRZ_API_KEY = "..."
```

In Command Prompt, `setx QRZ_API_KEY "..."` keeps the key for new windows, but it is then stored in your user environment and your command history.

### Linux

If a Secret Service such as GNOME Keyring or KWallet is running (a normal desktop login), store the key with the venv's Python. It prompts without showing the key:

```
.venv/bin/python -c "import keyring, getpass; keyring.set_password('callsign-reader-qrz', 'YOURCALL', getpass.getpass('QRZ key: '))"
```

On a headless machine or over SSH there is usually no keyring. Set the variable in the shell for that session instead:

```
export QRZ_API_KEY=...
```

Do not save the key in a file that is committed to git.

The key is read only when a real upload can happen.

## How To Use

Put your files in the project folders:

- `Recordings/Voice`: the radio's WAV recordings.
- `Recordings/VoiceTx`: your own transmissions, if your radio saves them.
- `QRZ_Logs`: the radio's CSV logs.

Open a terminal in the project folder. In Kiro, open the project folder and use its built-in terminal (Terminal menu, New Terminal). It opens in the project folder with your default shell: zsh or bash on macOS and Linux, PowerShell on Windows. Any other terminal works too.

Use the launcher for your system:

| System | Launcher |
|---|---|
| macOS, Linux | `./run.sh` |
| Windows (Command Prompt or PowerShell) | `.\run.bat` |
| Any system | the venv's Python: `.venv/bin/python -m callsign_reader` (Windows: `.venv\Scripts\python -m callsign_reader`) |

Run in three steps. On Windows, use `.\run.bat` in place of `./run.sh`:

```
./run.sh --dry-run --no-transcribe
./run.sh --dry-run
./run.sh
```

1. The first run checks that your files and settings load. It sends nothing to AWS or QRZ.
2. The second run adds the Transcribe step and the callsign lookups, still without uploading to QRZ.
3. The third run is the real one. You review each contact session and choose a callsign, then `add`, `edit`, `skip`, or `quit`.

The launchers use the project's `.venv` and `config.toml`, and stop with a message if either is missing. If `./run.sh` reports permission denied, run `chmod +x run.sh` once.

The tool asks before it sends audio to Amazon Transcribe, and again before it looks up callsigns on callook.info.

### How A Run Proceeds
Each run goes through the same steps in order:
1. Scan. The tool reads the WAV files in `Recordings/Voice` and `Recordings/VoiceTx`, and the CSV logs in `QRZ_Logs`.
2. Log match. Each recording is matched to the log rows near its time. If nearby rows differ in frequency or mode, you see a numbered list of rows. Type a number to pick one. A blank answer takes row 1, the row nearest in time. Any other answer declines the recording, and it is written to the results file as "unresolved".
3. Eligibility. Only recordings near a TX row in the log go on. The rest are "excluded" (use `--include-unconfirmed` to see them, marked "not confirmed").
4. Confirmation before audio goes to AWS. The tool shows the number of clips, the total minutes, and the estimated cost, then asks `[y/N]`. Answer `n` and no audio leaves your computer.
5. Lookups confirmation. The tool says how many callsigns it would check on callook.info (only the callsigns are sent) and asks `[y/N]`. If you decline, candidates stay "unknown".
6. Review by contact session. Recordings on the same frequency that start within `session_gap_seconds` of each other (default 300) are one contact session, because one conversation often makes several recordings. You review each session once. One QRZ entry is made per session, using the start time of its first recording, so a contact is not logged twice.

The tool tells you how many sessions it found, how many are up for review, and how many have no callsign.

### What A Review Screen Looks Like
```
============================================================
Contact session: 3 recordings
Local time: 2026-10-27 12:00:05
UTC time:   2026-10-27 19:00:05
Frequency:  146.52 MHz
Mode:       FM
Recordings:
  20261027_120000B.wav  2026-10-27 12:00:00
  20261027_120018B.wav  2026-10-27 12:00:18
  20261027_120140B.wav  2026-10-27 12:01:40
Candidates:
  1. N0CALL  source: transcript conf 0.90
      licensed: Name, City ST
  2. N0CALLA  source: transcript conf 0.85
      licensed: Name, City ST
** WARNING: N0CALL and N0CALLA look alike: check which is right **
Selected call: (none) - choose a number
ADIF: cannot build (missing field CALL)
Number = pick call / [a]dd / [e]dit / [s]kip / [q]uit:
```
The candidates come from all the recordings in the session. Each shows its source (log, transcript, or VoiceTx), the Transcribe confidence, and the callook.info result. A `*` marks the selected call.

Your choices at the prompt:
- A number: pick that candidate. The screen is shown again with it selected.
- `a`: add the selected call to your QRZ logbook. It is refused until a call is selected.
- `e`: edit. You are asked for the callsign, frequency, mode, and UTC time. A blank answer keeps the current value. Use this to type in a call the tool did not find.
- `s`: skip this session. Nothing is sent.
- `q`: quit. Sessions you have not reviewed are left alone.

### Why Nothing Is Pre-Selected When Two Calls Look Alike
The tool pre-selects a candidate only when exactly one candidate is licensed and no other candidate in the session looks like it. Two candidates look alike when they are one character apart or one contains the other. For example, `KM4PE` and `KM4PEH` look alike, and so do `N0CALL` and `N0CALLA`. Radio audio often drops or adds a letter, and both calls may belong to real people, so the tool cannot tell which is right. It shows the warning and leaves the choice to you. Type a number to pick one, because `a` is refused until you do. Check the audio if you are unsure.

### Sessions With No Callsign
- A session with no candidate is not prompted for. The tool counts it and writes its recordings to the results file with the outcome "no callsign found".
- `--save-transcripts` writes `results/transcripts_<timestamp>.csv` with the text and confidence of every transcript, so you can see what Transcribe heard. The file holds conversation text, so keep it private. It is git-ignored with the rest of `results`.
- `--review-all` also shows these sessions, with `(none)` under Candidates. Press `e` and type the call in by hand.
- `--cleanup` keeps the recordings of "no callsign found" sessions so you can check them later.

### Stopping Early
If you press `q`, or input ends (for example Ctrl-D or a closed pipe), the tool stops cleanly. It says how many sessions were left unreviewed. Nothing unreviewed is logged to QRZ or recorded as done, so the next run offers those sessions again. `--cleanup` is skipped after an early stop.

### The Closing Summary
At the end the tool prints a run report: sessions found, reviewed, added, skipped, flagged, failed, and without a callsign. A "Next steps" list follows. It points you to `--save-transcripts` or `--review-all` when sessions had no callsign, and suggests `--cleanup` when everything is final.

### Options

- `--config PATH`: use this config file instead of `config.toml` in the project folder.
- `--dry-run`: review everything but send nothing to QRZ and delete nothing.
- `--reprocess`: include recordings that an earlier run already added.
- `--include-unconfirmed`: also list recordings with no TX row in the log, marked "not confirmed".
- `--no-transcribe`: skip Amazon Transcribe. Only contacts with a callsign in the log are found, and no audio leaves your computer.
- `--review-all`: also show contact sessions with no callsign found, so you can type a call in with `e`.
- `--save-transcripts`: write `results/transcripts_<timestamp>.csv` with the text and confidence of every transcript. The file contains conversation text.
- `--cleanup`: after the results file is written, offer to delete processed files (see below).

### Results File

After a real run, the tool writes `results/callsigns_<timestamp>.csv`. It has one row for every recording, with the recording name, UTC time, frequency, mode, chosen callsign, and outcome. Every recording in a session gets the session's outcome. The outcomes are:
- `added`: sent to your QRZ logbook.
- `skipped`: you chose `s`, or the contact was not sent (for example, a duplicate you declined to upload again).
- `no callsign found`: the session had no candidate and was not prompted for.
- `failed`: the upload to QRZ did not succeed. The contact is left unlogged.
- `excluded`: no TX row in the log, so the recording was not offered.
- `unresolved`: you declined the log-row choice for the recording.

### Cleanup

`--cleanup` lists what it would delete and asks before deleting anything. It never runs with `--dry-run`, and it is skipped if you quit the review early.

It deletes:

- Recordings whose outcome is final (added, skipped by you, or excluded), along with their duplicate copies.
- The VoiceTx clips and the log files, only when every recording in the run is final.

It keeps:

- Recordings that are not final, including the recordings of "no callsign found" sessions, so you can check the audio later.
- Anything outside the configured recording and log folders.
- The content hash of each deleted recording, stored in `history.db`, so the same recording is not offered again.

## Privacy

- Recordings and logs hold other people's conversations and your location. The `Recordings`, `QRZ_Logs`, and `results` contents, `config.toml`, and `history.db` are git-ignored.
- Audio goes to AWS only after you confirm the summary.
- Callsigns go to callook.info only after you confirm.
- The QRZ key is never printed and never stored in a file.

## Limitations

- Accuracy on radio audio is untested for callsigns spoken without phonetic words. Always check the callsign before you choose `add`.
- The Transcribe SDK used here cannot request alternative transcripts.
- CW (Morse) is not supported.
- Tested with Icom ID-5100 and ID-5200 style logs.
- Developed and tested on macOS. The Linux and Windows steps have not been run on those systems yet.

## Tests

macOS and Linux:

```
.venv/bin/python -m pytest
```

Windows:

```
.venv\Scripts\python -m pytest
```

See `SPEC.md` and `.kiro/specs/callsign-reader/` for the full specification.

## License

GNU General Public License v3.0. See [LICENSE](LICENSE).
