"""Повторяемый замер на неизменённом наборе сценариев."""
import argparse
import csv
import json
from statistics import mean
from time import perf_counter

from pathlib import Path

from .retrieval import ROOT, assemble_context, clauses, documents

DATA = ROOT / "evaluation"


def evaluate(case, owners):
    result = assemble_context(case["query"], case["contract_id"], k=case["k"])
    ids = [f["chunk_id"] for f in result["fragments"]]
    expected = case["expected_fragment_ids"]
    wanted, actual = set(expected), set(ids)
    hits = len(wanted & actual)
    scope = all(i in owners and owners[i] == case["contract_id"] for i in actual)
    passed = (scope and case["expected_status"] == result["status"]
              and (wanted <= actual if wanted else not actual))
    row = {key: case[key] for key in ("case_id", "category", "contract_id", "query",
                                      "k", "expected_status")}
    row.update(actual_status=result["status"], expected_fragment_ids="; ".join(expected),
               actual_fragment_ids="; ".join(ids), missing_ids="; ".join(sorted(wanted - actual)),
               extra_ids="; ".join(sorted(actual - wanted)),
               recall_at_k=hits / len(wanted) if wanted else None,
               precision_at_k=hits / max(1, len(actual)) if wanted else None,
               scope_ok=scope, passed=passed)
    return row, result


def run(out):
    cases = json.loads((DATA / "golden.json").read_text(encoding="utf-8"))
    owners = {f["chunk_id"]: d["contract_id"] for d in documents() for f in clauses(d)}
    rows, details = [], []
    for case in cases:
        row, result = evaluate(case, owners)
        rows.append(row)
        details.append(dict(case=case, result=result, passed=row["passed"]))
    positive = [r for r in rows if r["recall_at_k"] is not None]
    negative = [r for r in rows if r["recall_at_k"] is None]
    summary = dict(recall_at_8=mean(r["recall_at_k"] for r in positive),
                   precision_at_8=mean(r["precision_at_k"] for r in positive),
                   passed=sum(r["passed"] for r in rows), total=len(rows),
                   negative_accuracy=mean(r["passed"] for r in negative),
                   scope_violations=sum(not r["scope_ok"] for r in rows))
    out.mkdir(parents=True, exist_ok=True)
    with (out / "results.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    example = assemble_context("Каков срок уведомления?", "L003")
    for name, data in [("results", dict(summary=summary, cases=details)), ("example_output", example)]:
        (out / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8", newline="\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DATA)
    start = perf_counter()
    try:
        print(json.dumps(run(parser.parse_args().out), indent=2))
    except (ValueError, KeyError, OSError) as error:
        parser.error(f"Проверьте корпус, разметку и каталог результатов: {error}")
    print(f"Время: {perf_counter() - start:.3f} с. Внешних запросов: 0. Стоимость: 0 руб.")
