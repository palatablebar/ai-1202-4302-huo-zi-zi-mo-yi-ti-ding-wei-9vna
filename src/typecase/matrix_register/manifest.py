from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class MatrixRegisterAttributes:
    face: str
    orientation: str
    series: str
    height_mm: float
    drawer: str
    edition_year: int

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'face', 'orientation', 'series', 'height_mm', 'drawer', 'edition_year'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'face' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'face')
        face = text(attributes['face'], 'face', 96)
        if 'orientation' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'orientation')
        orientation = text(attributes['orientation'], 'orientation', 96)
        if orientation not in ('mirrored', 'upright'):
            raise Problem('ATTRIBUTE_OUT_OF_DOMAIN', 'orientation')
        if 'series' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'series')
        series = text(attributes['series'], 'series', 96)
        if series not in ('song', 'ming', 'hei'):
            raise Problem('ATTRIBUTE_OUT_OF_DOMAIN', 'series')
        if 'height_mm' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'height_mm')
        height_mm = real(attributes['height_mm'], 'height_mm', 1, 500)
        if 'drawer' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'drawer')
        drawer = text(attributes['drawer'], 'drawer', 96)
        if 'edition_year' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'edition_year')
        edition_year = integer(attributes['edition_year'], 'edition_year', 1450, 2100)
        return cls(
            face=face,
            orientation=orientation,
            series=series,
            height_mm=height_mm,
            drawer=drawer,
            edition_year=edition_year,
        )

    def export(self):
        return {
            'face': self.face,
            'orientation': self.orientation,
            'series': self.series,
            'height_mm': self.height_mm,
            'drawer': self.drawer,
            'edition_year': self.edition_year,
        }


def type_face_integrity(fields):
    if len(fields['face']) > 8 or not fields['drawer'][0].isalpha():
        raise Problem('INVALID_FACE_OR_DRAWER')


def validate_fields(fields, schema):
    verified = MatrixRegisterAttributes.read(fields).export()
    type_face_integrity(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, candidate_rows in versions.items():
        winner_line, winner = max(candidate_rows, key=lambda pair: (pair[1]['revision'], -pair[0]))
        same = [(line, value) for line, value in candidate_rows if value['revision'] == winner['revision']]
        conflict = any(value != winner for _,value in same)
        if not conflict:
            ordered.append(winner)
        for row_number, contender in candidate_rows:
            if contender['revision'] < winner['revision']:
                cause = 'OUTDATED_SHIPMENT_RECORD'
            elif conflict:
                cause = 'TOP_REVISION_DISAGREEMENT'
            elif row_number == winner_line:
                continue
            else:
                cause = 'REPEATED_SHIPMENT_LINE'
            rejected.append({'line': row_number, 'error': cause, 'key': identity})
    ordered.sort(key=lambda row: (row['revision'], row['key']))
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
