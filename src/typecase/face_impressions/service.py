from .contracts import Edition, alias_anchor, alias_entries
from .reconcile import apply_changes, recover_rows, summarize_change
from ..loan_desk_events.fold import open_reservation_requests
from ..primitives import Problem, decode, fingerprint, integer, stable


def head(connection, sequence=None):
    if sequence is None:
        sql = 'SELECT e.* FROM serving_head h LEFT JOIN serving_editions e ON e.sequence=h.active WHERE h.singleton=1'
        row = connection.execute(sql).fetchone()
        if row['sequence'] is None:
            return Edition()
    elif sequence == 0:
        return Edition()
    else:
        row = connection.execute('SELECT * FROM serving_editions WHERE sequence=?',(sequence,)).fetchone()
        if not row:
            raise Problem('NO_SUCH_EDITION','edition',404)
    attributes = decode(row['payload'])
    return Edition(row['sequence'],row['stamp'],row['written_at'],
                   rows=attributes.get('rows',{}),
                   aliases=tuple(attributes.get('aliases',())),
                   tombstones=attributes.get('tombstones',{}),
                   scoped=attributes.get('scoped',{}),
                   alias_tombstones=attributes.get('alias_tombstones',{}))


def must_follow(sql, token):
    current = head(sql)
    if integer(token,'expected') != current.number:
        raise Problem('EDITION_ADVANCED','expected',409)
    return current


def activate(sql, predecessor, state, reason, now):
    signature = fingerprint(state)
    step = predecessor.number+1
    data = stable(state)
    pointer = sql.execute('UPDATE serving_head SET active=? WHERE singleton=1 AND active=?',(step,predecessor.number))
    if pointer.rowcount != 1:
        raise Problem('EDITION_ADVANCED','expected',409)
    sql.execute('INSERT INTO serving_editions(sequence,parent,stamp,payload,source,written_at) VALUES (?,?,?,?,?,?)',
                (step,predecessor.number,signature,data,reason,now))
    return dict(edition=step,parent=predecessor.number,stamp=signature,records=len(state['rows']))


def settle_aliases(submitted, predecessor, in_flight):
    """Split a submitted alias set into live entries and fresh retirements.

    Sunset entries are kept only while at least one loan ticket remains in
    flight; once the old term has no open ticket it leaves retrieval entirely
    and is recorded as an alias tombstone. Retired terms never come back.
    """
    kept, retired_now = [], {}
    for entry in submitted:
        anchor = alias_anchor(entry)
        if entry.get('sunset') and not in_flight:
            retired_now[anchor] = True
        else:
            kept.append(entry)
    return tuple(kept), {**predecessor.alias_tombstones, **retired_now}


def describe_alias_change(before, after, retired_now):
    earlier = {alias_anchor(entry): entry for entry in before}
    current = {alias_anchor(entry): entry for entry in after}
    items = []
    for anchor in sorted(earlier.keys() | current.keys() | retired_now.keys()):
        source = current.get(anchor) or earlier.get(anchor)
        if anchor in retired_now:
            status = 'retired'
        elif anchor not in earlier:
            status = 'added'
        elif anchor not in current:
            status = 'removed'
        elif current[anchor].get('sunset'):
            status = 'sunset'
        elif current[anchor] != earlier[anchor]:
            status = 'updated'
        else:
            status = 'unchanged'
        items.append({'term': source['term'], 'locale': source['locale'], 'status': status})
    return items


def release(connection, expected, incoming, aliases, source, at):
    latest = must_follow(connection,expected)
    change = apply_changes(latest,incoming)
    retired_now = {}
    if aliases is not None:
        submitted = alias_entries(aliases, now=at, retired=latest.alias_tombstones,
                                  previous=latest.aliases)
        in_flight = open_reservation_requests(connection, at)
        terms, alias_tombstones = settle_aliases(submitted, latest, in_flight)
        retired_now = {anchor: True for anchor in alias_tombstones
                       if anchor not in latest.alias_tombstones}
    else:
        terms = latest.aliases
        alias_tombstones = dict(latest.alias_tombstones)
    data = dict(zip(('rows','tombstones','scoped'),change[:3],strict=True),
                aliases=terms, alias_tombstones=alias_tombstones)
    if fingerprint(data)==latest.stamp:
        raise Problem('EMPTY_EDITION',status=409)
    response = activate(connection,latest,data,source,at)
    response |= {'changed':change[3],'unchanged':change[4],
                 'impact':summarize_change(latest.rows,data['rows']),
                 'alias_changes':describe_alias_change(latest.aliases,terms,retired_now)}
    return response


def restore(connection, expected, target, at):
    active = must_follow(connection,expected)
    wanted = integer(target,'target',1)
    previous = head(connection,wanted)
    if wanted >= active.number:
        raise Problem('TARGET_MUST_BE_OLDER','target',409)
    rows, erased, licenses = recover_rows(active,previous)
    # Alias retirements are durable like record withdrawals: a rollback must
    # not reactivate a term that has already left retrieval.
    archived = tuple(entry for entry in previous.aliases
                     if alias_anchor(entry) not in active.alias_tombstones)
    checked = {'rows':rows,'tombstones':erased,'scoped':licenses,'aliases':archived,
               'alias_tombstones':dict(active.alias_tombstones)}
    return activate(connection,active,checked,'restore:'+str(wanted),at)|{
        'restored_from':wanted,'suppressed':list(sorted(previous.rows.keys()-rows.keys())),
        'impact':summarize_change(active.rows,rows)}


def history(connection, cap):
    fields = ('sequence','parent','stamp','source','written_at')
    columns = ','.join(fields)
    return [dict(zip(fields,entry,strict=True)) for entry in connection.execute(
        f'SELECT {columns} FROM serving_editions ORDER BY sequence DESC LIMIT ?', (cap,))]
