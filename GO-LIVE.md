# Sunrise Hospital go-live: note for the IT team

Go-live is in 7 days. From then, radiology orders from your hospital system will appear on our radiologists' worklist by
themselves.

**Ask your system vendor to**

- Send us patient registrations, radiology orders and cancellations. Tell them: "HL7 v2.3, ADT^A04 and ORM^O01, by HTTP POST."
- Send a message again every minute until we answer. Receiving the same message twice is safe on our side.
- Show you where our replies appear in your system.
- Tell us if your message numbers go up by one, and if your system can receive finished reports as HL7 messages.

**Your team, before go-live**

- Allow our secure (HTTPS) web address through your firewall. We will send it tomorrow, and test with you as soon as it is open.
- Check that every patient has a sex and a date of birth, always written the same way, such as 19780412.
- Send us radiology's full list of procedure codes. We only have `CTHEAD`, `CTAPC`, `MRLS` and `XRCHPA`. One sample order
  used `USGWA`, which is not on our list.
- Ask radiology if the time on an order is the booked scan time.

**On go-live day**

1. Together, we register a test patient, place a test order and cancel it.
2. Your vendor switches on live orders, and we watch them with you.
3. Keep your current way of sending orders ready. If replies stop, switch back first, then call us.

**How you will know it is working**

- Every message gets a reply within seconds, and nearly all say `AA`, which means accepted.
- The number of orders you sent matches the number we read out to you.
- If we reject a message, the reply says what to fix, such as "Order ORD5524 has no patient sex in PID-8." PID-8 is where your system puts the patient's sex. Correct it and send it again.

**Your contact:** Siddhant, your 5C deployment engineer. We will send the phone number with the web address.
