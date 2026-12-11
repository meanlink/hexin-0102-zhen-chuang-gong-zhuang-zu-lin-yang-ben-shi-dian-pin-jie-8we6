CREATE TABLE feature_contracts(
    version INTEGER PRIMARY KEY CHECK(version>0),
    active_from INTEGER NOT NULL UNIQUE,
    publication_note TEXT NOT NULL,
    max_depot_age INTEGER NOT NULL CHECK(max_depot_age BETWEEN 60 AND 86400),
    max_asset_age INTEGER NOT NULL CHECK(max_asset_age BETWEEN 60 AND 604800),
    max_crew_age INTEGER NOT NULL CHECK(max_crew_age BETWEEN 60 AND 2592000),
    min_usable INTEGER NOT NULL CHECK(min_usable BETWEEN 1 AND 3)
);

CREATE TABLE feature_units(
    contract INTEGER NOT NULL REFERENCES feature_contracts(version),
    metric TEXT NOT NULL CHECK(metric IN ('asset_turns','depot_queue','crew_returns')),
    producer_version INTEGER NOT NULL CHECK(producer_version>0),
    unit TEXT NOT NULL CHECK(unit IN ('count','seconds','minutes')),
    factor INTEGER NOT NULL CHECK(factor>0),
    PRIMARY KEY(contract,metric,producer_version,unit)
) WITHOUT ROWID;

CREATE TABLE feature_points(
    seq INTEGER PRIMARY KEY,
    point_ref TEXT NOT NULL UNIQUE,
    metric TEXT NOT NULL CHECK(metric IN ('asset_turns','depot_queue','crew_returns')),
    subject TEXT NOT NULL,
    producer_version INTEGER NOT NULL CHECK(producer_version>0),
    raw_value INTEGER NOT NULL CHECK(raw_value>=0),
    unit TEXT NOT NULL CHECK(unit IN ('count','seconds','minutes')),
    measured_at INTEGER NOT NULL,
    visible_at INTEGER NOT NULL,
    reliability TEXT NOT NULL CHECK(reliability IN ('usable','suspect')),
    CHECK(measured_at<=visible_at)
);

CREATE INDEX feature_subject_time ON feature_points(metric,subject,measured_at DESC,visible_at DESC,seq DESC);
