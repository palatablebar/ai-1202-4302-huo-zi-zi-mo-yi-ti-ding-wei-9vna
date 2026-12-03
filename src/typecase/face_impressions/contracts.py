from dataclasses import dataclass, field

from ..primitives import Problem, integer, key, text, vector


@dataclass(frozen=True)
class Edition:
    number: int = 0
    stamp: str = 'empty'
    written_at: int = 0
    rows: dict = field(default_factory=dict)
    aliases: tuple = ()
    tombstones: dict = field(default_factory=dict)
    scoped: dict = field(default_factory=dict)
    alias_tombstones: dict = field(default_factory=dict)

    def payload(self):
        return {'rows': self.rows, 'aliases': list(self.aliases),
                'tombstones': self.tombstones, 'scoped': self.scoped,
                'alias_tombstones': self.alias_tombstones}


from collections import defaultdict
import unicodedata


def alias_anchor(entry):
    return unicodedata.normalize('NFKC', entry['term']).casefold() + ':' + entry['locale']


def alias_entries(data, now=0, retired=None, previous=None):
    """Validate a full replacement alias set for one publication.

    ``sunset`` entries keep an old colloquial term reachable for tickets that
    are still in flight, but hide it from every fresh search. A sunset term
    without any open loan is retired immediately and never enters the edition.
    Retired, withdrawn and already-expired terms cannot be brought back.
    """
    retired = {} if retired is None else dict(retired)
    earlier = {alias_anchor(entry): entry for entry in (previous or ())}
    windows = defaultdict(list)
    result = []
    for entry in vector(data, 'aliases', 80):
        if not isinstance(entry, dict):
            raise Problem('ALIAS_OBJECT_REQUIRED', 'aliases')
        label = text(entry.get('term'), 'term', 70)
        replacement = text(entry.get('target'), 'target', 70)
        territory = key(entry.get('locale', 'any'), 'locale')
        priority = integer(entry.get('priority', 0), 'priority', 0, 100)
        left = integer(entry.get('from', 0), 'from')
        right = integer(entry.get('until', 4_102_444_800), 'until')
        if left >= right:
            raise Problem('EMPTY_ALIAS_WINDOW', 'aliases')
        if type(entry.get('sunset', False)) is not bool:
            raise Problem('ALIAS_SUNSET_FLAG_INVALID', 'aliases')
        sunset = entry.get('sunset', False)
        anchor = unicodedata.normalize('NFKC', label).casefold() + ':' + territory
        if anchor in retired:
            raise Problem('ALIAS_RETIRED', 'aliases')
        if right <= now:
            raise Problem('ALIAS_WINDOW_EXPIRED', 'aliases')
        if sunset:
            prior = earlier.get(anchor)
            if prior is None:
                raise Problem('ALIAS_SUNSET_WITHOUT_HISTORY', 'aliases')
            if prior['target'] != replacement or prior['locale'] != territory:
                raise Problem('ALIAS_SUNSET_BINDING_CHANGED', 'aliases')
        windows[anchor, priority].append((left, right))
        result.append(dict(term=label, target=replacement, locale=territory,
                           priority=priority, **{'from': left, 'until': right},
                           sunset=sunset))
    for scoped in windows.values():
        end = -1
        for current, close in sorted(scoped):
            if current < end:
                raise Problem('OVERLAPPING_ALIASES', 'aliases')
            end = close
    return tuple(result)
