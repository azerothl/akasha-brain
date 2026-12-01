"""Relever des constats vérifiables sur des pages expressément autorisées."""

from dataclasses import dataclass, field
from pathlib import Path
import re
from threading import Lock

from .general_documents import normalized, terms
from .planning import PlanningError
from .web_collection import Observation, ReadReview, public_target

STATEMENT = re.compile(r"^([^:;.!?<>]{3,100}?)\s*(?::\s+|\s+(?:est de|est|sont|indique)\s+)(\S.{0,400})$", re.I)


@dataclass(frozen=True)
class WebComparison:
    report: str


@dataclass(frozen=True)
class ComparisonReview:
    reviews: tuple[ReadReview, ...]
    question: str = ""
    _lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _used: bool = field(default=False, init=False, repr=False)

    @classmethod
    def prepare(cls, urls: tuple[str, ...], question: str = ""):
        if not 2 <= len(urls) <= 5:
            raise ValueError("Indiquez entre deux et cinq URL HTTPS publiques.")
        targets = tuple(public_target(url) for url in urls)
        if len(set(targets)) != len(targets):
            raise ValueError("Indiquez des pages distinctes.")
        return cls(tuple(ReadReview(target) for target in targets), question)

    def collect(self, audit_path: Path, *, approved: bool, cancelled) -> WebComparison:
        if not approved:
            raise ValueError("Autorisez les destinations indiquées avant la collecte.")
        with self._lock:
            if self._used:
                raise ValueError("Cet accord de comparaison a déjà été utilisé.")
            object.__setattr__(self, "_used", True)
        observations, unavailable = [], []
        for review in self.reviews:
            if cancelled():
                break
            try:
                observations.append(review.collect(audit_path, approved=True, cancelled=cancelled))
            except (PlanningError, OSError) as error:
                message = error.error.message if isinstance(error, PlanningError) else "Collecte indisponible."
                unavailable.append(f"{review.target.url} · {message}")
        return WebComparison(compare(observations, unavailable, self.question))


def compare(observations: list[Observation], unavailable: list[str], question: str = "") -> str:
    topic = terms(question)
    claims, indeterminate = {}, []
    for source in observations:
        citation = f"[{source.url} · {source.collected_at}]"
        count = 0
        for raw in source.text.splitlines():
            quote = normalized(raw)
            if not quote or (topic and not terms(quote) & topic):
                continue
            statement = STATEMENT.fullmatch(quote)
            if statement is None:
                continue
            subject, value = statement.groups()
            name = subject.casefold().strip()
            key = value.casefold().strip().rstrip(".")
            claims.setdefault(name, {}).setdefault(key, {})[source.url] = f"{citation} « {quote} »"
            count += 1
            if count == 16:
                break
        if not count:
            indeterminate.append(f"{citation} Aucun énoncé comparable identifié.")
        if source.truncated:
            indeterminate.append(f"{citation} Extrait tronqué.")

    agreements, disagreements = [], []
    for subject, values in claims.items():
        sources = set().union(*(set(evidence) for evidence in values.values()))
        evidence = [line for group in values.values() for line in group.values()]
        if len(sources) < 2:
            indeterminate.append(f"{subject} · Une seule page l’indique. {evidence[0]}")
        elif len(values) == 1:
            agreements.extend([subject, *evidence])
        elif any(not set(first) & set(second) for first in values.values() for second in values.values()):
            disagreements.extend([subject, *evidence])
        else:
            indeterminate.extend([f"{subject} · Formulations multiples à vérifier.", *evidence])
    lines = []
    for label, rows in (("Concordances textuelles", agreements), ("Divergences possibles", disagreements),
                        ("Éléments indéterminés", indeterminate), ("Pages inaccessibles", unavailable)):
        lines += [label, *(rows[:20] or ["Aucun constat établi."]), ""]
        if len(rows) > 20:
            lines[-1:] = [f"{len(rows) - 20} entrées supplémentaires.", ""]
    return "\n".join(lines).strip()
