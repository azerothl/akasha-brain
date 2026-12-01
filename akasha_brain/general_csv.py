"""Comparer des exports CSV en gardant les lignes sources et des totaux exacts."""

import csv
from dataclasses import dataclass
from decimal import Context, Decimal
from io import StringIO
from pathlib import Path
import re

from .project import project_file, project_input

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 10000
MAX_COLUMNS = 64
MAX_CELL = 256
DELIMITERS = ",;\t|"
NUMBER = re.compile(r"[+-]?(?:[0-9]{1,20}|[0-9]{1,3}(?:[ \xa0\u202f][0-9]{3}){1,5})(?:[.,][0-9]{1,8})?\Z")
KEY_NAMES = {"id", "identifiant", "clé", "cle", "key", "référence", "reference", "code"}


@dataclass(frozen=True)
class Table:
    file: str
    fields: tuple[str, ...]
    rows: tuple[tuple[int, tuple[str, ...]], ...]


def read_table(project: Path, name: str, delimiter: str | None = None) -> Table:
    path = project_file(project, name)
    if path.suffix.casefold() != ".csv":
        raise ValueError(f"{name} · extension .csv requise.")
    if delimiter is not None and delimiter not in tuple(DELIMITERS):
        raise ValueError("Le séparateur doit être une virgule, un point-virgule, une tabulation ou une barre verticale.")
    content = project_input(path, byte_limit=MAX_BYTES).decode("utf-8-sig")
    if "\0" in content:
        raise ValueError(f"{name} · caractère nul interdit.")
    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(content[:8192], delimiters=DELIMITERS).delimiter
        except csv.Error:
            # Un fichier irrégulier doit rester analysable quand son en-tête est sans ambiguïté.
            header_line = content.splitlines()[0] if content else ""
            candidates = [mark for mark in DELIMITERS if len(next(csv.reader([header_line], delimiter=mark), [])) > 1]
            if len(candidates) != 1:
                raise ValueError(f"{name} · séparateur incertain. Indiquez-le explicitement.") from None
            delimiter, = candidates
    reader = csv.reader(StringIO(content, newline=""), delimiter=delimiter, strict=True)
    try:
        fields = tuple(field.strip() for field in next(reader, []))
        if not fields or any(not field for field in fields) or len(set(fields)) != len(fields):
            raise ValueError(f"{name} · en-têtes manquants ou dupliqués.")
        if len(fields) > MAX_COLUMNS or any(len(field) > MAX_CELL for field in fields):
            raise ValueError(f"{name} · en-tête trop large.")
        rows = []
        while True:
            line = reader.line_num + 1
            cells = next(reader, None)
            if cells is None:
                break
            if not cells:
                continue
            if len(cells) != len(fields):
                raise ValueError(f"{name} · ligne {line} : {len(fields)} colonnes attendues, {len(cells)} reçues.")
            if len(rows) == MAX_ROWS or any(len(cell) > MAX_CELL for cell in cells):
                raise ValueError(f"{name} · limite de lecture atteinte à la ligne {line}.")
            rows.append((line, tuple(cells)))
    except csv.Error as error:
        raise ValueError(f"{name} · CSV invalide vers la ligne {reader.line_num}.") from error
    return Table(name, fields, tuple(rows))


def locate(table: Table, line: int, field: str | None = None) -> str:
    column = f" · colonne {field}" if field else ""
    return f"[{table.file} · ligne {line}{column}]"


def index(table: Table, key: str):
    column = table.fields.index(key)
    result, missing = {}, []
    for line, row in table.rows:
        value = row[column].strip()
        if not value:
            missing.append(line)
        else:
            result.setdefault(value, []).append((line, row))
    return result, missing


def totals(table: Table, field: str, group: str | None = None) -> list[str]:
    if field not in table.fields or (group and group not in table.fields):
        raise ValueError(f"{table.file} · colonne de total ou de regroupement introuvable.")
    column = table.fields.index(field)
    group_column = table.fields.index(group) if group else None
    arithmetic = Context(prec=38)
    sums, invalid, missing, total, count = {}, [], [], Decimal(0), 0
    for line, row in table.rows:
        value = row[column].strip()
        if not value:
            missing.append(line)
        elif NUMBER.fullmatch(value):
            amount = Decimal(re.sub(r"[ \xa0\u202f]", "", value).replace(",", "."))
            total = arithmetic.add(total, amount)
            count += 1
            if group_column is not None:
                category = row[group_column].strip()
                sums[category] = arithmetic.add(sums.get(category, Decimal(0)), amount)
        else:
            invalid.append(line)
    result = [f"[{table.file} · colonne {field}] Total des {count} valeurs valides : {total}" if count else
              f"[{table.file} · colonne {field}] Aucune valeur numérique valide."]
    result.extend(f"  {group} = {category or '(vide)'!r} : {amount}" for category, amount in list(sums.items())[:20])
    if len(sums) > 20:
        result.append(f"  {len(sums) - 20} autres groupes.")
    for label, rows in (("Valeurs manquantes", missing), ("Valeurs numériques invalides", invalid)):
        if rows:
            result.append(f"{label} ({len(rows)}) : " + " ".join(locate(table, row, field) for row in rows[:8]))
    return result


def analyze(project: Path, names: tuple[str, ...], *, key: str | None = None, amount: str | None = None,
            group: str | None = None, delimiter: str | None = None) -> str:
    if not 1 <= len(names) <= 2 or len(set(names)) != len(names):
        raise ValueError("Indiquez un ou deux fichiers CSV distincts.")
    tables = [read_table(project, name, delimiter) for name in names]
    lines = [f"{table.file} · {len(table.rows)} lignes · {', '.join(table.fields)}" for table in tables]
    if amount:
        for table in tables:
            lines.extend(totals(table, amount, group))
    if len(tables) == 1 and key is None:
        return "\n".join(lines)
    common = set.intersection(*(set(table.fields) for table in tables))
    if key is None:
        choices = sorted(field for field in common if field.casefold() in KEY_NAMES)
        if len(choices) != 1:
            raise ValueError("Clé incertaine. Indiquez une colonne commune avec « par clé NOM ».")
        key, = choices
    if key not in common:
        raise ValueError(f"La colonne clé {key!r} doit exister dans chaque fichier.")
    lines.append(f"Clé : {key}")
    indices = []
    ambiguous = set()
    for table in tables:
        indexed, missing = index(table, key)
        indices.append(indexed)
        duplicates = {value: rows for value, rows in indexed.items() if len(rows) > 1}
        ambiguous.update(duplicates)
        if missing:
            lines.append(f"Clés manquantes ({len(missing)}) : "
                         + " ".join(locate(table, line, key) for line in missing[:8]))
        if duplicates:
            lines.append(f"Clés dupliquées ({len(duplicates)}) : {table.file}")
            for value, rows in list(duplicates.items())[:12]:
                lines.append(f"  {value!r} " + " ".join(locate(table, line, key) for line, _ in rows[:8]))
    if len(tables) == 2:
        lines.extend(changes(tables, indices, key, common, ambiguous))
    return "\n".join(lines)


def changes(tables, indices, key, common, ambiguous):
    before, after = tables
    old, new = indices
    added_fields = [field for field in after.fields if field not in common]
    removed_fields = [field for field in before.fields if field not in common]
    lines = []
    if added_fields:
        lines.append(f"Colonnes ajoutées [{after.file}] : {', '.join(added_fields)}")
    if removed_fields:
        lines.append(f"Colonnes retirées [{before.file}] : {', '.join(removed_fields)}")
    for label, values, table, indexed in (
        ("Ajouts", new.keys() - old.keys() - ambiguous, after, new),
        ("Suppressions", old.keys() - new.keys() - ambiguous, before, old),
    ):
        lines.append(f"{label} ({len(values)})")
        lines.extend(f"  {value!r} {locate(table, indexed[value][0][0], key)}" for value in sorted(values)[:20])
    columns = [(field, before.fields.index(field), after.fields.index(field))
               for field in before.fields if field in common and field != key]
    revisions = 0
    examples = []
    for value in sorted((old.keys() & new.keys()) - ambiguous):
        old_line, old_row = old[value][0]
        new_line, new_row = new[value][0]
        for field, a, b in columns:
            if old_row[a] != new_row[b]:
                revisions += 1
                if len(examples) < 20:
                    examples.append(f"  {value!r} {locate(before, old_line, field)} {old_row[a]!r} → "
                                    f"{locate(after, new_line, field)} {new_row[b]!r}")
    return lines + [f"Cellules modifiées ({revisions})", *examples]
