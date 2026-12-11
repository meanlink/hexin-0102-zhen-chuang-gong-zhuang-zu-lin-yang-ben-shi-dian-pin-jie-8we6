"""Verify and append equipment events without conflating rentals that share an asset."""
from domain.fields import code, enum, fail, integer, stamp, timestamp
from domain.rentals import enforce_scope, quote_row
from domain.windows import LANES, note_lateness

KINDS = ("checkout","returned","void_return")
ANCHOR_KINDS = {"returned":"checkout","void_return":"returned"}
COMPARE = ("lane","kind","rental","quote","asset","event_at","seen_at","anchor")


def find(conn,ref):
    row = conn.execute("SELECT * FROM equipment_events WHERE event_ref=?",(ref,)).fetchone()
    return dict(row) if row else None


def same_booking(first, second):
    return all(first[key]==second[key] for key in ("rental","quote","asset"))


def verify_anchor(event, previous):
    if not same_booking(event,previous) or ANCHOR_KINDS[event["kind"]]!=previous["kind"]:
        return "anchor_scope"
    if event["event_at"]<previous["event_at"]:
        return "anchor_chronology"
    return None


def append(conn,body,role=None):
    reference = code(body,"event_ref")
    lane = enum(body,"lane",LANES)
    kind = enum(body,"kind",KINDS)
    rental,quote,asset = (code(body,key) for key in ("rental","quote","asset"))
    event_at,seen_at = (timestamp(body,key) for key in ("event_at","seen_at"))
    anchor = code(body,"anchor") if body.get("anchor") is not None else None
    incoming = dict(zip(COMPARE,(lane,kind,rental,quote,asset,event_at,seen_at,anchor)))
    if anchor==reference or ((kind=="checkout")!=(anchor is None)) or ((kind=="checkout")!=(lane=="dispatch")):
        fail("Checkout belongs to dispatch; return changes need another event reference","event_shape",409)
    if event_at>seen_at:
        fail("Source observation precedes the equipment event","observed_before_event",409)
    old = find(conn,reference)
    if old:
        if any(old[key]!=incoming[key] for key in COMPARE):
            fail("Equipment event identity has different original contents","event_identity",409)
        return {"event":view(old),"deduplicated":True}
    exposure = quote_row(conn,quote)
    enforce_scope(exposure,rental,asset,event_at)
    if kind=="checkout":
        validate_checkout(conn,exposure,event_at)
    linked = find(conn,anchor) if anchor else None
    if linked and (reason:=verify_anchor(incoming,linked)):
        fail("Anchor belongs to a different handoff or is chronologically impossible",reason,409)
    late = note_lateness(conn,lane,event_at,seen_at)
    conn.execute(
        "INSERT INTO equipment_events(event_ref,lane,kind,rental,quote,asset,event_at,seen_at,anchor,late) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (reference,*incoming.values(),int(late)),
    )
    return {"event":view(find(conn,reference)),"deduplicated":False,"awaiting_anchor":bool(anchor and not linked)}


def validate_checkout(conn,exposure,event_at):
    if exposure["state"]=="canceled":
        fail("A canceled rental cannot accept a handoff","rental_canceled",409)
    if event_at>=exposure["expires_at"]:
        fail("Checkout occurs at or after the quote expired","checkout_expired",409)
    earlier = conn.execute(
        "SELECT event_ref FROM equipment_events WHERE rental=? AND kind='checkout'",(exposure["rental"],),
    ).fetchone()
    if earlier:
        fail("This rental already used a particular quote","duplicate_checkout",409)


def view(row):
    return {**row,"event_at":stamp(row["event_at"]),"seen_at":stamp(row["seen_at"]),"late":bool(row["late"])}


def timeline(conn,quote,as_of,cut):
    return [dict(row) for row in conn.execute(
        "SELECT * FROM equipment_events WHERE quote=? AND seen_at<=? AND seq<=? ORDER BY event_at,event_ref",
        (quote,as_of,cut),
    )]


def evaluation(events):
    checkout = next((item for item in events if item["kind"]=="checkout"),None)
    if not checkout:
        return None,None,[]
    candidates = {}
    invalid = []
    for event in events:
        if event["kind"]!="returned":
            continue
        if event["anchor"]!=checkout["event_ref"] or verify_anchor(event,checkout):
            invalid.append(event["event_ref"])
        else:
            candidates[event["event_ref"]] = event
    voided = set()
    for event in events:
        if event["kind"]!="void_return":
            continue
        previous = candidates.get(event["anchor"])
        if not previous or verify_anchor(event,previous):
            invalid.append(event["event_ref"])
        else:
            voided.add(previous["event_ref"])
    effective = min((event for ref,event in candidates.items() if ref not in voided),
                    key=lambda event:(event["event_at"],event["event_ref"]),default=None)
    return checkout,effective,sorted(invalid)


def exposure_timeline(conn,body,role=None):
    quote = quote_row(conn,code(body,"quote"))
    as_of = timestamp(body,"as_of")
    cut = conn.execute("SELECT coalesce(max(seq),0) FROM equipment_events").fetchone()[0]
    rows = timeline(conn,quote["quote"],as_of,cut)
    checkout,returned,invalid = evaluation(rows)
    return {"quote":quote["quote"],"events":[view(row) for row in rows],"quarantined":invalid,
            "checkout":view(checkout) if checkout else None,"effective_return":view(returned) if returned else None}


def review_lane(conn,body,role=None):
    lane = enum(body,'lane',LANES)
    as_of = timestamp(body,'as_of')
    limit = integer({**body,'limit':body.get('limit',15)},'limit',1,50)
    rows = conn.execute(
        'SELECT * FROM equipment_events WHERE lane=? AND seen_at<=? AND late=1 '
        'ORDER BY seen_at DESC,seq DESC LIMIT ?',(lane,as_of,limit),
    )
    result = []
    for event in rows:
        row = dict(event)
        anchor = find(conn,row['anchor']) if row['anchor'] else None
        reason = None
        if row['anchor']:
            reason = verify_anchor(row,anchor) if anchor and anchor['seen_at']<=as_of else 'anchor_unseen'
        result.append({**view(row),'scope_issue':reason})
    return {'lane':lane,'as_of':stamp(as_of),'late_arrivals':result}
