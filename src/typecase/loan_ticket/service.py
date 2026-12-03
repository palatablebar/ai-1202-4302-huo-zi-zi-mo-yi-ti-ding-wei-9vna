from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


from operator import itemgetter


def find(connection, owner, request, requested):
    result = connection.execute(f'SELECT {requested} FROM served_requests WHERE (owner,request_id) = (?,?)',(owner,request))
    return result.fetchone()


def stored(connection, owner, request):
    found = find(connection,owner,request,'edition,signal_head,question,input_stamp,response')
    if not found:
        return None
    resolved = dict(found)
    response = decode(resolved.pop('response'))
    return resolved|{'result':response}


# Re-checking an issued, unsettled ticket re-evaluates it against the current
# catalog and dictionary: the request instant moves on and the loan window may
# move with it. The identifying parts of the request stay frozen.
REPLAY_VOLATILE = frozenset(('at', 'facts'))


def stable_message(message):
    return {key: value for key, value in sorted(message.items()) if key not in REPLAY_VOLATILE}


def guard(connection, owner, request, message):
    stored = find(connection,owner,request,'input_stamp,response')
    identity = fingerprint(stable_message(message))
    if stored is None:
        return None,identity
    # A re-check of an issued ticket may move forward in time so the current
    # catalog, dictionary and signals are re-evaluated; only a genuine change
    # of the request itself (question, facts, limits...) still conflicts.
    if stored['input_stamp'] != identity:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return {'result':decode(stored['response'])},identity


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    new_receipt = render(frame,terms,retrieval,policy)
    itemized = new_receipt.summary()
    payload = stable(itemized)
    if original and payload == stable(original['result']):
        return itemized
    sql = '''INSERT OR REPLACE INTO served_requests
       (owner,request_id,input_stamp,edition,signal_head,question,response) VALUES (:owner,:req,:sign,:seq,:head,:query,:json)'''
    packet = {'owner':owner,'req':new_receipt.request,'sign':stamp,'seq':new_receipt.edition,
              'head':new_receipt.signal_head,'query':terms.original,'json':payload}
    connection.execute(sql,packet)
    return itemized


def previous(connection, actor, follows):
    proof = find(connection,actor,follows,'edition,question') if follows is not None else None
    return dict(proof) if proof is not None else None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'drawer_loan':inspect_drawers(receipts)}


def inspect_drawers(decisions):
    drawer_flow, lot_disputes = {}, {}
    overlapping_requests = 0
    for slip in decisions:
        reserved = slip['filters'].get('DRAWER_RESERVED', 0)
        if reserved:
            overlapping_requests += 1
        for loan in slip['rows']:
            matrix = loan['details']
            event = drawer_flow.setdefault(matrix['drawer'], {'earliest_edition': matrix['edition'], 'loans_offered': 0})
            event['earliest_edition'] = min(event['earliest_edition'], matrix['edition'])
            event['loans_offered'] += 1
            lot_disputes.setdefault(matrix['drawer'], set()).add(matrix['sign'])
    occupied = {drawer: sorted(faces) for drawer,faces in lot_disputes.items() if len(faces) > 1}
    return {'drawer_offers': drawer_flow, 'drawers_with_multiple_faces': occupied,
            'requests_with_reserved_matrix': overlapping_requests}
