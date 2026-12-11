CREATE TABLE equipment_events(
    seq INTEGER PRIMARY KEY,
    event_ref TEXT NOT NULL UNIQUE,
    lane TEXT NOT NULL CHECK(lane IN ('dispatch','returns')),
    kind TEXT NOT NULL CHECK(kind IN ('checkout','returned','void_return')),
    rental TEXT NOT NULL REFERENCES rental_requests(rental),
    quote TEXT NOT NULL REFERENCES quote_exposures(quote),
    asset TEXT NOT NULL,
    event_at INTEGER NOT NULL,
    seen_at INTEGER NOT NULL,
    anchor TEXT,
    late INTEGER NOT NULL CHECK(late IN (0,1)),
    CHECK(event_at<=seen_at),
    CHECK((kind='checkout') = (anchor IS NULL)),
    CHECK((kind='checkout') = (lane='dispatch')),
    CHECK(anchor IS NULL OR anchor<>event_ref)
);

CREATE UNIQUE INDEX one_checkout_per_rental ON equipment_events(rental) WHERE kind='checkout';
CREATE INDEX events_quote_timeline ON equipment_events(quote,event_at,seen_at,seq);
CREATE INDEX events_lane_seen ON equipment_events(lane,seen_at DESC,seq DESC);
CREATE INDEX equipment_event_anchor ON equipment_events(anchor,kind);
