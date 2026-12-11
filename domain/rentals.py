"""Register a rental request and persist what the kiosk knew at quote exposure."""
from domain.fields import code, enum, fail, integer, stamp, text, timestamp


def rental_row(conn,key):
    row = conn.execute("SELECT * FROM rental_requests WHERE rental=?",(key,)).fetchone()
    if not row:
        fail(f"Unknown rental request {key}","rental_missing",404)
    return dict(row)


def quote_row(conn,key):
    row = conn.execute(
        "SELECT q.*,r.asset,r.depot,r.crew,r.asset_class,r.request_at,r.state,r.canceled_at "
        "FROM quote_exposures q JOIN rental_requests r USING(rental) WHERE q.quote=?",(key,),
    ).fetchone()
    if not row:
        fail(f"Unknown quote exposure {key}","quote_missing",404)
    return dict(row)


def create_request(conn,body,role=None):
    key = code(body,"rental")
    depot,crew,asset = (code(body,name) for name in ("depot","crew","asset"))
    classification = enum(body,"asset_class",("platform","ladder","tower"))
    opened = timestamp(body,"request_at")
    reference = code(body,"request_ref")
    conn.execute("INSERT INTO rental_requests VALUES(?,?,?,?,?,?,?,'open',NULL,NULL)",
                 (key,depot,crew,asset,classification,opened,reference))
    return rental_row(conn,key)


def effective_contract(conn,at):
    row = conn.execute(
        "SELECT * FROM feature_contracts WHERE active_from<=? ORDER BY version DESC LIMIT 1",(at,),
    ).fetchone()
    if not row:
        fail("No feature contract was effective at offer time","contract_not_live",409)
    return dict(row)


def expose(conn,body,role=None):
    key,rental = code(body,"quote"),code(body,"rental")
    party = rental_row(conn,rental)
    listed = integer(body,"listed_cents",0,100000000)
    length = integer(body,"rental_minutes",30,10080)
    via = enum(body,"pickup_channel",("desk","qr","account"))
    start,expires = (timestamp(body,name) for name in ("offered_at","expires_at"))
    expected = integer(body,"contract",1,1000000)
    if start<party["request_at"] or expires<=start or expires-start>7*86400:
        fail("The quotation must follow the rental request and expire within seven days","quote_envelope",409)
    if party["state"]=="canceled":
        fail("Cannot expose a quote on a canceled request","rental_canceled",409)
    contract = effective_contract(conn,start)
    if contract["version"]!=expected:
        fail(f"Expected feature version {expected}, effective version {contract['version']}","contract_conflict",409)
    checkout = conn.execute("SELECT event_ref FROM equipment_events WHERE rental=? AND kind='checkout'",(rental,)).fetchone()
    if checkout:
        fail("New quotations are closed after the handoff","handoff_started",409)
    fingerprint = conn.execute("SELECT coalesce(max(seq),0) FROM feature_points").fetchone()[0]
    conn.execute("INSERT INTO quote_exposures VALUES(?,?,?,?,?,?,?,?,?)",
                 (key,rental,expected,start,expires,length,fingerprint,listed,via))
    return quote_row(conn,key)


def cancel_request(conn,body,role=None):
    key = code(body,"rental")
    note = text(body,"reason",low=12)
    halted = timestamp(body,"canceled_at")
    row = rental_row(conn,key)
    if row["state"]=="canceled":
        fail("Rental was already canceled","rental_canceled",409)
    if halted<row["request_at"]:
        fail("Cancellation predates this request","cancel_before_request",409)
    active = conn.execute(
        "SELECT event_ref FROM equipment_events WHERE rental=? AND kind='checkout'",(key,),
    ).fetchone()
    if active:
        fail("Use equipment return events to close a handed-off rental","handoff_started",409)
    newest = conn.execute("SELECT max(offered_at) FROM quote_exposures WHERE rental=?",(key,)).fetchone()[0]
    if newest is not None and halted<newest:
        fail("Cancellation cannot precede an already recorded quote exposure","cancel_before_offer",409)
    conn.execute("UPDATE rental_requests SET state='canceled',canceled_at=?,cancel_note=? WHERE rental=?",
                 (halted,note,key))
    return rental_row(conn,key)


def quote_history(conn,body,role=None):
    key = code(body,"rental")
    order = rental_row(conn,key)
    proposals = [dict(row) for row in conn.execute(
        "SELECT * FROM quote_exposures WHERE rental=? ORDER BY offered_at,quote",(key,),
    )]
    for proposal in proposals:
        proposal["offered_at"] = stamp(proposal["offered_at"])
        proposal["expires_at"] = stamp(proposal["expires_at"])
    chosen = conn.execute(
        "SELECT quote,event_ref FROM equipment_events WHERE rental=? AND kind='checkout'",(key,),
    ).fetchone()
    return {"request":order,"exposures":proposals,"accepted":dict(chosen) if chosen else None}


def enforce_scope(quote,rental,asset,event_at):
    if (quote["rental"],quote["asset"])!=(rental,asset):
        fail("Quote, rental and asset identify different checkouts","event_scope",409)
    if event_at<quote["offered_at"]:
        fail("Equipment event precedes its quote exposure","event_before_quote",409)
    if quote["state"]=="canceled" and quote["canceled_at"]<=event_at:
        fail("Equipment event follows cancellation","rental_canceled",409)
