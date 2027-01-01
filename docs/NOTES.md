# Assumptions, questions and decisions

Update this file whenever we guess something, learn an answer or make a choice.

## Assumptions

Things we treat as true but Sunrise has not confirmed.

| # | We assume | Why we think so | If we are wrong | Where to change it |
|---|---|---|---|---|
| A1 | A patient ID is `SH-` and then digits, of any length | The assignment confirms `SH-`. All six samples have 6 digits | We accept an ID with too few or too many digits | `mrn` in [sunrise.json](../backend/hospitals/sunrise.json) |
| A2 | Birth dates are always year, month, day (`19780412`) | Five of the six samples | We reject more messages than we should | `dates` in [sunrise.json](../backend/hospitals/sunrise.json) |
| A3 | Every Sunrise system uses the sender names `SUNRISE_HIS` and `SUNRISE` | All six samples | We refuse the message as an unknown sender | `senders` in [sunrise.json](../backend/hospitals/sunrise.json) |
| A4 | A message holds one patient, one order and one scan | All six samples | We reject a valid order with several scans | [rules.py](../backend/rules.py) |
| A5 | The time in `OBR-6` is when the scan is booked | HL7 calls it the requested time, so it may only be a request | The worklist shows the wrong scan time | `fields` in [config.py](../backend/config.py) |
| A6 | The order number in `ORC-2` is never reused within a hospital | It looks like a counter | Two orders could be mixed up | [records.py](../backend/records.py) |
| A7 | An order without a phone number means "not sent", not "delete the phone" | Message 2 has no phone, but message 1 did | We keep an old phone number | [records.py](../backend/records.py) |
| A8 | The same birth date and phone under two patient IDs may be one person | The assignment's own example | Twins sharing a parent's phone get flagged. We only flag, never merge | [views.py](../backend/views.py) |
| A9 | Message IDs go up by one | 101, 102, 103, 105, 106, 108 | We warn about messages that were never meant for us | `message_ids_in_sequence` in [sunrise.json](../backend/hospitals/sunrise.json) |
| A10 | Sunrise's system can show a long reply | We send every reason in full. HL7 2.3 allows 80 characters there, so ours can be too long | They see only the first reason. Our message log has them all | [outgoing.py](../backend/outgoing.py) |
| A11 | Sunrise's system sends a message again if we return an error or do not answer | Most hospital systems do | A message sent while our database is down is lost | Nothing to change in code. Agree it with Sunrise |
| A12 | Priority `S` is urgent, `A` is as soon as possible and `R` is routine | These are the usual HL7 codes. The samples use `S` and `R` | An urgent scan could sit too low. Codes we do not know show as Unknown, above Routine | `priorities` in the hospital config |
| A13 | Sunrise's system can show a report sent as one `OBX` line per line of text | A common way to send text reports in HL7 | The report shows badly or not at all on their side | [outgoing.py](../backend/outgoing.py) |

## Questions for Sunrise

| # | Question | Affects | Answer |
|---|---|---|---|
| Q1 | Is a patient ID always `SH-` and 6 digits? | A1 | |
| Q2 | Do message IDs go up by one for messages sent to us? If so, what were `SUN000104` and `SUN000107`? | A9 | |
| Q3 | Are order numbers shared with other departments, such as the lab? What was `ORD5522`? | A6, A9 | |
| Q4 | We got an order for `SH-104590` but no registration. Should we have received one? | Message 4 | |
| Q5 | Is `USGWA` an ultrasound of the whole abdomen? Which other codes are missing from the list you sent? | Message 4 | |
| Q6 | Can one order contain more than one scan? | A4 | |
| Q7 | Is the time in `OBR-6` the booked time or only the requested time? | A5 | |
| Q8 | Does any system or screen at Sunrise send dates in another format, as in message 5? | A2 | |
| Q9 | Does your system cut off long replies? | A10 | |
| Q10 | Does your system send a message again if we do not answer? How many times? | A11 | |
| Q11 | How does your system want a text report: one `OBX` line per line of text, or all in one? | A13 | |
| Q12 | For patient `SH-104611`, is the birth date `12-03-1990` 12 March or 3 December? Please correct it in your system and send the order again | Message 5 | |
| Q13 | Did the scan for `ORD5521` happen before it was cancelled? It was booked for 09:45 and cancelled at 11:15 | Message 6 | |

## Decisions made

| Decision | Reason |
|---|---|
| Python with FastAPI | We know Python best. FastAPI checks requests with Pydantic, as our configs do, and can wait on many slow calls at once, which AI models will need |
| Web functions are plain `def`, not `async def` | Our database calls wait. FastAPI runs each function in its own thread, so a slow AI answer does not hold up a hospital's message |
| No background jobs yet | Nothing takes long enough to need them. AI models that read reports or images will, so that is in the README's next steps |
| Our own parser | It is short, we can explain every line, and it refuses what it cannot read safely |
| One address for all hospitals. The sender is read from the message | The hospital has less to set up, and it still works if we add MLLP later |
| An unknown sender is never guessed | Reading a message with the wrong hospital's rules could mix up patients |
| The parser reads and the rules decide | A missing value may be fine at one hospital and a problem at another |
| Reject a message with two patients, orders or scans | Reading only the first would lose the others without anyone knowing |
| Dates must match the format exactly. Only a missing leading zero is fine, such as `12/4/1978` | `12-03-1990` could be March or December |
| Any number of digits in a patient ID until Sunrise answers Q1 | Our guess about length should not turn away a real patient |
| A skipped message ID shows under "To fix" and blocks nothing. Staff copy a note for the hospital and mark it as checked | We cannot know what the missing message was. Only the hospital can |
| "Mark as checked" can be undone | One wrong click could hide a lost message |
| The sample script waits for Enter before each message. There is no send button on screen | Sending messages is the hospital's side, so it does not belong in the radiology app |
| Accept an order with an unknown procedure code and mark it "needs mapping" | Rejecting it would hide a real patient because our code list is incomplete |
| Samples 1, 2, 3 and 6 are accepted, with a duplicate flag on 3. Sample 5 is rejected with both reasons | See the assumptions above |
| A cancellation only needs a valid patient ID and order number | Refusing one because the sex is missing could leave a cancelled scan on the worklist |
| The original message is saved before anything is checked | A message we cannot read, or a crash on our side, must not lose it |
| The same message sent twice is accepted again and changes nothing | Hospitals resend when our reply gets lost. The same ID with different content is rejected |
| A rejected message can be fixed and sent again under the same ID | The hospital is doing what we asked |
| A cancellation that arrives before its order is saved, and the order stays Cancelled | Otherwise a cancelled scan could go ahead. The log shows a note in case the number was wrong |
| A cancellation after the final report is rejected | It would hide a real medical result |
| A known patient ID with a different birth date is rejected | It may be another person. This also blocks genuine corrections, which then need a person |
| A new registration can change a patient's name. An order cannot | Registration is where the hospital keeps patient details. The log shows every difference |
| An order sent again with a new time or priority is changed straight away | See "Changing an order we already have" below |
| An order that names someone else than the patient we have under that ID is accepted, and marked "Check patient" | The ID may be wrong, but names are also spelled in many ways. Rejecting could delay a real scan |
| Two open orders for the same patient, scan and time are marked "Possible repeat" | Someone may have clicked twice. We only warn, because a repeat can be intended |
| A rejected message is also fixed by a later one about the same order and patient, even under a new message ID | Many systems give a corrected message a new ID, and "To fix" would never empty |
| Two quote marks (`""`) mean the field is empty | That is how HL7 writes it. We treat it as "not sent", as in A7 |
| The server log never has patient details | Logs are copied and shared more easily than the database. The row number leads to the message |
| An order number already cancelled or used for another scan is rejected | Silently changing it could bring back a cancelled scan or swap the procedure |
| A rejection lists every reason in full | Hospital IT can fix everything in one go |
| Accepted and rejected both return HTTP 200. Only a crash returns 500 | The HL7 reply says what happened. A 500 tells the hospital's system to send again |
| If a later line is broken, we still reply with the message ID from the header | The hospital can find the message we mean |
| Two of birth date, phone and name must match for a possible duplicate. First and last name may be swapped | Many orders arrive without a phone number, and a birth date can be mistyped. Similar spellings without a phone are not caught yet |
| Errors are caught where we know what to do. Everything else goes to one handler that logs it | Catching everything everywhere hides bugs, and could report "accepted" when nothing was saved |
| A rejected message can be tried again from the message log, one at a time or all together | After a config mistake, the hospital does not have to send everything again |
| Trying all again goes oldest first | A patient must be registered before their order |
| A message tried again keeps its first reply, with a note | The hospital was told it was rejected, and the log must show that |
| An old registration tried again never replaces a newer one | It would bring back old patient details |
| An accepted message cannot be tried again | It could undo later changes. A wrong phone position, for example, only affects new messages once fixed |
| The worklist and log refresh every 3 seconds | Simple, and fast enough for staff to see new orders arrive |
| The report sends back the hospital's own patient and order lines from the order | Its system can match them, and it works for any hospital with no extra config |
| A report cannot be final if the order is cancelled, already reported or needs mapping | The server checks this too, not only the screen |
| The radiologist confirms the patient before a report is final | It is the last chance to catch a mix-up |
| A final report cannot be changed | Corrections need their own message to the hospital. That is for later |
| The report does not name the radiologist | There is no login in this version |
| The worklist has one table with a filter, not separate sections | Finished orders were pushed below every open one |
| Warnings on an order share one "To check" column | Staff scan one place, and rows keep the same height |
| An open order looks up its code in the hospital config each time. A final report keeps the code it had | One place to correct a link. Editing the file by hand and approving on screen both work at once |
| Codes approved on screen are saved in their own file per hospital, `backend/hospitals/approved/` | The app never rewrites the file people edit. If both have a code, the edited file wins |
| A code approved on screen can be undone there. Open orders need mapping again, and the screen names any order already reported with that link | One wrong click changes every open order with that code. A final report cannot be changed, so a person must check it |
| Hospital configs are JSON, not YAML | Python reads JSON with no extra package. YAML can turn a code like `007` or `NO` into a number or false if the quotes are missing. The cost: no comments, and `\\d` in patterns |
| A command drafts a new hospital's config from its messages. It leaves the patient ID, procedures and unknown priorities blank | A wrong guess there could mix up patients or scans. The app does not use the file until the blanks are filled |
| If a date could be read with day and month swapped, the command leaves the format blank | Only the hospital can say which is right |
| The onboarding helper (`/onboard`) fills in only what the messages prove, and asks a person about the rest | The patient ID, a swapped day and month, and an unclear scan can all mix up patients |
| The helper is for sample messages without real patient details | It sends what it reads to an AI service |
| A new config is checked with `check_hospital.py` before anything is sent | An accepted message that was read wrongly cannot be tried again |
| The AI may answer "nothing fits" | A wrong match is worse than no match |
| Our code checks the AI's answer. It hides a suggestion if the type of scan, the contrast or the view does not match | A better prompt was not enough. For a CT without contrast, the AI once suggested the one with contrast, which could harm a patient |
| If the name does not mention contrast or the view, staff see a warning with the suggestion | The AI had to assume it, so the person approving should know |
| The AI gets only the procedure code, name and modality | It does not need patient details |

## Changing an order we already have

Decided on 1 January. A hospital can send an order again with a new scan time or priority, for example when a routine scan
becomes urgent. We had three choices:

| Choice | Pros | Cons |
|---|---|---|
| **Use the change straight away (chosen)** | An urgent scan moves up at once. The hospital does nothing extra. Our "accepted" is true | A wrong change also takes effect at once. HL7 has its own code for a change (`XO`), so a system that resends `NW` by mistake could change an order |
| Reject it, and ask for a cancellation and a new order | Every change is deliberate, and an order never changes after it arrives | Two more messages and a person's time, which could delay an urgent patient |
| Accept it and ignore the change (what the app did before) | Simple | The hospital is told "accepted" while radiology works with the old time. The worst of the three |

How we limit the cons:

- The message log shows the old and the new value.
- A different scan under the same order number is still rejected. The wrong scan is a bigger risk than a delay.
- An order with a final report cannot change. The hospital is asked to call radiology.
- A cancelled order stays cancelled.
- An older message that is tried again never replaces a newer one.

## The AI part

Agreed on 1 January, and built that way.

- An order with an unknown procedure code stays on the worklist, marked "needs mapping".
- Its report cannot be marked final until a person approves the standard code.
- The AI only suggests a code. A person approves it or picks another one.
- An approved code is saved to that hospital's configuration, and waiting orders with the same code are updated.
- If the AI is slow (8 seconds) or down, a person can still pick the code by hand.

Tested on `gemini-3.5-flash-lite` with [check_ai.py](../backend/check_ai.py): 39 scan names, 24 of them from the public price
lists of AIIMS Bathinda, Nalbari and Diphu medical colleges. The last run got all 39 right. The prompt was improved using
these same names, so new names may still go wrong. That is why our code checks each answer and a person approves it.

## Where a person corrected the AI tools

For the README. Claude Code wrote most of the code.

- It said the missing order 5522 was a scan. We only know the number was skipped.
- It rejected patient IDs that were not 6 digits, which was a guess from the samples.
- It split the worklist into two sections. One table with a filter works better with many orders.
- Unexpected errors gave the hospital a generic HTML page until error handling was questioned.
- It wanted to reject a changed order and ask for a new one. That could delay an urgent scan, so the change now counts at once.
