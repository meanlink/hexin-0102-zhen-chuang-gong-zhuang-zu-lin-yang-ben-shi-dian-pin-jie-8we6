"""Freeze trainable sample batches and track later corrections without rewriting history."""
from collections import Counter
from hashlib import sha256
import json

from domain import labeler
from domain.fields import code, fail, integer, stamp, text, timestamp
from domain.rentals import quote_row


def encode(record):
    return json.dumps(record,ensure_ascii=False,separators=(",",":"),sort_keys=True,allow_nan=False)


def cut_args(body):
    lower,upper,as_of = (timestamp(body,key) for key in ("offered_from","offered_until","as_of"))
    if not lower<upper<=as_of or upper-lower>31*86400:
        fail("Export exposures need a nonempty window of at most 31 days, closed by the as-of clock",
             "export_window",409)
    return lower,upper,as_of


def cohort(conn,lower,upper):
    rows = conn.execute(
        "SELECT q.*,r.asset,r.depot,r.crew,r.asset_class,r.request_at,r.state,r.canceled_at "
        "FROM quote_exposures q JOIN rental_requests r USING(rental) WHERE q.offered_at>=? AND q.offered_at<? "
        "ORDER BY q.offered_at,q.quote LIMIT 1201",(lower,upper),
    ).fetchall()
    if len(rows)>1200:
        fail("Reduce the quote exposure interval below 1201 records","export_too_wide",409)
    return [dict(row) for row in rows]


def prepared(conn,lower,upper,as_of):
    cut = labeler.snapshot(conn,as_of)
    contents = [labeler.sample(conn,quote,cut) for quote in cohort(conn,lower,upper)]
    summary = Counter(row["state"] for row in contents)
    kept = [row for row in contents if row["state"]=="ready"]
    sources = {lane:value["generation"] if value else 0 for lane,value in cut["lanes"].items()}
    payload = {
        "offered_from":stamp(lower),"offered_until":stamp(upper),"as_of":stamp(as_of),
        "event_cut":cut["event_cut"],"watermark_generations":sources,"status_counts":dict(summary),
        "sample_count":len(kept),"samples":kept,
    }
    return {**payload,"digest":sha256(encode(payload).encode()).hexdigest()}


def preview(conn,body,role=None):
    return prepared(conn,*cut_args(body))


def export_row(conn,key):
    row = conn.execute("SELECT * FROM sample_exports WHERE export=?",(key,)).fetchone()
    if not row:
        fail("Unknown sample export","export_missing",404)
    return dict(row)


def header(row):
    return {**row,**{key:stamp(row[key]) for key in ("as_of","offered_from","offered_until")}}


def freeze(conn,body,role=None):
    key = code(body,"export")
    guard = text(body,"expected_digest",low=64,high=64)
    owner = text(body,"owner_ref",low=8)
    lower,upper,as_of = cut_args(body)
    manifest = prepared(conn,lower,upper,as_of)
    if guard!=manifest["digest"]:
        fail("Feature or label inputs changed after preview","sample_digest_changed",409)
    if not manifest["samples"]:
        fail("No trainable samples at this watermark","empty_export",409)
    gen = manifest["watermark_generations"]
    conn.execute("INSERT INTO sample_exports VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (key,as_of,lower,upper,manifest["event_cut"],guard,owner,gen["dispatch"],gen["returns"],
                  manifest["sample_count"]))
    conn.executemany("INSERT INTO sample_rows VALUES(?,?,?,?,?,?,?,?,?)",
        ((key,row["quote"],row["contract"],row["label"],row["label_reason"],row["checkout"],row["return_event"],
          encode(row["features"]),encode(row["label_evidence"])) for row in manifest["samples"]))
    return {"export":header(export_row(conn,key)),"status_counts":manifest["status_counts"]}


def export_records(conn,key):
    return [dict(row) for row in conn.execute("SELECT * FROM sample_rows WHERE export=? ORDER BY quote",(key,))]


def download(conn,body,role=None):
    key = code(body,"export")
    result = export_row(conn,key)
    rows = []
    for row in export_records(conn,key):
        features = json.loads(row.pop("feature_body"))
        evidence = json.loads(row.pop("label_body"))
        rows.append({**row,"features":features,"label_evidence":evidence})
    return {"manifest":header(result),"records":rows}


def difference(conn,body,role=None):
    left,right = (code(body,key) for key in ("previous","current"))
    old,new = export_row(conn,left),export_row(conn,right)
    interval = ("offered_from","offered_until")
    if any(old[key]!=new[key] for key in interval) or old["as_of"]>new["as_of"]:
        fail("Compare the same exposures in forward as-of order","export_cohort_mismatch",409)
    earlier = {row["quote"]:row for row in export_records(conn,left)}
    later = {row["quote"]:row for row in export_records(conn,right)}
    changes = []
    for key in sorted(earlier.keys() & later.keys()):
        original,current = earlier[key],later[key]
        check = ("label","label_reason","checkout","return_event","feature_body")
        if all(original[field]==current[field] for field in check):
            continue
        changes.append({
            "quote":key,"from_label":original["label"],"to_label":current["label"],
            "from_return":original["return_event"],"to_return":current["return_event"],
            "same_features":original["feature_body"]==current["feature_body"],
        })
    return {"previous":left,"current":right,"changes":changes,"added":sorted(later.keys()-earlier.keys()),
            "removed":sorted(earlier.keys()-later.keys())}


def detect_drift(conn):
    last = conn.execute("SELECT * FROM sample_exports ORDER BY as_of DESC,export DESC LIMIT 1").fetchone()
    if not last:
        return
    seen = conn.execute("SELECT max(seen_at) FROM equipment_events").fetchone()[0]
    watermark = conn.execute("SELECT max(observed_at) FROM lane_watermarks").fetchone()[0]
    cut = labeler.snapshot(conn,max(last["as_of"],seen or 0,watermark or 0))
    existing = {row["quote"] for row in conn.execute("SELECT quote FROM drift_reports WHERE export=?",(last["export"],))}
    for trained in export_records(conn,last["export"]):
        key = trained["quote"]
        candidate = labeler.sample(conn,quote_row(conn,key),cut)
        changed = candidate["state"]=="ready" and candidate["label"]!=trained["label"]
        if changed:
            conn.execute(
                "INSERT INTO drift_reports VALUES(?,?,?,?,?,?) ON CONFLICT(export,quote) DO UPDATE SET "
                "proposed_label=excluded.proposed_label,proposed_return=excluded.proposed_return,event_cut=excluded.event_cut",
                (last["export"],key,trained["label"],candidate["label"],candidate["return_event"],cut["event_cut"]),
            )
        elif key in existing:
            conn.execute("DELETE FROM drift_reports WHERE export=? AND quote=?",(last["export"],key))


def corrections(conn,body,role=None):
    key = code(body,"export")
    export_row(conn,key)
    rows = [dict(row) for row in conn.execute("SELECT * FROM drift_reports WHERE export=? ORDER BY quote",(key,))]
    return {"export":key,"pending_drift":rows}


def training_matrix(conn,body,role=None):
    key = code(body,'export')
    record = export_row(conn,key)
    rows = export_records(conn,key)
    revisions = sorted({row['contract'] for row in rows})
    if body.get('contract') is not None:
        version = integer(body,'contract',1,1000000)
        if version not in revisions:
            fail('This export has no sample under that contract','contract_not_exported',404)
    elif len(revisions)!=1:
        fail('Choose the feature contract for this training matrix','mixed_contracts',409)
    else:
        version = revisions[0]
    selected = [row for row in rows if row['contract']==version]
    features = [json.loads(row['feature_body'])['model_inputs'] for row in selected]
    return {
        'export':key,'export_digest':record['digest'],'contract':version,
        'quote_order':[row['quote'] for row in selected],
        'features':features,
        'targets':[row['label'] for row in selected],
    }
