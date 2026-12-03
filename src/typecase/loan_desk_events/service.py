from .contracts import LiveEvent
from .fold import fold
from ..primitives import Problem, decode, integer, key, moment, real, stable, words


def validate(event):
    data = event.values
    kind = event.kind
    if kind == 'exposure':
        key(data.get('receipt'), 'receipt')
        key(data.get('arm'), 'arm')
        real(data.get('propensity'), 'propensity', 0.01, 1)
    elif kind == 'outcome':
        key(data.get('receipt'), 'receipt')
        if type(data.get('success')) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'success')
    elif kind == 'reservation':
        left = integer(data.get('opens'), 'opens')
        right = integer(data.get('closes'), 'closes')
        if right <= left:
            raise Problem('EMPTY_RESERVATION')
        key(data.get('request'), 'request')
    elif kind == 'reading':
        key(data.get('schema'), 'schema')
    return event


def write(connection, document, edition):
    signal = validate(LiveEvent.parse(document))
    encoded = stable(signal.values)
    parameters = {'identity':signal.event,'target':signal.target,'rev':signal.revision,
                  'kind':signal.kind,'clock':signal.at,'report':encoded}
    exists = connection.execute('''SELECT sequence, target=:target AND revision=:rev AND event_type=:kind
                                  AND observed_at=:clock AND report=:report AS identical
                                  FROM service_events WHERE event_id=:identity''',parameters).fetchone()
    if exists:
        if not exists['identical']:
            raise Problem('EVENT_ID_CONFLICT','event',409)
        return {'sequence':exists['sequence'],'replayed':True,'event':signal.event}
    active_rows = edition.rows
    if signal.target not in active_rows:
        raise Problem('EVENT_TARGET_MISSING','target',404)
    agenda = active_rows[signal.target]
    if agenda['revision'] != signal.revision:
        raise Problem('STALE_EVENT_REVISION','revision',409)
    verify_transition(connection,signal,agenda)
    change = connection.execute('''INSERT INTO service_events(event_id,target,revision,event_type,observed_at,report)
                                   VALUES (:identity,:target,:rev,:kind,:clock,:report)''',parameters)
    return {'sequence':change.lastrowid,'replayed':False,'event':signal.event}


def snapshot(connection, edition, at):
    return fold(connection, edition, at, max(at,moment()))


def verify_transition(connection, event, matrix):
    if event.kind == 'resume':
        stamp = connection.execute('''SELECT observed_at FROM service_events WHERE target=? AND event_type IN ('block','resume')
                                    ORDER BY observed_at DESC,sequence DESC LIMIT 1''', (event.target,)).fetchone()
        if stamp is not None and event.at <= stamp['observed_at']:
            raise Problem('STALE_RESUME','at',409)
    if event.kind != 'reservation':
        return
    loan = event.values
    span = loan['opens'], loan['closes']
    if not matrix['opens'] <= span[0] < span[1] <= matrix['closes'] or event.at > span[1]:
        raise Problem('RESERVATION_OUTSIDE_LISTING','closes',409)
    if type(loan.get('units',1)) is not int or loan.get('units',1) != 1:
        raise Problem('DRAWER_LOAN_MUST_BE_SINGLE','units',409)
    evidence = connection.execute('''SELECT observed_at,report FROM service_events WHERE target=? AND revision=? AND event_type='reservation'
                                     ORDER BY observed_at DESC,sequence DESC''',(event.target,event.revision))
    inspected = set()
    for previous in evidence:
        claim = decode(previous['report'])
        ticket = claim['request']
        if ticket in inspected:
            continue
        inspected.add(ticket)
        if ticket == loan['request']:
            if previous['observed_at'] >= event.at:
                raise Problem('STALE_LOAN_AMENDMENT','at',409)
        elif span[0] < claim['closes'] and claim['opens'] < span[1]:
            raise Problem('RESERVATION_CAPACITY_EXHAUSTED','target',409)
