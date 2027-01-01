# How to read an HL7 message

This is a real message from Sunrise. It says "we have registered a patient, Lakshmi Rao".

```
MSH|^~\&|SUNRISE_HIS|SUNRISE|SUPERPACS|5C|20261228091500||ADT^A04|SUN000101|P|2.3
EVN|A04|20261228091500
PID|1||SH-104233^^^SUNRISE^MR||Rao^Lakshmi^K||19780412|F|||||9000000001
PV1|1|O|RAD^^^SUNRISE
```

Each line starts with a three-letter name that says what the line is about. `PID` is the patient.
After the name come values, separated by `|`.

The message never says what each value means. Both sides know it from the position. The HL7 standard says the
5th value on a `PID` line is always the patient's name, so a hospital only sends `Rao^Lakshmi^K`.

## Where a name like PID-5 comes from

It is the line name plus the position. Here is the start of the `PID` line, with the values after `PID` numbered:

```
PID | 1 |   | SH-104233^^^SUNRISE^MR |   | Rao^Lakshmi^K |   | 19780412 | F
      1   2   3                        4   5               6   7          8
```

So `PID-5` is the name, and `PID-7` is the date of birth, 12 April 1978. Positions 2, 4 and 6 are empty, but they still count.

Some values have smaller pieces inside, separated by `^`. Add a dot and the piece number:

| Written as | You get |
|---|---|
| `PID-5` | `Rao^Lakshmi^K` |
| `PID-5.1` | `Rao` |
| `PID-5.2` | `Lakshmi` |
| `PID-3` | `SH-104233^^^SUNRISE^MR` |
| `PID-3.1` | `SH-104233` |

## The MSH line counts differently

`MSH` is the first line of every message. It says who sent it. On this line only, the first `|` is itself counted as number 1:

```
MSH | ^~\& | SUNRISE_HIS | SUNRISE | SUPERPACS | 5C | 20261228091500 |   | ADT^A04 | SUN000101 | P  | 2.3
    1 2      3             4         5           6    7                8   9         10          11   12
```

So `MSH-3` is `SUNRISE_HIS`, the software that sent the message. `MSH-4` is `SUNRISE`, the hospital.

## From the message to our config

This is how those two lines became part of `backend/hospitals/sunrise.json`:

| In the message | Position | In the config |
|---|---|---|
| `SUNRISE_HIS` | `MSH-3` | `"application": "SUNRISE_HIS"` |
| `SUNRISE` | `MSH-4` | `"facility": "SUNRISE"` |
| `SH-104233` | `PID-3.1` | `"field": "PID-3.1"`, `"pattern": "SH-\\d+"` |
| `19780412` | `PID-7` | `"birth_date": "%Y%m%d"` |

The names `application` and `facility` come from the standard too. It calls these values Sending Application and Sending Facility.

# What each position means

Every example below is from Sunrise's messages.

**MSH: who sent the message, and what kind it is**

| Position | Meaning | Example |
|---|---|---|
| `MSH-3` | Software that sent it | `SUNRISE_HIS` |
| `MSH-4` | Hospital that sent it | `SUNRISE` |
| `MSH-7` | When it was sent | `20261228091500` is 28 Dec 2026, 09:15:00 |
| `MSH-9` | Kind of message | `ADT^A04` registers a patient. `ORM^O01` is an order. |
| `MSH-10` | The message's own ID | `SUN000101` |

**PID: the patient**

| Position | Meaning | Example |
|---|---|---|
| `PID-2` | Patient ID given by another organisation | Empty for Sunrise |
| `PID-3` | Patient ID given by the hospital | `SH-104233^^^SUNRISE^MR` |
| `PID-4` | Another patient ID | Empty for Sunrise |
| `PID-5` | Name: last, first, middle | `Rao^Lakshmi^K` |
| `PID-7` | Date of birth | `19780412` |
| `PID-8` | Sex | `F` |
| `PID-13` | Home phone | `9000000001` |
| `PID-14` | Work phone | Empty for Sunrise |

The patient ID can be in position 2, 3 or 4, depending on the hospital. Sunrise uses 3. A made-up hospital that uses 2 would send:

```
PID|1|AB-555|||Shah^Ravi
```

So each hospital's config says where to look. Sunrise has `"field": "PID-3.1"`. The made-up hospital would have `"field": "PID-2.1"`.

**ORC and OBR: the order, and the scan**

These two lines are in order messages. This is Sunrise's order for Lakshmi's head CT:

```
ORC|NW|ORD5521|||||||20261228093000|||D1023^Menon^Arjun
OBR|1|ORD5521||CTHEAD^CT Head Plain^SUNRISE|S|20261228094500||||||||||D1023^Menon^Arjun||||||||CT
```

| Position | Meaning | Example |
|---|---|---|
| `ORC-1` | New order or cancellation | `NW` is new. `CA` is cancel. |
| `ORC-2` | Order number | `ORD5521` |
| `OBR-4` | Procedure: hospital's code, then its name | `CTHEAD^CT Head Plain^SUNRISE` |
| `OBR-5` | Priority | `S` is urgent. `R` is routine. |
| `OBR-6` | Requested time | `20261228094500` is 28 Dec 2026, 09:45:00 |
| `OBR-24` | Type of machine | `CT` |

**MSA: our reply**

We answer every message. For Lakshmi's registration the line is:

```
MSA|AA|SUN000101
```

| Position | Meaning | Example |
|---|---|---|
| `MSA-1` | Accepted or not | `AA` is accepted. `AE` is rejected. |
| `MSA-2` | The ID of the message we are answering, from its `MSH-10` | `SUN000101` |
| `MSA-3` | Why it was rejected | `Order ORD5524 has no patient sex in PID-8.` |

# Looking up anything else

HL7 International publishes the standard. Caristix has a free copy of the 2.3 version, one page per line name:
[MSH](https://hl7-definition.caristix.com/v2/HL7v2.3/Segments/MSH),
[PID](https://hl7-definition.caristix.com/v2/HL7v2.3/Segments/PID),
[ORC](https://hl7-definition.caristix.com/v2/HL7v2.3/Segments/ORC),
[OBR](https://hl7-definition.caristix.com/v2/HL7v2.3/Segments/OBR).
