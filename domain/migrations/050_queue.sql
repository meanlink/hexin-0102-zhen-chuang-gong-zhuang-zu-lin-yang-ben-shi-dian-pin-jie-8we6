CREATE TABLE queue_tickets(
    seq INTEGER PRIMARY KEY,
    ticket TEXT NOT NULL UNIQUE,
    depot TEXT NOT NULL,
    wait_seconds INTEGER NOT NULL CHECK(wait_seconds BETWEEN 0 AND 86400),
    measured_at INTEGER NOT NULL,
    registered_at INTEGER NOT NULL,
    signer_count INTEGER NOT NULL CHECK(signer_count IN (1,2)),
    CHECK(registered_at>=measured_at)
);

CREATE INDEX queue_ticket_visibility
    ON queue_tickets(depot,measured_at DESC,registered_at DESC,ticket);

CREATE TABLE queue_quotes(
    quote TEXT PRIMARY KEY,
    depot TEXT NOT NULL,
    ticket TEXT NOT NULL REFERENCES queue_tickets(ticket),
    wait_seconds INTEGER NOT NULL CHECK(wait_seconds BETWEEN 0 AND 86400),
    offered_at INTEGER NOT NULL,
    registered_seq INTEGER NOT NULL CHECK(registered_seq>0)
) WITHOUT ROWID;

CREATE INDEX queue_quote_depot ON queue_quotes(depot,quote);

CREATE TABLE queue_reviews(
    quote TEXT PRIMARY KEY REFERENCES queue_quotes(quote),
    actual_seconds INTEGER NOT NULL CHECK(actual_seconds BETWEEN 0 AND 86400),
    recorded_at INTEGER NOT NULL
) WITHOUT ROWID;
