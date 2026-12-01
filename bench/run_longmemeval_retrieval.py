"""Rejeu lexical de LongMemEval-S avec rappel des sessions sources."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import re
import sqlite3
from time import perf_counter_ns, process_time_ns

REVISION = "98d7416c24c778c2fee6e6f3006e7a073259d48f"
CORPUS_SHA256 = "d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442"
TOP_K = 5
CONTEXT_BYTES = 4096
TIME = re.compile(r"(\d{4}/\d{2}/\d{2}) \([A-Za-z]{3}\) (\d{2}:\d{2})")
WORD = re.compile(r"\b[a-z0-9]{2,}\b")
STOP = set("about am an and are as at be been but by can could did do does for from had has have how i in into is it "
           "its me my of on or our should so that the their them then these they this to up us was we were what when "
           "where which who will with would you your".split())


def terms(text):
    return list(dict.fromkeys(word for word in WORD.findall(text.casefold()) if word not in STOP))[:24]


def timestamp(value):
    match = TIME.fullmatch(value)
    if match is None:
        raise ValueError(f"Horodatage LongMemEval inattendu. {value}")
    return match.groups()


def sessions(case):
    end = timestamp(case["question_date"])
    return [
        (identifier, date, "\n".join(turn["content"] for turn in turns if turn["role"] in {"user", "assistant"}))
        for identifier, date, turns in zip(case["haystack_session_ids"], case["haystack_dates"],
                                           case["haystack_sessions"], strict=True)
        if timestamp(date) <= end
    ]


def context(rows):
    selected = []
    for identifier, date, excerpt in rows:
        item = {"source": identifier, "date": date, "excerpt": excerpt[:500]}
        if len(json.dumps([*selected, item], ensure_ascii=False).encode("utf-8")) > CONTEXT_BYTES:
            break
        selected.append(item)
        if len(selected) == TOP_K:
            break
    return selected


def exact(question, documents):
    phrase = question.strip(" ?!.").casefold()
    if not phrase:
        return []
    rows = []
    for identifier, date, text in reversed(documents):
        offset = text.casefold().find(phrase)
        if offset >= 0:
            rows.append((identifier, date, text[max(0, offset - 120):offset + len(phrase) + 120]))
    return context(rows)


def fts_candidates(question, documents):
    query = terms(question)
    if not query:
        return []
    with sqlite3.connect(":memory:") as index:
        index.execute("CREATE VIRTUAL TABLE sessions USING fts5(body, tokenize='porter unicode61')")
        index.executemany("INSERT INTO sessions VALUES (?)", ((text,) for _, _, text in documents))
        rows = index.execute("""SELECT rowid, snippet(sessions, 0, '', '', ' … ', 36)
                                FROM sessions WHERE sessions MATCH ? ORDER BY bm25(sessions), rowid LIMIT 20""",
                             (" OR ".join(f'"{word}"' for word in query),)).fetchall()
    return [(documents[number - 1][0], documents[number - 1][1], excerpt) for number, excerpt in rows]


def fts(question, documents):
    query = terms(question)
    matches = fts_candidates(question, documents)
    required = min(2, len(query))
    supported = [row for row in matches if len(set(query) & set(terms(row[2]))) >= required]
    return context(matches), context(supported)


def summarize(rows):
    answerable = [row for row in rows if row["expected"]]
    absent = [row for row in rows if not row["expected"]]
    ordered = sorted(row["ms"] for row in rows)
    return {
        "questions": len(rows),
        "answerable": len(answerable),
        "source_hit_questions": sum(bool(row["hits"]) for row in answerable),
        "expected_sources": sum(row["expected"] for row in answerable),
        "recalled_sources": sum(row["hits"] for row in answerable),
        "abstention_cases": len(absent),
        "correct_abstentions": sum(row["abstained"] for row in absent),
        "latency_p95_ms": round(ordered[ceil(.95 * len(ordered)) - 1], 3),
        "max_context_bytes": max(row["bytes"] for row in rows),
    }


def measure(data: Path):
    wall_started, cpu_started = perf_counter_ns(), process_time_ns()
    encoded = data.read_bytes()
    data_size = len(encoded)
    digest = sha256(encoded).hexdigest()
    if digest != CORPUS_SHA256:
        raise ValueError("Le fichier ne correspond pas à la révision publiée de LongMemEval-S.")
    cases = json.loads(encoded)
    del encoded
    arms = {"exact": {}, "fts": {}, "fts_supported": {}}
    for case in cases:
        family = case["question_type"]
        expected = set() if case["question_id"].endswith("_abs") else set(case["answer_session_ids"])
        documents = sessions(case)
        began = perf_counter_ns()
        direct = exact(case["question"], documents)
        exact_ms = (perf_counter_ns() - began) / 1e6
        began = perf_counter_ns()
        indexed, supported = fts(case["question"], documents)
        fts_ms = (perf_counter_ns() - began) / 1e6
        for name, result, duration in (("exact", direct, exact_ms), ("fts", indexed, fts_ms),
                                       ("fts_supported", supported, fts_ms)):
            found = {item["source"] for item in result}
            arms[name].setdefault(family, []).append({
                "expected": len(expected), "hits": len(expected & found), "abstained": not found, "ms": duration,
                "bytes": len(json.dumps(result, ensure_ascii=False).encode("utf-8")),
            })
    return {"protocol": "longmemeval-s-retrieval.v1", "revision": REVISION, "corpus_sha256": digest,
            "questions": len(cases), "dataset_bytes": data_size, "top_k": TOP_K, "context_limit_bytes": CONTEXT_BYTES,
            "wall_s": round((perf_counter_ns() - wall_started) / 1e9, 3),
            "cpu_s": round((process_time_ns() - cpu_started) / 1e9, 3),
            "results": {arm: {"overall": summarize([row for rows in families.values() for row in rows]),
                              "families": {family: summarize(rows) for family, rows in families.items()}}
                        for arm, families in arms.items()}}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    args = parser.parse_args()
    print(json.dumps(measure(args.data), indent=2))


if __name__ == "__main__":
    main()
