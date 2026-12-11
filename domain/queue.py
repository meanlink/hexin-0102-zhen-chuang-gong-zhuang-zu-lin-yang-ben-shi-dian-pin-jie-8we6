"""Counter queue readings and rental quotes with late wait-time reviews.

Tickets register a wait the way the desk reads it: either whole seconds or
fractional minutes that land on a whole second. Quotes snapshot the freshest
ticket already visible at exposure time, so later tickets can never rewrite an
earlier quote. A shift lead can later attach the measured truth to a quote; the
original ticket and seconds stay frozen and only the review carries the bias.
"""
from decimal import Decimal, InvalidOperation

from domain.fields import code, fail, stamp, timestamp

FRESH_WINDOW_SECONDS = 120
MAX_WAIT_SECONDS = 86400
SIGNER_PATTERN_LIMIT = 40
TICKET_FIELDS = ("depot", "wait_seconds", "measured_at", "registered_at", "signer_count")


def numeric_wait(value, unit):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        fail(f"{unit} must be a finite number")
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        fail(f"{unit} must be a finite number")
    if not amount.is_finite():
        fail(f"{unit} must be a finite number")
    if amount < 0 or amount > MAX_WAIT_SECONDS:
        fail(f"{unit} must stay between 0 and {MAX_WAIT_SECONDS} seconds")
    seconds = amount * 60 if unit.endswith("minutes") else amount
    whole = seconds.to_integral_value()
    if seconds != whole:
        fail("Fractional minutes must convert to a whole second")
    return int(whole)


def wait_seconds(body):
    has_minutes = "wait_minutes" in body
    has_seconds = "wait_seconds" in body
    if has_minutes == has_seconds:
        fail("Provide exactly one of wait_minutes or wait_seconds", "invalid_input", 400)
    if has_minutes:
        return numeric_wait(body["wait_minutes"], "wait_minutes")
    value = body["wait_seconds"]
    if isinstance(value, bool) or type(value) is not int or not 0 <= value <= MAX_WAIT_SECONDS:
        fail(f"wait_seconds must be an integer between 0 and {MAX_WAIT_SECONDS}")
    return value


def signers(body):
    value = body.get("signers")
    if not isinstance(value, list) or not 1 <= len(value) <= 2:
        fail("signers must list one or two uppercase identifiers")
    cleaned = []
    for name in value:
        if not isinstance(name, str) or not 1 <= len(name) <= SIGNER_PATTERN_LIMIT \
                or not all(ch.isalnum() or ch == "-" for ch in name) \
                or not name[0].isalpha() or name != name.upper():
            fail("Each signer must be an uppercase source identifier")
        if name in cleaned:
            fail("signers cannot be listed twice")
        cleaned.append(name)
    return cleaned


def ticket_row(conn, ticket):
    row = conn.execute("SELECT * FROM queue_tickets WHERE ticket=?", (ticket,)).fetchone()
    if not row:
        fail(f"Unknown queue ticket {ticket}", "ticket_missing", 404)
    return dict(row)


def register_ticket(conn, body, role=None):
    ticket = code(body, "ticket")
    depot = code(body, "depot")
    seconds = wait_seconds(body)
    measured, registered = timestamp(body, "measured_at"), timestamp(body, "registered_at")
    witnesses = signers(body)
    if registered < measured:
        fail("A queue ticket cannot be registered before it was measured", "ticket_chronology", 409)
    incoming = (depot, seconds, measured, registered, len(witnesses))
    old = conn.execute(
        f"SELECT {', '.join(TICKET_FIELDS)} FROM queue_tickets WHERE ticket=?", (ticket,),
    ).fetchone()
    if old:
        if tuple(old) != incoming:
            fail("Queue ticket id was reused with different contents", "ticket_identity", 409)
        return view_ticket(ticket_row(conn, ticket), deduplicated=True)
    cursor = conn.execute(
        "INSERT INTO queue_tickets(ticket,depot,wait_seconds,measured_at,registered_at,signer_count) "
        "VALUES(?,?,?,?,?,?)",
        (ticket, *incoming),
    )
    return view_ticket({**dict(zip(TICKET_FIELDS, incoming)), "seq": cursor.lastrowid,
                        "ticket": ticket})


def freshest_ticket(conn, depot, offered_at):
    return conn.execute(
        "SELECT * FROM queue_tickets WHERE depot=? AND registered_at<=? "
        "AND (signer_count=2 OR (?-measured_at)<=?) "
        "ORDER BY measured_at DESC,registered_at DESC,ticket LIMIT 1",
        (depot, offered_at, offered_at, FRESH_WINDOW_SECONDS),
    ).fetchone()


def open_quote(conn, body, role=None):
    quote, depot = code(body, "quote"), code(body, "depot")
    offered_at = timestamp(body, "offered_at")
    if conn.execute("SELECT 1 FROM queue_quotes WHERE quote=?", (quote,)).fetchone():
        fail("Queue quote id was already issued", "quote_identity", 409)
    chosen = freshest_ticket(conn, depot, offered_at)
    if chosen is None:
        fail("No valid queue ticket was visible at the depot before this quote",
             "no_valid_ticket", 409)
    conn.execute(
        "INSERT INTO queue_quotes(quote,depot,ticket,wait_seconds,offered_at,registered_seq) "
        "VALUES(?,?,?,?,?,?)",
        (quote, depot, chosen["ticket"], chosen["wait_seconds"], offered_at, chosen["seq"]),
    )
    return view_quote(conn, quote)


def review_view(row):
    if row is None:
        return {"status": "pending"}
    return {"status": row["status"], "actual_seconds": row["actual_seconds"],
            "recorded_at": stamp(row["recorded_at"]),
            "wait_bias_seconds": row["wait_bias_seconds"]}


def view_quote(conn, quote):
    row = conn.execute(
        "SELECT q.quote,q.depot,q.ticket,q.wait_seconds,q.offered_at,r.actual_seconds,"
        "r.recorded_at,(q.wait_seconds-coalesce(r.actual_seconds,q.wait_seconds)) AS wait_bias_seconds,"
        "CASE WHEN r.quote IS NULL THEN 'pending' "
        "WHEN r.actual_seconds=q.wait_seconds THEN 'exact' "
        "WHEN r.actual_seconds<q.wait_seconds THEN 'over' ELSE 'under' END AS status "
        "FROM queue_quotes q LEFT JOIN queue_reviews r USING(quote) WHERE q.quote=?",
        (quote,),
    ).fetchone()
    if not row:
        fail(f"Unknown queue quote {quote}", "queue_quote_missing", 404)
    detail = dict(row)
    return {"quote": detail["quote"], "depot": detail["depot"], "ticket": detail["ticket"],
            "wait_seconds": detail["wait_seconds"], "offered_at": stamp(detail["offered_at"]),
            "review": review_view(detail if detail["recorded_at"] is not None else None)}


def lookup_quote(conn, body, role=None):
    return view_quote(conn, code(body, "quote"))


def record_review(conn, body, role=None):
    quote = code(body, "quote")
    if not conn.execute("SELECT 1 FROM queue_quotes WHERE quote=?", (quote,)).fetchone():
        fail(f"Unknown queue quote {quote}", "queue_quote_missing", 404)
    has_minutes = "actual_minutes" in body
    has_seconds = "actual_seconds" in body
    if has_minutes == has_seconds:
        fail("Provide exactly one of actual_minutes or actual_seconds", "invalid_input", 400)
    if has_minutes:
        actual = numeric_wait(body["actual_minutes"], "actual_minutes")
    elif type(body["actual_seconds"]) is not int or not 0 <= body["actual_seconds"] <= MAX_WAIT_SECONDS:
        fail(f"actual_seconds must be an integer between 0 and {MAX_WAIT_SECONDS}")
    else:
        actual = body["actual_seconds"]
    recorded_at = timestamp(body, "recorded_at")
    if conn.execute("SELECT 1 FROM queue_reviews WHERE quote=?", (quote,)).fetchone():
        fail("This queue quote was already reviewed", "duplicate_review", 409)
    conn.execute("INSERT INTO queue_reviews(quote,actual_seconds,recorded_at) VALUES(?,?,?)",
                 (quote, actual, recorded_at))
    return view_quote(conn, quote)


def view_ticket(row, deduplicated=False):
    return {"ticket": row["ticket"], "depot": row["depot"],
            "wait_seconds": row["wait_seconds"],
            "measured_at": stamp(row["measured_at"]),
            "registered_at": stamp(row["registered_at"]),
            "signer_count": row["signer_count"], "deduplicated": deduplicated}
