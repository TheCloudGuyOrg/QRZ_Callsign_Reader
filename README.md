# CallSign Reader

## What It Does

CallSign Reader reads your radio's WAV recordings and CSV contact logs, finds the other station's callsign, and adds contacts you personally talked to to your QRZ logbook after you confirm each one.

Only recordings that fall near a TX row in the radio log are processed. That filter keeps out traffic you only listened to.

Nothing is sent to QRZ unless you choose `add` for that contact, and never with `--dry-run`.

## Requirements

- Python 3.10 or newer.
- An AWS account. The tool uses Amazon Transcribe streaming to turn audio into text.
- A QRZ account with an XML subscription, and a QRZ logbook API key.
- macOS if you want to keep the QRZ key in the Keychain. On other systems, set the `QRZ_API_KEY` environment variable.

## Setup

Clone the repository and create the virtual environment:

```
git clone https://github.com/TheCloudGuyOrg/QRZ_Callsign_Reader
cd QRZ_Callsign_Reader
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp config.example.toml config.toml
```

Edit `config.toml`. Two settings are required:

- `own_calls`: your callsigns, for example `["N0CALL"]`. The first one is your station call. Your own calls are never offered as the other station.
- `radio_utc_offset_hours`: the offset of the radio's clock from UTC. Check the radio's clock setting, because the tool trusts this number to match recordings to log rows and to set the contact time sent to QRZ. For example, use `-7` if the radio is set to Mountain Standard Time. Remember that the radio does not change for daylight saving time on its own.

`config.toml` is ignored by git and holds no secrets. The other settings have defaults and are described in `config.example.toml`.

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
3. Give your computer credentials for that user. Either run `aws configure` with an access key for the IAM user, or sign in with an SSO profile (`aws configure sso`).
4. In `config.toml`, set `aws_profile` (uncomment it) to the profile name and `aws_region` to the region you want, for example `us-east-1`.

Never commit access keys. `config.toml` and any key files are git-ignored.

The tool creates no AWS resources. It does not use S3 or any other service.

### AWS Cost

Streaming Transcribe costs about $0.01 per minute of audio at the time of writing. New AWS accounts get a free tier of 60 minutes per month for the first 12 months. Check the current prices at https://aws.amazon.com/transcribe/pricing/.

Before it sends any audio, the tool shows the number of clips, the total minutes, and the estimated cost, and asks you to confirm.

## QRZ Key

Find your logbook API key in QRZ: Logbook, Settings, QRZ Logbook API section.

On macOS, store it in the Keychain. The command prompts for the key, so it stays out of your shell history:

```
security add-generic-password -s callsign-reader-qrz -a YOURCALL -w
```

Use your own callsign (the first entry in `own_calls`) in place of `YOURCALL`.

On other systems, set the environment variable instead:

```
export QRZ_API_KEY=...
```

The key is read only when a real upload can happen.

## How To Use

Put your files in the project folders:

- `Recordings/Voice`: the radio's WAV recordings.
- `Recordings/VoiceTx`: your own transmissions, if your radio saves them.
- `QRZ_Logs`: the radio's CSV logs.

Open a terminal in the project folder. In Kiro, open the project folder and use its built-in terminal. Any other terminal works too.

Run in three steps:

```
./run.sh --dry-run --no-transcribe
./run.sh --dry-run
./run.sh
```

1. The first run checks that your files and settings load. It sends nothing to AWS or QRZ.
2. The second run adds the Transcribe step and the callsign lookups, still without uploading to QRZ.
3. The third run is the real one. You review each recording and choose `add`, `edit`, `skip`, or `quit`.

`run.sh` uses the project's `.venv` and `config.toml`, and stops with a message if either is missing.

The tool asks before it sends audio to Amazon Transcribe, and again before it looks up callsigns on callook.info.

### Options

- `--config PATH`: use this config file instead of `config.toml` in the project folder.
- `--dry-run`: review everything but send nothing to QRZ and delete nothing.
- `--reprocess`: include recordings that an earlier run already added.
- `--include-unconfirmed`: also list recordings with no TX row in the log, marked "not confirmed".
- `--no-transcribe`: skip Amazon Transcribe. Only contacts with a callsign in the log are found, and no audio leaves your computer.
- `--cleanup`: after the results file is written, offer to delete processed files (see below).

### Results File

After a real run, the tool writes `results/callsigns_<timestamp>.csv`. It has one row for every reviewed recording, with the recording name, UTC time, frequency, mode, chosen callsign, and outcome.

### Cleanup

`--cleanup` lists what it would delete and asks before deleting anything. It never runs with `--dry-run`, and it is skipped if you quit the review early.

It deletes:

- Recordings whose outcome is final (added, skipped by you, or excluded), along with their duplicate copies.
- The VoiceTx clips and the log files, only when every recording in the run is final.

It keeps:

- Recordings that are not final.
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

## Tests

```
.venv/bin/python -m pytest
```

See `SPEC.md` and `.kiro/specs/callsign-reader/` for the full specification.

## License

GNU General Public License v3.0. See [LICENSE](LICENSE).
