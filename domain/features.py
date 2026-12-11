"""Point-in-time snapshots over a versioned reading catalog."""
from domain.fields import code, enum, fail, integer, stamp, text, timestamp
from domain.rentals import quote_row

METRICS = {
    "asset_turns":("asset","max_asset_age"),
    "depot_queue":("depot","max_depot_age"),
    "crew_returns":("crew","max_crew_age"),
}
NORMALIZERS = {
    "asset_turns":{"count":1},
    "depot_queue":{"seconds":1,"minutes":60},
    "crew_returns":{"count":1},
}
LIMITS = {"count":10000000,"minutes":1440,"seconds":86400}


def profile(conn,version):
    row = conn.execute("SELECT * FROM feature_contracts WHERE version=?",(version,)).fetchone()
    if not row:
        fail("Unknown feature contract","contract_missing",404)
    description = dict(row)
    description["compatibility"] = [dict(rule) for rule in conn.execute(
        "SELECT metric,producer_version,unit,factor FROM feature_units WHERE contract=? "
        "ORDER BY metric,producer_version,unit",(version,),
    )]
    return description


def activate(conn,body,role=None):
    version = integer(body,"version",1,1000000)
    start = timestamp(body,"active_from")
    note = text(body,"publication_note",low=12)
    spans = (integer(body,"max_depot_age",60,86400),integer(body,"max_asset_age",60,604800),
             integer(body,"max_crew_age",60,2592000))
    minimum = integer(body,"min_usable",1,len(METRICS))
    last = conn.execute("SELECT * FROM feature_contracts ORDER BY version DESC LIMIT 1").fetchone()
    if version!=(last["version"]+1 if last else 1) or (last and start<=last["active_from"]):
        fail("Feature contract versions and activation times must move forward","contract_order",409)
    quote = conn.execute("SELECT max(offered_at) FROM quote_exposures").fetchone()[0]
    if quote is not None and start<=quote:
        fail("Contract activation would change a recorded quote's interpretation","contract_backdate",409)
    rules = body.get("compatibility")
    if not isinstance(rules,list) or not 3<=len(rules)<=24 or not all(isinstance(item,dict) for item in rules):
        fail("Compatibility requires an array of 3 to 24 metric rules")
    converted = set()
    for rule in rules:
        metric = enum(rule,"metric",tuple(METRICS))
        unit = enum(rule,"unit",tuple(NORMALIZERS[metric]))
        producer = integer(rule,"producer_version",1,1000000)
        item = (metric,producer,unit,NORMALIZERS[metric][unit])
        if item in converted:
            fail("Duplicate producer and unit rule","duplicate_rule",409)
        converted.add(item)
    if {row[0] for row in converted} != set(METRICS):
        fail("Every feature must have a producer mapping","missing_metric",409)
    conn.execute("INSERT INTO feature_contracts VALUES(?,?,?,?,?,?,?)",(version,start,note,*spans,minimum))
    conn.executemany("INSERT INTO feature_units VALUES(?,?,?,?,?)",
                     ((version,*rule) for rule in sorted(converted)))
    return profile(conn,version)


def add_point(conn,body,role=None):
    ref = code(body,"point_ref")
    metric = enum(body,"metric",tuple(METRICS))
    subject = code(body,"subject")
    producer = integer(body,"producer_version",1,1000000)
    unit = enum(body,"unit",tuple(LIMITS))
    number = integer(body,"raw_value",0,LIMITS[unit])
    occurred,seen = (timestamp(body,name) for name in ("measured_at","visible_at"))
    quality = enum(body,"reliability",("usable","suspect"))
    if occurred>seen:
        fail("Observation cannot precede measurement","visibility_order",409)
    values = (metric,subject,producer,number,unit,occurred,seen,quality)
    old = conn.execute(
        "SELECT seq,metric,subject,producer_version,raw_value,unit,measured_at,visible_at,reliability "
        "FROM feature_points WHERE point_ref=?",(ref,),
    ).fetchone()
    if old:
        if tuple(old)[1:]!=values:
            fail("Feature point id was reused with different contents","point_identity",409)
        return {"point_ref":ref,"seq":old["seq"],"deduplicated":True}
    cursor = conn.execute(
        "INSERT INTO feature_points(point_ref,metric,subject,producer_version,raw_value,unit,measured_at,"
        "visible_at,reliability) VALUES(?,?,?,?,?,?,?,?,?)",(ref,*values),
    )
    return {"point_ref":ref,"seq":cursor.lastrowid,"deduplicated":False}


def newest_point(conn,metric,subject,quote):
    row = conn.execute(
        "SELECT * FROM feature_points WHERE metric=? AND subject=? AND seq<=? AND measured_at<=? AND visible_at<=? "
        "ORDER BY measured_at DESC,visible_at DESC,seq DESC LIMIT 1",
        (metric,subject,quote["feature_cut"],quote["offered_at"],quote["offered_at"]),
    ).fetchone()
    return dict(row) if row else None


def point_value(point,max_age,offered_at,compatible):
    if not point:
        return {"value":None,"status":"missing"}
    evidence = {"point_ref":point["point_ref"],"producer_version":point["producer_version"],
                "measured_at":stamp(point["measured_at"]),"visible_at":stamp(point["visible_at"])}
    if point["reliability"]!="usable":
        return {**evidence,"value":None,"status":"suspect"}
    if offered_at-point["measured_at"]>max_age:
        return {**evidence,"value":None,"status":"stale"}
    factor = compatible.get((point["metric"],point["producer_version"],point["unit"]))
    if factor is None:
        return {**evidence,"value":None,"status":"incompatible"}
    return {**evidence,"value":point["raw_value"]*factor,"status":"usable",
            "canonical_unit":"seconds" if point["metric"]=="depot_queue" else "count"}


def projection(conn,quote):
    contract = profile(conn,quote["contract"])
    compatible = {(row["metric"],row["producer_version"],row["unit"]):row["factor"]
                  for row in contract["compatibility"]}
    values = {
        metric:point_value(newest_point(conn,metric,quote[subject],quote),
                           contract[ttl],quote["offered_at"],compatible)
        for metric,(subject,ttl) in METRICS.items()
    }
    satisfied = sum(value["status"]=="usable" for value in values.values())
    vector = {
        "asset_class":quote["asset_class"],
        "listed_cents":quote["listed_cents"],
        "planned_minutes":quote["rental_minutes"],
        "pickup_channel":quote["pickup_channel"],
        "depot_queue_seconds":values["depot_queue"]["value"],
        "asset_turns":values["asset_turns"]["value"],
        "crew_returns":values["crew_returns"]["value"],
    }
    return {"quote":quote["quote"],"contract":quote["contract"],"feature_cut":quote["feature_cut"],
            "as_of":stamp(quote["offered_at"]),"values":values,"model_inputs":vector,"usable":satisfied,
            "adequate":satisfied>=contract["min_usable"]}


def quote_features(conn,body,role=None):
    return projection(conn,quote_row(conn,code(body,"quote")))


def profile_history(conn,body,role=None):
    versions = [row[0] for row in conn.execute('SELECT version FROM feature_contracts ORDER BY version')]
    timeline = []
    old_rules = set()
    for version in versions:
        contract = profile(conn,version)
        rules = {(item['metric'],item['producer_version'],item['unit']) for item in contract['compatibility']}
        timeline.append({
            'version':version,
            'active_from':stamp(contract['active_from']),
            'publication_note':contract['publication_note'],
            'added_rules':sorted(rules-old_rules),
            'removed_rules':sorted(old_rules-rules),
        })
        old_rules = rules
    return {'contracts':timeline}
