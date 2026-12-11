"""Publish source completeness boundaries independently of event arrival order."""
from domain.fields import enum, fail, integer, stamp, text, timestamp

LANES = ("dispatch","returns")


def lane_head(conn,lane,as_of=None):
    suffix = "" if as_of is None else "AND observed_at<=?"
    args = (lane,) if as_of is None else (lane,as_of)
    row = conn.execute(
        f"SELECT * FROM lane_watermarks WHERE lane=? {suffix} ORDER BY generation DESC LIMIT 1",args,
    ).fetchone()
    return dict(row) if row else None


def advance(conn,body,role=None):
    lane = enum(body,"lane",LANES)
    previous = integer(body,"expected_generation",0,1000000)
    through = timestamp(body,"complete_until")
    known = timestamp(body,"observed_at")
    ref = text(body,"reference",low=8)
    if through>known:
        fail("Cannot complete source events beyond the observation clock","watermark_future",409)
    prior = lane_head(conn,lane)
    if previous!=(prior["generation"] if prior else 0):
        fail("Source boundary generation changed","watermark_conflict",409)
    if prior and (through<prior["complete_until"] or known<=prior["observed_at"]):
        fail("Boundary cannot regress and observation clock must advance","watermark_regression",409)
    frontier = conn.execute("SELECT coalesce(max(seq),0),max(seen_at) FROM equipment_events WHERE lane=?",(lane,)).fetchone()
    if frontier[1] is not None and known<frontier[1]:
        fail("Source clock is earlier than an already committed arrival","watermark_backdate",409)
    conn.execute("INSERT INTO lane_watermarks VALUES(?,?,?,?,?,?)",(lane,previous+1,through,known,frontier[0],ref))
    return display_head(lane_head(conn,lane))


def display_head(row):
    if not row:
        return None
    return {**row,"complete_until":stamp(row["complete_until"]),"observed_at":stamp(row["observed_at"])}


def book(conn,as_of):
    return {lane:lane_head(conn,lane,as_of) for lane in LANES}


def visible_boundaries(conn,body,role=None):
    as_of = timestamp(body,"as_of") if body.get("as_of") is not None else None
    return {"sources":{lane:display_head(watermark) for lane,watermark in book(conn,as_of).items()}}


def sealed(watermark,cutoff):
    return watermark is not None and watermark["complete_until"]>=cutoff


def note_lateness(conn,lane,event_at,seen_at):
    head = lane_head(conn,lane)
    if head and seen_at<head["observed_at"]:
        fail("Arrival clock precedes the published source watermark","arrival_before_frontier",409)
    latest = conn.execute("SELECT max(seen_at) FROM equipment_events WHERE lane=?",(lane,)).fetchone()[0]
    if latest is not None and seen_at<latest:
        fail("Source arrivals must keep their original append order","arrival_regression",409)
    return bool(head and event_at<=head["complete_until"])
