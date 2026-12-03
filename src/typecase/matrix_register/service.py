from .contracts import ImportRequest
from .manifest import review_rows
from ..primitives import Problem, decode, fingerprint, stable


def register(connection, message, policy, market):
    shipment = ImportRequest.read(message)
    stamp = fingerprint(shipment.rows)
    found = connection.execute('SELECT stamp,envelope FROM freight_inbox WHERE batch=?', (shipment.batch,)).fetchone()
    if found is not None:
        if found['stamp'] != stamp:
            raise Problem('IMPORT_ID_CONFLICT', 'batch', 409)
        original = decode(found['envelope'])
        return describe(shipment.batch, original, replayed=True)
    selected, quarantined = review_rows(shipment.rows, policy, market)
    envelope = {'rows': selected, 'quarantine': quarantined}
    connection.execute('INSERT INTO freight_inbox VALUES (?,?,?)', (shipment.batch, stamp, stable(envelope)))
    return describe(shipment.batch, envelope, replayed=False)


def get(connection, batch):
    record = connection.execute('SELECT envelope FROM freight_inbox WHERE batch=?', (batch,)).fetchone()
    if record is None:
        raise Problem('IMPORT_MISSING', 'batch', 404)
    return decode(record['envelope'])


def describe(batch, envelope, replayed):
    return {
        'batch': batch,
        'accepted': len(envelope['rows']),
        'quarantine': envelope['quarantine'],
        'replayed': replayed,
    }
