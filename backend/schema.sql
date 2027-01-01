-- Every message, kept byte for byte, even when we cannot read it.
CREATE TABLE IF NOT EXISTS messages (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    direction   text NOT NULL CHECK (direction IN ('in', 'out')),
    status      text NOT NULL CHECK (status IN ('received', 'accepted', 'rejected', 'failed', 'sent', 'created')),
    raw         bytea NOT NULL,
    hospital    text,              -- config file name, empty when the sender is unknown
    message_id  text,              -- MSH-10
    type        text,              -- MSH-9
    topic       text,              -- what it is about, so a corrected message can be matched to the rejected one
    errors      text[] NOT NULL DEFAULT '{}',
    notes       text[] NOT NULL DEFAULT '{}',
    reply_to    bigint REFERENCES messages,  -- on our replies: the message we are answering
    created_at  timestamptz NOT NULL DEFAULT now(),
    checked_at  timestamptz        -- when a person marked a rejected message as dealt with
);
-- For a database made before these columns.
ALTER TABLE messages ADD COLUMN IF NOT EXISTS topic text;
ALTER TABLE messages ADD COLUMN IF NOT EXISTS checked_at timestamptz;
CREATE INDEX IF NOT EXISTS messages_by_message_id ON messages (hospital, message_id);
CREATE INDEX IF NOT EXISTS messages_by_topic ON messages (hospital, topic);
CREATE INDEX IF NOT EXISTS messages_by_content ON messages (md5(raw));
CREATE INDEX IF NOT EXISTS messages_by_reply ON messages (reply_to);

-- Two hospitals can use the same patient ID, so it is only unique within a hospital.
CREATE TABLE IF NOT EXISTS patients (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    hospital    text NOT NULL,
    mrn         text NOT NULL,
    last_name   text NOT NULL DEFAULT '',
    first_name  text NOT NULL DEFAULT '',
    middle_name text NOT NULL DEFAULT '',
    birth_date  date,              -- empty only when we first hear of a patient in a cancellation
    sex         text NOT NULL DEFAULT '',
    phone       text NOT NULL DEFAULT '',
    UNIQUE (hospital, mrn)
);

CREATE TABLE IF NOT EXISTS orders (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    hospital       text NOT NULL,
    number         text NOT NULL,
    patient_id     bigint NOT NULL REFERENCES patients,
    status         text NOT NULL CHECK (status IN ('Scheduled', 'Reported', 'Cancelled')),
    local_code     text,           -- empty when only the cancellation has arrived
    local_name     text,
    standard_code  text,           -- fixed when the report is final. Until then the hospital config decides
    priority       text,
    scheduled_at   timestamp,      -- the hospital's own local time
    source_id      bigint REFERENCES messages,  -- the latest message with the order, echoed in the report
    stated_name    text,           -- the patient's name and sex as the order gave them, which may not
    stated_sex     text,           -- match the patient we have under that ID
    UNIQUE (hospital, number)
);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS stated_name text;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS stated_sex text;

CREATE TABLE IF NOT EXISTS reports (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id      bigint NOT NULL UNIQUE REFERENCES orders,
    findings      text NOT NULL,
    message_id    bigint NOT NULL REFERENCES messages,  -- the ORU we created from it
    finalised_at  timestamptz NOT NULL DEFAULT now()
);

-- Message IDs that never arrived and that a person has asked the hospital about, such as SUN 104 to 104.
CREATE TABLE IF NOT EXISTS checked_gaps (
    hospital    text NOT NULL,
    prefix      text NOT NULL,
    first       bigint NOT NULL,
    last        bigint NOT NULL,
    checked_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (hospital, prefix, first, last)
);
