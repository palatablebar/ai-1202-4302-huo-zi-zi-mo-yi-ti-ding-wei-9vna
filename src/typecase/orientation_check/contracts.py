from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class GlyphVariants:
    orientation: str
    series: str
    before_year: int
    height_mm: float
    height_slack: float
    opens: int
    closes: int

    @classmethod
    def read(cls, values):
        supported = {'before_year', 'closes', 'height_mm', 'height_slack', 'locale', 'opens', 'orientation', 'series'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        parsed = cls(
            orientation=text(values.get('orientation'), 'orientation'),
            series=text(values.get('series'), 'series'),
            before_year=integer(values.get('before_year'), 'before_year', 1450, 2100),
            height_mm=real(values.get('height_mm'), 'height_mm', 0.1, 100),
            height_slack=real(values.get('height_slack'), 'height_slack', 0, 3),
            opens=integer(values.get('opens'), 'opens'),
            closes=integer(values.get('closes'), 'closes'),
        )
        return parsed
