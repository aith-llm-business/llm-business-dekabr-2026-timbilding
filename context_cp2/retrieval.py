"""Локальный поиск пунктов одного договора и его дополнений."""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
PATTERNS = {
    "rent": (r"ставк", r"арендн\w* плат", r"размер плат"),
    "indexation": (r"индекс", r"повышен", r"процент", r"\d\s*%", r"пересмотр"),
    "notice": (r"уведом", r"извещ", r"сообща", r"за \d+ \w* ?(?:дн|сут)", r"под подпись"),
    "date": (r"впервые", r"не ранее", r"первая индекс", r"\bдат[ауые]?[й]?\b", r"с какого числа"),
    "vat": (r"ндс", r"добавленн\w+ стоимость"),
    "addendum": (r"дополнительн\w* соглашен", r"допсоглашен", r"\bдс\b", r"остальные условия"),
}
MESSAGES = {
    "clarification_required": "Укажите номер договора и конкретный вопрос об условиях аренды.",
    "contract_not_found": "Договор не найден в манифесте. Проверьте номер.",
    "no_match": "Совпадений нет. Проверьте документы вручную или уточните вопрос.",
    "ok": "Сверьте цитаты, комплектность документов и действующие редакции.",
}


def documents():
    return json.loads((ROOT / "data/manifest.json").read_text(encoding="utf-8"))


def clauses(document):
    path = ROOT / document["path"]
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        number, text = line.split(" ", 1)
        if not re.fullmatch(r"\d+(?:\.\d+)+", number) or not text.strip():
            raise ValueError(f"Проверьте разметку пунктов в {path.name}")
        yield dict(document, clause=number, text=text,
                   chunk_id=f"{document['document_id']}:{number}")


def matches(text, topics):
    counts = {}
    for topic in topics:
        count = sum(bool(re.search(pattern, text, re.I)) for pattern in PATTERNS[topic])
        if count:
            counts[topic] = count
    return counts


def query_topics(query):
    if re.search(r"все условия|полный контекст|подготов\w* уведомлен", query, re.I):
        return list(PATTERNS)
    topics = matches(query, PATTERNS)
    # Вопрос о первой дате индексации требует именно временного условия.
    if "date" in topics and set(topics) == {"date", "indexation"}:
        return ["date"]
    return list(topics)


def assemble_context(query, contract_id, *, k=8):
    if type(k) is not int or k < 1:
        raise ValueError("k должен быть положительным целым числом")
    contract_id = (contract_id or "").strip().upper()
    topics = query_topics((query or "").strip())
    found = []
    status = "clarification_required"
    if contract_id and topics:
        selected = [d for d in documents() if d["contract_id"] == contract_id]
        status = "no_match" if selected else "contract_not_found"
        for document in selected:
            for fragment in clauses(document):
                counts = matches(fragment["text"], topics)
                if counts:
                    found.append(dict(fragment, matched_topics=list(counts),
                                      match_count=sum(counts.values())))
        found.sort(key=lambda f: (-len(f["matched_topics"]), -f["match_count"], f["chunk_id"]))
        if found:
            status = "ok"
    return dict(status=status, contract_id=contract_id or None, topics=topics,
                fragments=found[:k], matched_count=len(found), truncated=len(found) > k,
                requires_human_review=True, message=MESSAGES[status])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract")
    parser.add_argument("--query", required=True)
    parser.add_argument("--k", type=int, default=8)
    args = parser.parse_args()
    try:
        result = assemble_context(args.query, args.contract, k=args.k)
    except (OSError, ValueError, KeyError) as error:
        parser.error(f"{error}. Проверьте параметры и файлы корпуса, затем повторите поиск.")
    print(json.dumps(result, ensure_ascii=False, indent=2))
