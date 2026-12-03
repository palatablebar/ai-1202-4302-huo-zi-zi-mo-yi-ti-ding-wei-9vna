from decimal import Decimal
import unicodedata

from .contracts import allow, refuse
from ..primitives import Problem


def collision(windows, start, stop):
    current_loans = {}
    for window in windows:
        previous = current_loans.get(window['request'])
        if previous is None or window.get('at',0) >= previous.get('at',0):
            current_loans[window['request']] = window
    clashes = [window for window in current_loans.values() if window['opens'] < stop and start < window['closes']]
    return min(clashes, key=lambda hold: (hold['closes'],hold['request']), default=None)


def evaluate(hits, requirements, frame, states, intent):
    if requirements.closes <= requirements.opens:
        raise Problem('EMPTY_LOAN_WINDOW')
    approved, denied = [], []
    gravity = Decimal(str(requirements.height_mm))
    slack = Decimal(str(requirements.height_slack))
    for hit in hits:
        row = hit.row
        properties = row['fields']
        raw_face = properties['face']
        if len(unicodedata.normalize('NFC', raw_face)) != 1:
            denied.append(refuse(hit, 'NOT_A_SINGLE_GLYPH'))
            continue
        if properties['orientation'] != requirements.orientation or properties['series'] != requirements.series:
            denied.append(refuse(hit, 'FACE_ORIENTATION_MISMATCH'))
            continue
        deviation = abs(Decimal(str(properties['height_mm'])) - gravity)
        if deviation > slack or properties['edition_year'] > requirements.before_year:
            denied.append(refuse(hit, 'HEAD_HEIGHT_OR_EDITION_MISMATCH', delta_mm=str(deviation)))
            continue
        status = states.get(row['key'])
        conflict = collision(status.reservations if status else (), requirements.opens, requirements.closes)
        if conflict is not None:
            denied.append(refuse(hit, 'DRAWER_RESERVED', frees_at=conflict['closes']))
            continue
        if requirements.opens < frame.at or requirements.closes > row['closes']:
            denied.append(refuse(hit, 'LOAN_OUTSIDE_CATALOG_WINDOW'))
            continue
        approved.append(allow(hit, 'DRAWER_MATCH', -float(deviation), sign=raw_face, drawer=properties['drawer'],
                              height_delta_mm=str(deviation), edition=properties['edition_year']))
    return sorted(approved, key=lambda entry: (-entry.value, -entry.details['edition'], entry.details['drawer'])) + denied



def engraved_head(hit, requirements, frame):
    """A mirrored face is measured with the same press datum."""
    listing = hit.row
    row = listing['fields']
    value = abs(row['height_mm']-requirements.height_mm)
    return {
        'remaining_height_tolerance_mm': round(requirements.height_slack-value, 6),
        'published_height_mm': row['height_mm'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.orientation not in ('mirrored','upright'):
        raise Problem('LOAN_DIRECTION_UNRECOGNIZED')
    if self.opens >= self.closes:
        raise Problem('EMPTY_LOAN_WINDOW')



def drawer_disposition(requirements, confirmed, excluded):
    review = {
        'loan_seconds': requirements.closes-requirements.opens,
        'required_orientation': requirements.orientation,
        'historical_last_year': requirements.before_year,
    }
    effects = {reason:0 for reason in ('DRAWER_RESERVED', 'LOAN_OUTSIDE_CATALOG_WINDOW')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('height_delta_mm')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_height_delta_mm'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'press':review}
