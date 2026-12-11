CREATE TABLE lane_watermarks(
    lane TEXT NOT NULL CHECK(lane IN ('dispatch','returns')),
    generation INTEGER NOT NULL CHECK(generation>0),
    complete_until INTEGER NOT NULL,
    observed_at INTEGER NOT NULL,
    observed_sequence INTEGER NOT NULL CHECK(observed_sequence>=0),
    reference TEXT NOT NULL,
    PRIMARY KEY(lane,generation),
    CHECK(complete_until<=observed_at)
) WITHOUT ROWID;

CREATE INDEX watermarks_observed ON lane_watermarks(lane,observed_at DESC,generation DESC);
