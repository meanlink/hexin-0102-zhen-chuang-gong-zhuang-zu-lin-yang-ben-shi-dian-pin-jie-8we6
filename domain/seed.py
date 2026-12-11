"""Load the depot's sample feed and demonstrate a delayed paper checkout receipt."""
import json
from pathlib import Path

from domain import events, exports, features, labeler, rentals, windows

FIXTURES = Path(__file__).resolve().parents[1]/"fixtures"
DATE = "2026-04-17"
TIME_FIELDS = ("request_at","offered_at","expires_at","measured_at","visible_at","event_at","seen_at",
               "complete_until","observed_at","canceled_at")


def fixture(name):
    return json.loads((FIXTURES/name).read_text(encoding="utf-8"))


def instant(clock):
    return f"{DATE}T{clock}Z"


def with_dates(row,**overrides):
    combined = {**row,**overrides}
    return {key:instant(value) if key in TIME_FIELDS and len(value)==8 else value for key,value in combined.items()}


def point_for(key,**overrides):
    values = next(row for row in fixture("depot-feed.json")["readings"] if row["point_ref"]==key)
    return with_dates({"reliability":"usable",**values},**overrides)


def quote_for(key,**overrides):
    values = next(row for row in fixture("depot-feed.json")["quotes"] if row["quote"]==key)
    return with_dates(values,**overrides)


def order_for(key,**overrides):
    values = next(row for row in fixture("depot-feed.json")["orders"] if row["rental"]==key)
    return with_dates(values,**overrides)


def evt(key,**overrides):
    facts = fixture("desk-events.json")
    rows = [*facts["initial_events"],facts["repair_event"]]
    return with_dates(next(row for row in rows if row["event_ref"]==key),**overrides)


def contract(version,**overrides):
    rows = [
        {"metric":"asset_turns","producer_version":1,"unit":"count"},
        {"metric":"depot_queue","producer_version":1,"unit":"minutes"},
        {"metric":"crew_returns","producer_version":1,"unit":"count"},
    ]
    if version>1:
        rows.append({"metric":"depot_queue","producer_version":2,"unit":"seconds"})
    return {"version":version,"active_from":instant("06:00:00" if version==1 else "08:00:00"),
            "publication_note":"Desk instrumentation update","max_depot_age":7200,"max_asset_age":86400,
            "max_crew_age":604800,"min_usable":2,"compatibility":rows,**overrides}


def seed(conn):
    depot = fixture("depot-feed.json")
    if not conn.execute("SELECT 1 FROM feature_contracts LIMIT 1").fetchone():
        for version in (1,2):
            features.activate(conn,contract(version))
        for row in depot["readings"]:
            features.add_point(conn,point_for(row["point_ref"]))
        for order in depot["orders"]:
            rentals.create_request(conn,order_for(order["rental"]))
        for quote in depot["quotes"]:
            rentals.expose(conn,quote_for(quote["quote"]))
        desk = fixture("desk-events.json")
        for row in desk["initial_events"]:
            events.append(conn,with_dates(row))
        for row in desk["watermarks"]:
            windows.advance(conn,with_dates(row))
    return {"depot":depot["division"],"fixture_service_date":depot["date"]}


def cohort_args(clock="12:30:00"):
    return {"offered_from":instant("07:45:00"),"offered_until":instant("11:10:00"),"as_of":instant(clock)}


def freeze(conn,key,clock="12:30:00"):
    scope = cohort_args(clock)
    plan = exports.preview(conn,scope)
    return exports.freeze(conn,{**scope,"export":key,"owner_ref":"MODEL-REVIEW-17","expected_digest":plan["digest"]})


def demo(conn):
    quoted = features.quote_features(conn,{"quote":"QUOTE-ASH"})
    before = labeler.inspect(conn,{"quote":"QUOTE-ASH","as_of":instant("12:30:00")})
    freeze(conn,"TRAIN-INITIAL")
    late = events.append(conn,evt("IN-ASH-PAPER"))
    exports.detect_drift(conn)
    drift = exports.corrections(conn,{"export":"TRAIN-INITIAL"})
    freeze(conn,"TRAIN-CORRECTED","13:45:00")
    diff = exports.difference(conn,{"previous":"TRAIN-INITIAL","current":"TRAIN-CORRECTED"})
    return {"exposure_features":quoted,"initial_label":before,"late_receipt":late,"correction_queue":drift,"diff":diff}
