CREATE TABLE sample_exports(
    export TEXT PRIMARY KEY,
    as_of INTEGER NOT NULL,
    offered_from INTEGER NOT NULL,
    offered_until INTEGER NOT NULL,
    event_cut INTEGER NOT NULL CHECK(event_cut>=0),
    digest TEXT NOT NULL,
    owner_ref TEXT NOT NULL,
    dispatch_gen INTEGER NOT NULL CHECK(dispatch_gen>=0),
    return_gen INTEGER NOT NULL CHECK(return_gen>=0),
    row_count INTEGER NOT NULL CHECK(row_count>=0),
    CHECK(offered_from<offered_until AND offered_until<=as_of)
) WITHOUT ROWID;

CREATE TABLE sample_rows(
    export TEXT NOT NULL REFERENCES sample_exports(export),
    quote TEXT NOT NULL REFERENCES quote_exposures(quote),
    contract INTEGER NOT NULL REFERENCES feature_contracts(version),
    label INTEGER NOT NULL CHECK(label IN (0,1)),
    label_reason TEXT NOT NULL CHECK(label_reason IN ('on_time','after_due','no_return')),
    checkout TEXT NOT NULL REFERENCES equipment_events(event_ref),
    return_event TEXT REFERENCES equipment_events(event_ref),
    feature_body TEXT NOT NULL,
    label_body TEXT NOT NULL,
    PRIMARY KEY(export,quote),
    CHECK((label=1) = (label_reason='on_time'))
) WITHOUT ROWID;

CREATE TABLE drift_reports(
    export TEXT NOT NULL,
    quote TEXT NOT NULL,
    old_label INTEGER NOT NULL CHECK(old_label IN (0,1)),
    proposed_label INTEGER NOT NULL CHECK(proposed_label IN (0,1)),
    proposed_return TEXT REFERENCES equipment_events(event_ref),
    event_cut INTEGER NOT NULL,
    PRIMARY KEY(export,quote),
    FOREIGN KEY(export,quote) REFERENCES sample_rows(export,quote)
) WITHOUT ROWID;
