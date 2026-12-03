from collections import defaultdict
import unicodedata
from ..primitives import Problem


def apply_changes(previous, incoming):
    additions = {row['key']:row for row in incoming if not row['withdraw']}
    cancellations = {row['key']:row for row in incoming if row['withdraw']}
    serialized = previous.rows
    unchanged = set()
    for identifier in additions.keys() | cancellations.keys():
        proposed = additions.get(identifier,cancellations.get(identifier))
        deleted_at = previous.tombstones.get(identifier,0)
        previous_row = serialized.get(identifier)
        current_rev = max(deleted_at,previous_row['revision'] if previous_row else 0)
        input_rev = proposed['revision']
        if current_rev != input_rev:
            if input_rev < current_rev:
                raise Problem('STALE_SOURCE_REVISION',identifier,409)
            continue
        matches_delete = identifier in cancellations and deleted_at == input_rev
        if proposed != previous_row and not matches_delete:
            raise Problem('EDITION_RECORD_CONFLICT',identifier,409)
        unchanged.add(identifier)
    added = additions.keys()-unchanged
    cancelled = cancellations.keys()-unchanged
    survivors = {ref:serialized[ref] for ref in sorted(serialized.keys()-cancelled)}
    output = survivors | {ref:additions[ref] for ref in added}
    erased = previous.tombstones | {ref:cancellations[ref]['revision'] for ref in cancelled}
    scope = {ref:entry for ref,entry in previous.scoped.items() if ref not in cancelled}
    scope |= {ref:additions[ref]['audience'] for ref in added}
    return output,erased,scope,sorted(added | cancelled),sorted(unchanged)


def recover_rows(active, archive):
    cancellations = {key for key, old in archive.rows.items() if active.tombstones.get(key,0) >= old['revision']}
    effective = archive.rows.keys()-cancellations
    restored = {}
    for ref in sorted(effective):
        source = archive.rows[ref]
        active_roles = active.scoped.get(ref, source['audience'])
        original_roles = source['audience']
        shared = [role for role in original_roles if ('all' in active_roles or role in active_roles)]
        if 'all' in original_roles:
            shared = active_roles
        restored[ref] = {**source,'audience':sorted(shared)}
    return restored, active.tombstones.copy(), active.scoped.copy()


def drawer_overlaps(entries):
    drawers = defaultdict(list)
    for reference, stock in entries.items():
        glyph = stock['fields']
        drawers[glyph['drawer']].append((stock['opens'], stock['closes'], reference,
                                      (unicodedata.normalize('NFC', glyph['face']), glyph['orientation'])))
    overlaps = []
    for drawer, positions in sorted(drawers.items()):
        active = []
        for opens, closes, reference, face in sorted(positions):
            active = [(until, item, sign) for until, item, sign in active if until > opens]
            overlaps.extend({'drawer': drawer, 'left': item, 'right': reference, 'closes': min(closes, until)}
                            for until, item, sign in active if face != sign)
            active.append((closes, reference, face))
    return overlaps


def summarize_change(before, after):
    moves = []
    for glyph_key, spelling in sorted(after.items()):
        if glyph_key not in before:
            continue
        saved = before[glyph_key]['fields']
        face_now = spelling['fields']
        if any(saved[prop] != face_now[prop] for prop in ('drawer', 'orientation', 'series')):
            moves.append({'matrix': glyph_key, 'from_drawer': saved['drawer'], 'to_drawer': face_now['drawer'],
                          'from_orientation': saved['orientation'], 'to_orientation': face_now['orientation']})
    drawer_inventory = {}
    for matrix, listing in sorted(after.items()):
        slot = listing['fields']['drawer']
        drawer_inventory.setdefault(slot,[]).append(matrix)
    return {'drawer_inventory': drawer_inventory,'drawer_conflicts': drawer_overlaps(after), 'moved_matrices': moves,
            'retired_matrices': sorted(before.keys()-after.keys())}
