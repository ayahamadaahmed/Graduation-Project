# Installing the online consultation, step by step (Windows PowerShell)

Fictional consultations and synthetic patients only. Each step can be undone on its own. `$B` is your Backend folder, the one that holds `app` and `Clinical Notes`.

```powershell
$B = "D:\path\to\Backend"        # your folder
cd <this package>
```

The order is a set of gates: `INTEGRATION_TEST_PLAN.md` says what each must show before the next one starts.

## 0. If you have an earlier delivery

Delete its `sql` folder and **run none of its migration scripts**. If you installed its packages, remove them first with the installer they came with:

```powershell
python <old package>\install.py --backend $B --package 02_backend --rollback
python <old package>\install.py --backend $B --package 01_speech --rollback
```

## 1. The database's security rules

`cn2_1` and `cn2_1b` are done. Nothing to run here.

## 2. Install the code (all flags stay off)

```powershell
python install.py --backend $B --package 01_speech            # check
python install.py --backend $B --package 01_speech --apply
python install.py --backend $B --package 02_backend
python install.py --backend $B --package 02_backend --apply
```

`app/main.py` and `app/security/route_registry.py` are patched line by line, so changes of the Voice Gateway session stay. If the installer says STOP, nothing was changed: send its message.

## 3. Test on this computer

```powershell
cd $B
python -m pytest tests\clinical_notes -q
cd "Clinical Notes"
python -m pytest tests\livekit\unit\test_stt_live_model_and_backup.py -q
python -m pytest -q --ignore=tests\sql --ignore=tests\livekit\integration --ignore=tests\livekit\runtime
cd ..
```

`tests\demo\test_graduation_demo.py::test_only_the_server_script_switches_the_demo_tier_on` already fails without this package.

## 3b. Which login does the Backend really use?

Read only. It connects exactly as the Backend does and asks the server as that login:

```powershell
cd $B
python -m app.clinical_notes.verify_permissions
```

Before the migration it says `NOT READY` (the rights do not exist yet). What matters now is its first line, the **database user**:

- `dbo`, or "is an administrator": the Backend uses a trusted connection or an administrator. DENY does not bind such a login, so the clinical routes refuse it. Give the Backend a SQL login of its own first (`DB_TRUSTED_CONNECTION=false`, `DB_USER`, `DB_PASSWORD`). Your database already has a user made for that: `medmind_integration_api`, with the role `medmind_api_role`.
- `medmind_app_local`: `cn2_1b` could not act as this user, which usually means that it has no login on this server any more (an orphaned user). It is also in `db_datawriter`, far more than this feature needs.

## 4. SQL Server, on databases of their own

**4a. Generated database.** The tests **erase** it and refuse any name that does not end in `_CN_Test`. It gets your 21 tables, rules, indexes, and your own security functions, views and triggers word for word. The Backend and the Clinical Agent connect as two users that hold only their role.

```powershell
sqlcmd -S localhost -E -C -Q "CREATE DATABASE MedMind_CN_Test"
$env:MEDMIND_CN_TEST_SQL_URL = "mssql+pyodbc://@localhost/MedMind_CN_Test?driver=ODBC+Driver+18+for+SQL+Server&trusted_connection=yes&TrustServerCertificate=yes"
python -m pytest tests\clinical_notes -q -rs
Remove-Item Env:\MEDMIND_CN_TEST_SQL_URL
```

**4b. Restored copy.** The real records too. Make the backup of step 5 first, look up the two logical file names, and restore it under another name:

```powershell
sqlcmd -S localhost -E -C -Q "RESTORE FILELISTONLY FROM DISK = N'D:\backup\MedMind_1213_Integration_before_cn2.bak'" -W -s "|"
sqlcmd -S localhost -E -C -b -Q "RESTORE DATABASE MedMind_1213_CN_Test FROM DISK = N'D:\backup\MedMind_1213_Integration_before_cn2.bak' WITH MOVE N'<data name>' TO N'D:\backup\cn_test.mdf', MOVE N'<log name>' TO N'D:\backup\cn_test.ldf', CHECKSUM"
$env:MEDMIND_CN_RESTORED_SQL_URL = "mssql+pyodbc://@localhost/MedMind_1213_CN_Test?driver=ODBC+Driver+18+for+SQL+Server&trusted_connection=yes&TrustServerCertificate=yes"
python -m pytest tests\clinical_notes\test_11_restored_copy.py -v -rs
Remove-Item Env:\MEDMIND_CN_RESTORED_SQL_URL
```

It adds care relationships and a fictional consultation **to the copy only**. Restore again for a fresh run, and drop the copy when you are done: `DROP DATABASE MedMind_1213_CN_Test`.

**Do step 5 only when both pass.** This is the first real run of the migration: it was written without a SQL Server.

## 5. The change to the database

Stop the Backend. Back up, change, verify:

```powershell
sqlcmd -S localhost -E -C -b -v BackupFile="D:\backup\MedMind_1213_Integration_before_cn2.bak" -i sql\cn2_0_BACKUP.sql
sqlcmd -S localhost -d MedMind_1213_Integration -E -C -I -b -i sql\cn2_2_EXECUTE.sql
sqlcmd -S localhost -d MedMind_1213_Integration -E -C -I -W -s "|" -i sql\cn2_3_VERIFY_READONLY.sql
```

Every verdict must be `OK`, and the row counts must equal section J of the preflight.

Then the logins, its own approval. `ApiUser` is the user step 3b named; the agent's login is new. The password is typed, never written into a command or a file (letters, digits, `-` and `_`, at least 16):

```powershell
$env:AgentPassword = Read-Host "Password for the Clinical Agent login"
sqlcmd -S localhost -d MedMind_1213_Integration -E -C -I -b -v ApiUser="<user of step 3b>" AgentLogin="medmind_clinical_agent" -i sql\cn2_2b_PRINCIPALS.sql
Remove-Item Env:\AgentPassword
```

Put `CLINICAL_AGENT_DB_USER=medmind_clinical_agent` and `CLINICAL_AGENT_DB_PASSWORD=…` into the Backend's `.env` (SQL Server must allow SQL logins), then ask both real identities again:

```powershell
cd $B
python -m app.clinical_notes.verify_permissions        # must end with: everything OK
```

`cn2_2c_OPTIONAL_visits.sql` lets the application record the telehealth visit in `ehr_encounters`. It is a separate decision.

## 6. Turn it on, one flag at a time (`.env`, then restart)

| Flag | Opens |
|---|---|
| `CLINICAL_NOTES_ENABLED=true` | the identity chain (needs `TENANT_HEADER_POLICY=enforce` and `APP_ENV` development or test) |
| `CONSULTATION_SESSIONS_ENABLED=true` | the doctor's session routes |
| `CONSULTATION_ROOM_ENABLED=true` | room tokens, consent, transcript, patient portal (needs `LIVEKIT_*`) |
| `CONSULTATION_AGENT_ENABLED=true` | the notes agent; any number of workers |
| `CLINICAL_NOTES_WORKFLOW_ENABLED=true` | SOAP drafts and review |
| `CLINICAL_NOTES_APPROVAL_ENABLED=true` | approval, and approved notes in the EHR |

The five agents open with `CLINICAL_NOTES_APPROVAL_ENABLED`. Coding suggestions also need a code list your clinic may use (CSV, `code,description[,description_ar]`): `CLINICAL_NOTES_CODING_REFERENCE=<file>`, `CLINICAL_NOTES_CODING_SYSTEM`, `CLINICAL_NOTES_CODING_EDITION`.

Speech and model settings (process environment; keys never go into a chat or a file you share):

| Setting | Value |
|---|---|
| `MEDMIND_STT` | `elevenlabs` |
| `MEDMIND_ELEVENLABS_MODEL` | leave empty: `scribe_v2_medical` |
| `MEDMIND_STT_BACKUP` | `deepgram` |
| `MEDMIND_STT_ALLOW_EXTERNAL` | `yes` |
| `ELEVENLABS_API_KEY`, `ELEVENLABS_DEMO_AUTHORIZED=yes` | the primary and its authorisation for fictional audio |
| `CLINICAL_NOTES_DEEPGRAM_API_KEY`, `CLINICAL_NOTES_DEEPGRAM_DEMO_AUTHORIZED=yes` | the backup and its own authorisation |
| `CLINICAL_NOTES_ALLOW_CLOUD_LLM=true`, `CLINICAL_NOTES_GROQ_API_KEY`, `CLINICAL_NOTES_QWEN_MODEL`, `CLINICAL_NOTES_OPENAI_API_KEY`, `CLINICAL_NOTES_GPT_MODEL`, `CLINICAL_NOTES_LLM_FALLBACK_ENABLED=true` | Qwen first, GPT as the fallback |

## 6b. Who may see which patient

The database shows a doctor a patient's consultation records only while an active row in `clinical_notes.care_relationship` says so. That table is empty, and the migration leaves it empty: **the four existing notes stay closed to everyone.**

| When | What happens |
|---|---|
| A doctor opens the consultation of their own confirmed online appointment (yesterday to tomorrow), and the patient has no earlier records here | the relationship opens by itself |
| The patient has records of another doctor, or records from before relationships existed, or the relationship was ended | `409 CARE_RELATIONSHIP_APPROVAL_REQUIRED`; a Provider Admin decides with `POST /admin/care-relationships/approve` |
| 30 days after the appointment | it runs out. The doctor's own approved notes close too, until the next appointment |
| The doctor or a Provider Admin ends it | access stops at the next request, and does not come back without an approval |

A relationship opens **all** consultation records of that patient at that provider: that is how the existing policy works. Every decision is a row in `accounts.account_audit_logs` (`care_relationship.*`).

## 7. The acceptance consultation with real services

Two people play a fictional doctor and a synthetic patient, on two devices with headphones.

1. Real LiveKit first, alone: `cd "Clinical Notes"; $env:MEDMIND_LIVEKIT_SERVER_EXE = "<livekit-server.exe>"; python -m pytest tests\livekit\runtime tests\livekit\integration -q`.
2. Book a confirmed **online** appointment for now. Doctor page: `/consultation-ui/doctor`. Patient page: `/consultation-ui/patient#c=<consultation_id>&t=<patient account token>`. Do not use the older `s=`/`p=` link outside your own computer: it puts a service credential into a browser.
3. Speak a script with: a medicine and dose in Egyptian Arabic, a drug allergy, a "no", one-word answers, an interruption, both talking at once. **Say the plan last and end the call right after it**: it must be in the transcript.
4. During the call: drop the patient's connection and rejoin; withdraw consent, speak, consent again (the words in between must be missing); restart the Backend (the transcript continues and says `agent_restarted`).
5. Once, use a wrong ElevenLabs key: the transcript continues and says `stt_backup_used`.
6. Draft, edit, approve, **restart the Backend**, then read `GET /staff/patients/{patient_id}/clinical-notes`.
7. Write down: end of a sentence → line in the transcript (expected 15 to 50 s with the default `CONSULTATION_STT_ROTATE_AFTER_S=15`), End → `closed`, `/start` → draft.

## 8. Retire the synthetic runtime

Only after step 7 passed:

```powershell
python install.py --backend $B --package 03_retire_synthetic --apply
```

The scripts that build or serve the synthetic database then refuse to start. They stay as test fixtures: `$env:MEDSCRIBE_TEST_FIXTURES = "1"` for that window only. `serve_clinical_ai.py --store memory` (no database) still works.

## Undo

| What | How |
|---|---|
| Stop everything now | set `CONSULTATION_AGENT_ENABLED=false` (or any flag) and restart |
| The code | `python install.py --backend $B --package 02_backend --rollback`; the same for `01_speech` and `03_retire_synthetic` |
| The database change | `sql\cn2_9_ROLLBACK.sql`. The security policy stays on throughout. It refuses once the new tables hold clinical history, or join grants or transcript edits were added: then leave them. The earlier code does not read them |
| Everything, to the minute of the backup | the `RESTORE` command in `sql\cn2_0_BACKUP.sql`. It **loses every change since the backup**, bookings included |
