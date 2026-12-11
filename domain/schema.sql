CREATE TABLE rental_requests(
    rental TEXT PRIMARY KEY,
    depot TEXT NOT NULL,
    crew TEXT NOT NULL,
    asset TEXT NOT NULL,
    asset_class TEXT NOT NULL CHECK(asset_class IN ('platform','ladder','tower')),
    request_at INTEGER NOT NULL,
    request_ref TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK(state IN ('open','canceled')),
    canceled_at INTEGER,
    cancel_note TEXT,
    CHECK((state='canceled') = (canceled_at IS NOT NULL)),
    CHECK((state='canceled') = (cancel_note IS NOT NULL)),
    CHECK(canceled_at IS NULL OR canceled_at >= request_at)
) WITHOUT ROWID;

CREATE INDEX rentals_asset_at ON rental_requests(asset,request_at);

CREATE TABLE quote_exposures(
    quote TEXT PRIMARY KEY,
    rental TEXT NOT NULL REFERENCES rental_requests(rental),
    contract INTEGER NOT NULL REFERENCES feature_contracts(version),
    offered_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    rental_minutes INTEGER NOT NULL CHECK(rental_minutes BETWEEN 30 AND 10080),
    feature_cut INTEGER NOT NULL CHECK(feature_cut>=0),
    listed_cents INTEGER NOT NULL CHECK(listed_cents>=0),
    pickup_channel TEXT NOT NULL CHECK(pickup_channel IN ('desk','qr','account')),
    CHECK(expires_at>offered_at)
) WITHOUT ROWID;

CREATE INDEX exposure_rental_at ON quote_exposures(rental,offered_at);
