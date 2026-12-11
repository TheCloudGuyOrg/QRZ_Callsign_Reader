# Requirements Document

## Introduction

CallSign Reader is a command-line tool for a ham radio operator. It reads WAV recordings made by the operator's radio, finds the other station's callsign, matches each recording to the radio's contact log, looks the callsign up, and, after explicit confirmation, adds the contact to the operator's QRZ logbook.

This spec covers the first build stage: the command-line tool for voice (FM and D-STAR) recordings. The local web page, CW (Morse) decoding, and AWS multi-user hosting are out of scope and will get their own specs. The tool adds only stations the operator personally talked to. A contact counts as such when the radio log shows an operator transmission (a TX row) on the same frequency near the recording. The `VoiceTx` folder holds the operator's own transmissions (7 unique clips of 5 to 16 seconds in the sample set, with no timestamp in the file name). Those clips are used to read callsigns the operator said aloud.

Sample data observed in the workspace:

- Recordings are mono 16-bit PCM WAV files at 8 kHz, named `YYYYMMDD_HHMMSS` plus a `B` suffix, grouped in day folders. Many files have duplicate copies named with a ` 2`, ` 3` or ` 4` suffix.
- Contact logs are CSV files with two column layouts. Layout A has `Type,TX/RX,Date,Frequency,Mode,...,RPT Call Sign,TX Call Sign,RX Call Sign`. Layout B has `Type,Frequency,Mode,Caller,/,Called,Rx RPT1,...,Received date`. Dates use `MM/DD/YYYY HH:MM:SS`.
- Only D-STAR (mode DV) rows can contain the other station's callsign. FM rows contain none.

## Glossary

- **CallSign_Reader**: The command-line tool described by this document.
- **Recording**: A WAV file captured by the radio for one contact or transmission.
- **Recording_Scanner**: The component that finds Recordings and removes duplicate copies.
- **Duplicate_Copy**: A file whose name ends in a space and a number before the extension (for example `name 2.wav`) and whose content is identical to the original file.
- **Contact_Log**: A CSV file exported from the radio, in Layout A or Layout B.
- **Log_Parser**: The component that reads Contact_Log files and converts both layouts to one common row format.
- **Log_Row**: One normalized row holding timestamp, frequency, mode, direction, repeater callsign, and any station callsigns.
- **Direction**: Whether a Log_Row records a transmission by the operator (TX), a reception (RX), or is unknown. Layout A gives TX or RX. Layout B rows are unknown.
- **VoiceTx_Recording**: A WAV file of the operator's own transmission, found in the VoiceTx folder.
- **Eligible_Recording**: A Recording for which the log holds at least one Log_Row with Direction TX on the same frequency within the Match_Window of the Recording start.
- **Matcher**: The component that pairs a Recording with a Log_Row by time.
- **Match_Window**: The maximum time difference between a Recording start and a Log_Row for them to match. The default is 2 minutes.
- **Transcriber**: The component that sends audio to Amazon Transcribe and returns text with confidence scores.
- **Callsign_Parser**: The component that turns a transcript into callsign candidates.
- **Candidate**: A string that fits the callsign pattern, with its source (log, transcript, voicetx, or manual) and a confidence value.
- **Callsign_Pattern**: A 1 or 2 character prefix, one digit, then 1 to 4 letters.
- **Ignore_List**: The set of callsigns to drop from results: the operator's own callsigns and the repeater callsign for the matched Log_Row.
- **Lookup_Service**: The component that checks a Candidate against a callsign database and returns license status, name, location, and email where published.
- **Review_Session**: The interactive step where the operator sees each result and chooses to add, edit, skip, or reject it.
- **Contact_Session**: A group of Eligible_Recordings on one frequency whose start times are close together, treated as one contact.
- **ADIF_Record**: The QSO record in ADIF format that would be sent to QRZ.
- **QRZ_Client**: The component that uploads an ADIF_Record to the QRZ logbook.
- **Config**: The settings file and environment variables that hold own callsigns, time zone offset, paths, and region.
- **Dry_Run**: A mode in which no data is sent to QRZ.

## Requirements

### Requirement 1: Find recordings and ignore duplicates

**User Story:** As an operator, I want the tool to find my recordings and skip duplicate copies, so that each contact is processed once.

#### Acceptance Criteria

1. WHEN the operator gives a folder path, THE Recording_Scanner SHALL find every `.wav` file under that folder, including day subfolders.
2. WHEN a file is a Duplicate_Copy of another file in the same folder, THE Recording_Scanner SHALL exclude the Duplicate_Copy from processing.
3. THE Recording_Scanner SHALL decide that a file is a Duplicate_Copy only when its name matches the copy-suffix pattern and its content hash equals that of the original.
4. IF a file has a copy-suffix name but its content differs from the original, THEN THE Recording_Scanner SHALL treat it as a separate Recording and report the name conflict.
5. THE Recording_Scanner SHALL report the number of Recordings found and the number of Duplicate_Copies skipped.

### Requirement 2: Read recording timestamps and format

**User Story:** As an operator, I want each recording's start time worked out automatically, so that it can be matched to the log.

#### Acceptance Criteria

1. THE Recording_Scanner SHALL read the start time of a Recording from its file name in the form `YYYYMMDD_HHMMSS`.
2. IF a file name does not contain a valid timestamp, THEN THE Recording_Scanner SHALL use the file modified time minus the Recording length, and mark the timestamp as estimated.
3. THE Recording_Scanner SHALL read the Recording length from the WAV header.
4. IF a WAV file is not 16-bit PCM, THEN THE Recording_Scanner SHALL report the file as unsupported and continue with the next file.
5. WHERE the Config sets a radio clock time zone offset, THE CallSign_Reader SHALL convert every Recording and Log_Row time to UTC using that offset.
6. IF the Config has no radio clock time zone offset, THEN THE CallSign_Reader SHALL stop before any QRZ upload and ask the operator to set it.

### Requirement 3: Parse contact logs

**User Story:** As an operator, I want both CSV layouts read into one format, so that matching does not depend on which radio export I used.

#### Acceptance Criteria

1. WHEN the operator gives a folder of Contact_Logs, THE Log_Parser SHALL read every `.csv` file in it.
2. THE Log_Parser SHALL detect Layout A or Layout B from the header row.
3. THE Log_Parser SHALL convert each row of either layout into a Log_Row with timestamp, frequency, mode, repeater callsign, and station callsigns.
4. THE Log_Parser SHALL parse dates in the form `MM/DD/YYYY HH:MM:SS`.
5. IF a CSV header matches neither layout, THEN THE Log_Parser SHALL report the file name and skip it.
6. IF a row has an unparseable date or frequency, THEN THE Log_Parser SHALL skip the row and report its file name and line number.
7. THE Log_Parser SHALL ignore Contact_Log files that are identical copies of another Contact_Log.
8. THE Log_Parser SHALL trim whitespace and stray single-character fragments from callsign fields before storing them.
9. WHEN a Log_Row mode is DV, THE Log_Parser SHALL keep any callsign found in the station callsign fields.
10. THE Log_Parser SHALL set the Direction of each Log_Row from the TX/RX column of Layout A, and to unknown for every Layout B row.

### Requirement 4: Match recordings to log rows

**User Story:** As an operator, I want each recording paired with the right log entry, so that frequency, mode, and time come from the radio.

#### Acceptance Criteria

1. WHEN a Recording has been read, THE Matcher SHALL select the Log_Row with the smallest time difference from the Recording start, within the Match_Window.
2. WHERE the Config sets a Match_Window, THE Matcher SHALL use that value instead of the default.
3. IF two or more Log_Rows are within 10 seconds of each other in difference from the Recording start, THEN THE Matcher SHALL treat them as one contact when they all have the same frequency and mode, and SHALL present them to the operator for choice only when they differ in frequency or mode.
4. IF no Log_Row is within the Match_Window, THEN THE Matcher SHALL ask the operator for frequency and mode.
5. THE Matcher SHALL take frequency, mode, and exact time from the chosen Log_Row.

### Requirement 5: Get callsigns from the log for D-STAR contacts

**User Story:** As an operator, I want D-STAR contacts to use the callsign already in the log, so that no transcription is needed for them.

#### Acceptance Criteria

1. WHEN the matched Log_Row mode is DV and a station callsign is present, THE CallSign_Reader SHALL create a Candidate from the log with the source set to log.
2. WHILE a Candidate has the source log, THE CallSign_Reader SHALL skip the Transcriber for that Recording.
3. WHERE the operator enables log confirmation, THE CallSign_Reader SHALL also run the Transcriber and report whether the transcript agrees with the log Candidate.
4. IF the matched Log_Row mode is DV and no station callsign is present, THEN THE CallSign_Reader SHALL treat the Recording as a voice Recording and run the Transcriber.

### Requirement 6: Transcribe voice recordings

**User Story:** As an operator, I want spoken callsigns turned into text, so that FM contacts can be identified.

#### Acceptance Criteria

1. WHEN a Recording needs transcription, THE Transcriber SHALL send the audio to Amazon Transcribe with language `en-US`.
2. THE Transcriber SHALL convert audio to mono 16-bit PCM before sending it.
3. THE Transcriber SHALL request alternative transcriptions with confidence scores.
4. WHERE a custom vocabulary is configured, THE Transcriber SHALL use it for letter names and callsign spellings.
5. WHEN a run starts, THE Transcriber SHALL transcribe every Recording that needs transcription before the Review_Session begins.
6. IF Amazon Transcribe returns an error, THEN THE Transcriber SHALL report the error with the Recording name and continue with the next Recording.
7. WHEN a run is ready to transcribe, THE CallSign_Reader SHALL show the number of Recordings, the total audio minutes, and the estimated cost, and SHALL ask the operator for confirmation before sending any audio to Amazon Transcribe.
8. THE Transcriber SHALL transcribe up to the configured number of Recordings at the same time.

### Requirement 7: Extract callsign candidates from transcripts

**User Story:** As an operator, I want callsigns pulled out of spoken text, so that phonetic and plain letters both work.

#### Acceptance Criteria

1. THE Callsign_Parser SHALL convert NATO phonetic words to their letters (for example "kilo" to K).
2. THE Callsign_Parser SHALL convert number words to digits, including "niner" to 9 and "zero" to 0.
3. THE Callsign_Parser SHALL accept spelled letters (for example "n 0 c a l l") and joined forms (for example "n0call").
4. WHEN a word is not a letter, digit, or phonetic word, THE Callsign_Parser SHALL end the current run of characters.
5. THE Callsign_Parser SHALL return every run that fits the Callsign_Pattern, in the order spoken.
6. THE Callsign_Parser SHALL keep a Candidate from every alternative transcription that fits the Callsign_Pattern.
7. THE Callsign_Parser SHALL operate without the AWS SDK.

### Requirement 8: Filter candidates

**User Story:** As an operator, I want my own call and the repeater's call removed, so that only the other station remains.

#### Acceptance Criteria

1. THE CallSign_Reader SHALL include the configured own callsigns in the Ignore_List.
2. WHERE the Config lists additional own callsigns, THE CallSign_Reader SHALL add them to the Ignore_List.
3. WHEN a Log_Row has a repeater callsign, THE CallSign_Reader SHALL add it to the Ignore_List for that Recording.
4. WHERE a channel list file is configured, THE CallSign_Reader SHALL use it to find the repeater callsign for the Log_Row frequency.
5. THE CallSign_Reader SHALL compare callsigns without regard to case, spaces, or a trailing suffix such as `/P`.
6. WHEN a Candidate is on the Ignore_List, THE CallSign_Reader SHALL remove it from the results.

### Requirement 9: Validate candidates by lookup

**User Story:** As an operator, I want candidates checked against a license database, so that misheard calls are caught.

#### Acceptance Criteria

1. WHEN Candidates remain after filtering, THE Lookup_Service SHALL check each one against a free callsign database first.
2. THE Lookup_Service SHALL mark each Candidate as licensed, not found, or unknown.
3. WHEN a Candidate is licensed, THE Lookup_Service SHALL return name and location.
4. WHERE the operator has configured QRZ credentials, THE Lookup_Service SHALL also return email and other published details from QRZ for licensed Candidates.
5. IF the lookup source cannot be reached, THEN THE Lookup_Service SHALL mark the Candidate as unknown and report the reason.
6. THE CallSign_Reader SHALL rank licensed Candidates above not found Candidates.
7. IF two or more licensed Candidates remain, THEN THE CallSign_Reader SHALL show all of them and not choose one.
8. IF no licensed Candidate remains, THEN THE CallSign_Reader SHALL flag the Recording for manual entry.

### Requirement 10: Review and confirm

**User Story:** As an operator, I want to approve each contact before anything is logged, so that errors do not reach my real logbook.

#### Acceptance Criteria

1. WHEN results are ready for a Recording, THE Review_Session SHALL show the Recording name, time in radio local time and in UTC, frequency, mode, Candidates with licensed status, and lookup details.
2. THE Review_Session SHALL show the exact ADIF_Record that would be sent.
3. THE Review_Session SHALL offer the choices add, edit, skip, and quit.
4. WHEN the operator chooses edit, THE Review_Session SHALL accept a manually typed callsign, frequency, mode, or time and rebuild the ADIF_Record.
5. WHERE the operator has chosen Dry_Run, THE CallSign_Reader SHALL not send any data to QRZ.
6. THE CallSign_Reader SHALL send an ADIF_Record only after the operator chooses add for that record.
7. THE Review_Session SHALL highlight Recordings flagged for manual entry or with an estimated timestamp.

### Requirement 11: Add contacts to the QRZ logbook

**User Story:** As an operator, I want confirmed contacts added to QRZ, so that I do not type them by hand.

#### Acceptance Criteria

1. WHEN the operator chooses add, THE QRZ_Client SHALL upload the ADIF_Record to the QRZ logbook using the logbook API key.
2. THE QRZ_Client SHALL include callsign, UTC date and time, frequency or band, and mode in every ADIF_Record.
3. IF a required ADIF field is missing, THEN THE QRZ_Client SHALL refuse the upload and report the missing field.
4. IF the QRZ response reports an error, THEN THE QRZ_Client SHALL show the error text and keep the Recording unlogged.
5. THE QRZ_Client SHALL read the logbook API key from an environment variable or the macOS Keychain.
6. THE CallSign_Reader SHALL not write the logbook API key or QRZ password to source files, logs, or console output.
7. IF an ADIF_Record for the same callsign, UTC time, and frequency was already uploaded in this or an earlier run, THEN THE QRZ_Client SHALL warn the operator before uploading again.

### Requirement 12: Run history and reporting

**User Story:** As an operator, I want a record of what happened, so that I can resume and avoid logging twice.

#### Acceptance Criteria

1. THE CallSign_Reader SHALL store a local run history of each Recording with its result: added, skipped, flagged, or failed.
2. WHEN a Recording was marked added in an earlier run, THE CallSign_Reader SHALL skip it unless the operator asks to reprocess it.
3. WHEN a run ends, THE CallSign_Reader SHALL print counts of Recordings added, skipped, flagged, and failed.
4. THE CallSign_Reader SHALL not send any audio or lookup data to a third party before the operator confirms the Config for that run.

### Requirement 13: Configuration

**User Story:** As an operator, I want settings in one place, so that I set them once.

#### Acceptance Criteria

1. THE Config SHALL hold own callsigns, radio clock time zone offset, Match_Window, recording, VoiceTx, and log folder paths, transcription concurrency, AWS profile, and AWS region.
2. THE CallSign_Reader SHALL use `us-east-1` as the AWS region when the Config does not set one.
3. IF a required Config value is missing or invalid, THEN THE CallSign_Reader SHALL name the value and stop before processing.
4. THE CallSign_Reader SHALL not create any AWS resource.

### Requirement 14: Log only contacts the operator took part in

**User Story:** As an operator, I want only stations I personally talked to added to QRZ, so that my logbook does not list stations I only heard.

#### Acceptance Criteria

1. THE CallSign_Reader SHALL treat a Recording as an Eligible_Recording only when at least one Log_Row with Direction TX on the same frequency lies within the Match_Window of the Recording start.
2. WHEN a Recording is not an Eligible_Recording, THE CallSign_Reader SHALL not transcribe it and SHALL not offer it for upload.
3. THE CallSign_Reader SHALL report the number of Recordings excluded because no operator transmission was found.
4. IF a Log_Row has Direction unknown, THEN THE CallSign_Reader SHALL not count it as an operator transmission.
5. WHERE the operator enables the include-unconfirmed option, THE Review_Session SHALL list Recordings that are not Eligible_Recordings, marked as not confirmed as talked to.

### Requirement 15: Read callsigns from the operator's own transmissions

**User Story:** As an operator, I want my own recorded transmissions read, so that callsigns I said aloud help identify the station I talked to.

#### Acceptance Criteria

1. WHEN the operator gives a VoiceTx folder, THE Recording_Scanner SHALL find its VoiceTx_Recordings and exclude Duplicate_Copies by the rules of Requirement 1.
2. THE Recording_Scanner SHALL determine the start time of a VoiceTx_Recording by the rules of Requirement 2, and mark it as estimated when it is taken from the file modified time.
3. WHEN a VoiceTx_Recording start is within the Match_Window of an Eligible_Recording start, THE CallSign_Reader SHALL associate the VoiceTx_Recording with that Eligible_Recording.
4. WHEN a VoiceTx_Recording is associated with an Eligible_Recording, THE Transcriber SHALL transcribe it and THE Callsign_Parser SHALL create Candidates with the source voicetx.
5. THE Review_Session SHALL show the source of each Candidate.
6. THE CallSign_Reader SHALL report the number of VoiceTx_Recordings that were not associated with any Eligible_Recording.

### Requirement 16: Working folders, results file, and cleanup

**User Story:** As an operator, I want to drop recordings and logs into the project folders, run the tool, and have processed files cleared out afterward, so that each run starts clean.

#### Acceptance Criteria

1. THE CallSign_Reader SHALL read Recordings from `Recordings/Voice`, VoiceTx_Recordings from `Recordings/VoiceTx`, and Contact_Logs from `QRZ_Logs`, all inside the project folder, unless the Config sets other paths.
2. WHEN a run that is not a Dry_Run ends, THE CallSign_Reader SHALL write a results file `results/callsigns_<timestamp>.csv` listing, for every reviewed Recording, the recording name, UTC time, frequency, mode, chosen callsign, and outcome.
3. WHERE the operator uses the cleanup option, THE CallSign_Reader SHALL list the files to delete with counts and ask for confirmation before deleting anything.
4. THE CallSign_Reader SHALL delete a Recording, and any Duplicate_Copy of it, only when its outcome is final: added, skipped by the operator, or excluded because no operator transmission was found.
5. THE CallSign_Reader SHALL keep Recordings that are flagged, failed, or unresolved, and SHALL delete Contact_Log files only when every Recording in the run reached a final outcome.
6. THE CallSign_Reader SHALL not delete any file during a Dry_Run, before the results file is written, or outside the configured folders.
7. WHEN the cleanup deletes a Recording, THE CallSign_Reader SHALL keep its content hash in the run history so the file is not processed again if it is copied back.

### Requirement 17: Shareable project without personal account data

**User Story:** As a developer sharing this project on GitHub, I want no personal account details in it, so that other operators can set up their own AWS and QRZ accounts and run it.

#### Acceptance Criteria

1. THE CallSign_Reader project SHALL contain no AWS account IDs, access keys, secret keys, session tokens, or AWS profile names in source files, tests, fixtures, examples, or documentation.
2. THE CallSign_Reader project SHALL contain no references to the owner's websites, hosting, or AWS infrastructure in files intended for publication.
3. THE CallSign_Reader SHALL obtain AWS credentials only from the standard AWS credential chain, and the QRZ logbook key only from an environment variable or the Keychain.
4. THE CallSign_Reader SHALL take the operator's callsign only from the Config, require at least one own callsign, and use the first one as the QRZ station callsign, the Keychain account name, and the user agent identifier.
5. THE project `.gitignore` SHALL exclude the contents of `Recordings` and `QRZ_Logs`, `results`, `config.toml`, `history.db`, `.venv`, and files that hold secrets, while keeping the empty folders in place.
6. THE test fixtures SHALL contain no latitude, longitude, or altitude values.
7. THE README SHALL explain how to create an AWS account and credentials with permission to use Amazon Transcribe streaming, how to store the QRZ logbook key, how to place logs and recordings in the folders, and how to run the tool from Kiro or a terminal.
8. THE README SHALL give setup, QRZ key storage, and run instructions for macOS, Linux, and Windows, and THE project SHALL provide a launcher script for each of these systems.

### Requirement 18: Review that works without scripted answers

**User Story:** As an operator running the tool by hand, I want one short review per contact instead of one prompt per recording, so that I can finish a run without scripting answers or reading hundreds of prompts.

#### Acceptance Criteria

1. THE CallSign_Reader SHALL group Eligible_Recordings on the same frequency whose start times are no more than the configured session gap apart (default 300 seconds) into one Contact_Session.
2. WHEN a Contact_Session has at least one Candidate, THE Review_Session SHALL show one review for the session, listing every Candidate from all its Recordings with its source, confidence, and lookup status, and SHALL let the operator choose a Candidate by number.
3. THE CallSign_Reader SHALL build one ADIF_Record per Contact_Session, using the start time of the session's first Recording, so one contact is not logged twice.
4. WHEN a Contact_Session has no Candidate, THE CallSign_Reader SHALL not prompt for it by default, SHALL count it, and SHALL write it to the results file with the outcome "no callsign found".
5. WHERE the operator uses the review-all option, THE Review_Session SHALL also show Contact_Sessions with no Candidate so a callsign can be typed in.
6. WHEN two Candidates in one Contact_Session are within one character of each other or one contains the other, THE Review_Session SHALL show a warning naming both and SHALL not pre-select either.
7. THE Review_Session SHALL pre-select a Candidate only when exactly one licensed Candidate remains and no other Candidate in the session is a near match of it.
8. WHEN the operator answers a match choice prompt with a blank line, THE CallSign_Reader SHALL use the log row nearest in time.
9. WHERE the operator uses the save-transcripts option, THE CallSign_Reader SHALL write the text and confidence of every transcript to `results/transcripts_<timestamp>.csv`.
10. WHEN the run ends, THE CallSign_Reader SHALL print the number of Contact_Sessions reviewed, added, skipped, and without a callsign, and SHALL say what the operator can do next.
11. IF input ends before the review is finished, THEN THE CallSign_Reader SHALL stop cleanly, record nothing as added for the unreviewed sessions, and say how many were left.
