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
3. The third run is the real one. You review each recording and choose `add`, `edit`, `skip`, or `quit`.

The launchers use the project's `.venv` and `config.toml`, and stop with a message if either is missing. If `./run.sh` reports permission denied, run `chmod +x run.sh` once.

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
