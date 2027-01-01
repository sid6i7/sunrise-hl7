# Sunrise Hospital: HL7 integration

This app takes HL7 v2 messages from a hospital's system (its HIS), checks them, and shows the orders on a radiology
worklist. When a radiologist makes a report final, it creates the HL7 report for the hospital. Adding a hospital
means adding one config file.

It uses Python ([FastAPI](https://fastapi.tiangolo.com/)), [PostgreSQL](https://www.postgresql.org/docs/16/),
[React](https://react.dev/learn) and [TypeScript](https://www.typescriptlang.org/docs/).

## Table of contents

1. [Run it](#run-it)
   - [Show the demo again](#show-the-demo-again)
2. [Add a hospital](#add-a-hospital)
3. [Problems in the sample data](#problems-in-the-sample-data)
4. [How I used AI tools](#how-i-used-ai-tools)
5. [What I would build next](#what-i-would-build-next)
   - [Making it faster](#making-it-faster)
6. [Where things are](#where-things-are)

The go-live note for Sunrise's IT team is in [GO-LIVE.md](GO-LIVE.md).

![The worklist, with one possible duplicate patient and one order that needs mapping](docs/images/worklist.png)

## Run it

You only need Docker ([how to install it](https://docs.docker.com/get-docker/)). It sets up everything else.

1. **Turn on the AI suggestions.** Copy the settings file, then add a Gemini API key to `backend/.env`
   ([how to get one](https://aistudio.google.com/docs/api-key)):
   ```
   cp backend/.env.example backend/.env
   ```
   You can skip this. Everything else works without a key, and staff pick the procedure from a list. To add a key later,
   run step 2 again.
2. **Start the app:**
   ```
   docker compose up --build -d
   ```
3. **Open http://localhost:5173**, then send the six Sunrise messages from the assignment:
   ```
   docker compose exec backend python send_samples.py
   ```

The last command says what each message is and waits for Enter before it sends it. Add `--all` to send them without waiting. You will
see one reply per message: `AA` is accepted, `AE` is rejected with the reasons. The worklist then shows
Imran Shaikh's order. Lakshmi Rao's order is under **Cancelled**. Everything received is in the **Message log**.

- **Send one message yourself:** `curl --data-binary @samples/1.hl7 http://localhost:8000/hl7`
- **Search the server log:** `docker compose logs backend | grep SUN000106`. It has one line per message and no patient
  details.
- **Run the tests:** `docker compose exec backend pytest`

### Show the demo again

The app recognises messages it already has, so start from an empty database:

```
docker compose down -v
rm -f backend/hospitals/approved/sunrise.json
docker compose up -d
docker compose exec backend python send_samples.py
```

The second line forgets the procedure codes approved on screen, so message 4 needs mapping again.

## Add a hospital

1. Save the hospital's sample messages in the `samples` folder, for example as `lakeview.txt`.
2. Create the config file:
   ```
   docker compose exec backend python new_hospital.py "Lakeview Diagnostics" ../samples/lakeview.txt
   ```
   This fills in the sender and the date formats, and lists what a person must decide.
3. Fill in the blanks in the new file in `backend/hospitals/`. It works as soon as you save it.
4. See how the app would read the messages, without sending them:
   `docker compose exec backend python check_hospital.py ../samples/lakeview.txt`
5. Send the messages: `docker compose exec backend python send_samples.py ../samples/lakeview.txt`

**With [Claude Code](https://code.claude.com/docs/en/quickstart):** `/onboard "Lakeview Diagnostics" samples/lakeview.txt` does these steps with you. It reads the messages,
fills in what they prove, and asks about the rest. Use it only with sample messages that have no real patient details.

If a mistake in the config caused rejections, fix it, then use **Try all again** in the message log under **To fix**.

[sunrise.json](backend/hospitals/sunrise.json) is a finished example. `samples/practice` has five invented hospitals to
try this on.

## Problems in the sample data

| Message | Problem | What the app does |
|---|---|---|
| 3 | Laxmi Rao has the same birth date and phone as Lakshmi Rao in message 1, but a different patient ID | Accepts it and marks both as a possible duplicate. It never merges patients |
| 4 | The procedure code `USGWA` is not in Sunrise's code list | Accepts the order and marks it "Needs mapping". The report cannot be final until a person picks the procedure |
| 4 | The patient, `SH-104590`, was never registered | Creates the patient from the order, and says so in the message log |
| 5 | The birth date `12-03-1990` could be 12 March or 3 December | Rejects it. A wrong birth date could mix up two patients |
| 5 | The patient's sex is missing | Gives both reasons in one reply, so the hospital can fix them together |
| 5 | The patient, `SH-104611`, was never registered either | Saves no patient or order until the message is corrected. Then it creates the patient from the order, as in message 4 |
| 6 | Cancels the order from message 2 | Marks the order Cancelled and keeps it on record. It can no longer be reported |
| 6 | The cancellation was sent at 11:15, but the scan was booked for 09:45, so it may already have happened | Cancels the order without a warning. We ask the hospital (Q13 in [docs/NOTES.md](docs/NOTES.md)) |
| All | The message numbers skip 104 and 107 | Shows each gap under **To fix** in the message log, because a message may have been lost. Staff can copy a note for the hospital and mark the gap as checked |

**Message 3: two patient IDs that may be one person**

<img src="docs/images/duplicate.png" width="720" alt="Two patient records side by side, with the same birth date, sex and phone">

**Message 5: rejected, with what the hospital needs to fix**

<img src="docs/images/rejected.png" width="720" alt="The two reasons the message was rejected, with a button to copy them for hospital IT">

Cases the samples do not include, such as the same message arriving twice or a cancellation arriving before its order,
are in [docs/NOTES.md](docs/NOTES.md). It also has every assumption, the open questions for Sunrise and the reason for each decision.

## How I used AI tools

**In the app:** Gemini suggests a standard procedure for a code the hospital's config does not have. It gets only the
code, name and type of scan, never patient details. It can answer "nothing fits". A person approves every match, and it is
then saved to that hospital's configuration. If the AI is slow or down, everything else keeps working.

**To build it:** Claude Code wrote most of the code. I worked through the design with it part by part, made the decisions
and questioned what it produced. These are places where I had to correct it:

- **Patient IDs.** It only accepted IDs with exactly six digits, because all the samples had six. I asked what happens to
  a longer or shorter ID. Real patients would have been turned away, so the rule is now `SH-` and any number of digits.
- **Error handling.** There was none for unexpected errors, so the hospital would have got a generic web page. Now
  it is told to send the message again, and the error is logged.
- **The missing order, 5522.** It said this was a scan. I asked how it knew. It did not: we only know that a number was
  skipped.
- **The worklist.** It split open and finished orders into two sections. One table with a filter does the same job and is
  easier to scan.

## What I would build next

1. **An MLLP listener.** Most hospital systems send HL7 over MLLP, not HTTP.
2. **A secure connection.** The app uses plain HTTP today. Real patient data needs HTTPS, and a check that a message really
   comes from that hospital.
3. **Sending reports to the hospital.** The app creates the report message but does not send it. It needs retries and an
   alert when the hospital does not confirm.
4. **Background jobs for AI models.** Reading a report or an image can take longer than a hospital will wait for a reply.
   The app would save the message, answer, and add a job. A separate worker would call the model, and a radiologist would
   approve the result. If the model is down, orders still arrive.
5. **Corrected reports.** A final report cannot be changed today.
6. **More message types**, starting with patient updates and merges, so confirmed duplicates can be resolved.
7. **An alert when a hospital goes quiet**, because no messages can mean a broken connection.
8. **Login and roles**, so every approval and report has a name on it.
9. **Hospital configs and approved codes in the database.** They are JSON files now, which is enough for one server and
   a few hospitals. Tables would show who changed what and when, and every server would read the same copy.
10. **Automated tests for the screens.** The backend has 266 tests. I checked the screens in a browser.
11. **A design pass on the screens**, starting with the order panel. The details need clearer grouping, and actions such as
   Undo need a better place. I would watch radiology staff use it first.

### Making it faster

The app is quick at this size. These would matter with more hospitals and months of messages, most useful first:

1. **Look for skipped message numbers only when a message arrives.** The log goes through every message number each time it
   refreshes.
2. **Load only open orders by default**, and fetch finished ones when someone asks for them.
3. **Check for duplicate patients when a patient is saved**, not each time the worklist refreshes.
4. **Keep hospital configs in memory** and reload a file only when it changes. Today every message reads them all. That
   takes about 0.1 ms with two hospitals.
5. **Reuse database connections.** Each request opens a new one.

## Where things are

| Path | What it holds |
|---|---|
| [backend/hl7.py](backend/hl7.py) | Reads an HL7 message |
| [backend/rules.py](backend/rules.py) | Decides if a message is accepted |
| [backend/intake.py](backend/intake.py), [records.py](backend/records.py) | Save the message, the patient and the order |
| [backend/missed.py](backend/missed.py) | Finds messages that never arrived |
| [backend/outgoing.py](backend/outgoing.py) | Writes our replies and reports |
| [backend/new_hospital.py](backend/new_hospital.py), [check_hospital.py](backend/check_hospital.py) | Start a new hospital's config, and check it before sending |
| [.claude/commands/onboard.md](.claude/commands/onboard.md) | The onboarding helper for Claude Code |
| [backend/hospitals](backend/hospitals) | One config file per hospital |
| [frontend/src](frontend/src) | The worklist and the message log |
| [docs/HL7.md](docs/HL7.md) | How to read an HL7 message |
| [docs/NOTES.md](docs/NOTES.md) | Assumptions, questions for Sunrise and the reason for each decision |
| [GO-LIVE.md](GO-LIVE.md) | The go-live note for Sunrise's IT team |
