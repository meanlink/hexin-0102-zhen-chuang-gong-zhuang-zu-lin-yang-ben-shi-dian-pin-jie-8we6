"""Join a chosen exposure to visible equipment facts and close its label window."""
from domain import events, features, windows
from domain.fields import code, stamp, timestamp
from domain.rentals import quote_row


def event_cut(conn,as_of):
    row = conn.execute("SELECT coalesce(max(seq),0) FROM equipment_events WHERE seen_at<=?",(as_of,)).fetchone()
    return row[0]


def snapshot(conn,as_of):
    return {"as_of":as_of,"event_cut":event_cut(conn,as_of),"lanes":windows.book(conn,as_of)}


def competitor(conn,quote,cut):
    return conn.execute(
        "SELECT event_ref,quote FROM equipment_events WHERE rental=? AND quote<>? AND kind='checkout' "
        "AND seen_at<=? AND seq<=?",
        (quote["rental"],quote["quote"],cut["as_of"],cut["event_cut"]),
    ).fetchone()


def accepted_sample(conn,quote,cut,checkout,returned,invalid,feature_values):
    deadline = checkout["event_at"] + 60*quote["rental_minutes"]
    take = {
        "quote":quote["quote"],"rental":quote["rental"],"state":"pending_window",
        "contract":quote["contract"],"checkout":checkout["event_ref"],
        "deadline":stamp(deadline),"quarantined":invalid,
    }
    outstanding = [lane for lane,boundary in cut["lanes"].items() if not windows.sealed(boundary,deadline)]
    if deadline>cut["as_of"] or outstanding:
        return {**take,"waiting_for":outstanding}
    if not feature_values["adequate"]:
        return {**take,"state":"insufficient_features","features":feature_values}
    label = int(bool(returned and returned["event_at"]<=deadline))
    reason = "on_time" if label else ("after_due" if returned else "no_return")
    return {
        **take,"state":"ready","features":feature_values,"label":label,"label_reason":reason,
        "return_event":returned["event_ref"] if returned else None,
        "label_evidence":{
            "checkout_event_at":stamp(checkout["event_at"]),
            "deadline":stamp(deadline),
            "returned_at":stamp(returned["event_at"]) if returned else None,
            "return_seen_at":stamp(returned["seen_at"]) if returned else None,
            "late_arrival":bool(returned and returned["late"]),
            "quarantined":invalid,
        },
    }


def sample(conn,quote,cut):
    key = quote["quote"]
    compact = {"quote":key,"rental":quote["rental"],"contract":quote["contract"]}
    if quote["offered_at"]>cut["as_of"]:
        return {**compact,"state":"future_quote"}
    if quote["canceled_at"] is not None and quote["canceled_at"]<=cut["as_of"]:
        return {**compact,"state":"canceled"}
    rows = events.timeline(conn,key,cut["as_of"],cut["event_cut"])
    checkout,returned,invalid = events.evaluation(rows)
    if checkout:
        known = features.projection(conn,quote)
        return accepted_sample(conn,quote,cut,checkout,returned,invalid,known)
    chosen = competitor(conn,quote,cut)
    if chosen:
        return {**compact,"state":"other_quote_accepted","accepted_quote":chosen["quote"]}
    if windows.sealed(cut["lanes"]["dispatch"],quote["expires_at"]):
        return {**compact,"state":"not_adopted"}
    return {**compact,"state":"pending_checkout"}


def inspect(conn,body,role=None):
    quote = quote_row(conn,code(body,"quote"))
    at = timestamp(body,"as_of")
    cut = snapshot(conn,at)
    return {"as_of":stamp(at),"event_cut":cut["event_cut"],"sample":sample(conn,quote,cut),
            "watermarks":{lane:windows.display_head(boundary) for lane,boundary in cut["lanes"].items()}}
