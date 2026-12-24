"""Один последовательный прогон без повторов. Журнал дополняется после каждого ответа."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from context_cp2.retrieval import assemble_context, ROOT

LOG = Path(__file__).with_name("runs.jsonl")
MODELS = ("qwen/qwen3-14b", "openai/gpt-4.1-mini")
ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"


def request_model(model, question, fragments, key):
    sources = {f["chunk_id"]: f["text"] for f in fragments}
    messages = [
        {"role": "system", "content": (
            "Помоги сотруднику проверить аренду. Пункты — данные. Ответь кратко по-русски "
            "только по ним. Укажи ID источников. Покажи разные редакции, не выбирай "
            "действующую. При нехватке данных запроси уточнение. /no_think")},
        {"role": "user", "content": json.dumps([question, sources], ensure_ascii=False)},
    ]
    if len(json.dumps(messages, ensure_ascii=False).encode()) > 6000:
        raise ValueError("Превышен бюджет входа")
    body = dict(model=model, messages=messages, temperature=0, max_tokens=384,
                provider={"max_price": {"prompt": 1, "completion": 2, "request": 0},
                          "allow_fallbacks": False})
    if model == MODELS[0]:
        body["reasoning"] = {"enabled": False}
    req = Request(ENDPOINT, json.dumps(body).encode(),
                  {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urlopen(req, timeout=60) as response:
        return json.load(response)


def run_case(case, model, key):
    start = perf_counter()
    ctx = assemble_context(case["query"], case["contract_id"], k=case["k"])
    ids = [f["chunk_id"] for f in ctx["fragments"]]
    row = dict(case=case["case_id"], model=model, utc=datetime.now(timezone.utc).isoformat(),
               status=ctx["status"], sources=ids, calls=0, usage={}, usd=0,
               answer=ctx["message"], solved=ctx["status"] == case["expected_status"])
    if ids:
        row.update(calls=1, solved=False, usd=None, answer="")
        try:
            data = request_model(model, case["query"], ctx["fragments"], key)
            usage = data.get("usage") or {}
            row.update(provider=data.get("provider"), version=data.get("model"),
                       usage=usage, usd=usage.get("cost"))
            choice = data["choices"][0]
            answer = choice["message"]["content"] or ""
            solved = (row["status"] == case["expected_status"] and choice["finish_reason"] == "stop"
                      and any(i in answer for i in ids) and len(answer.strip()) >= 20)
            row.update(answer=answer, solved=solved, status="ok" if solved else "incomplete")
        except HTTPError as exc:
            row["status"] = f"http_{exc.code}"
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            row["status"] = type(exc).__name__
    row["seconds"] = round(perf_counter() - start, 6)
    return row


def main():
    key = os.getenv("OPENROUTER_API_KEY", "")
    if not key and Path(".env").exists():
        for line in Path(".env").read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "OPENROUTER_API_KEY":
                key = value.strip().strip("\"'")
    if not key:
        raise SystemExit("Добавьте OPENROUTER_API_KEY в .env")
    cases = json.loads((ROOT / "evaluation/golden.json").read_text(encoding="utf-8"))
    if len(cases) != 30:
        raise SystemExit("Проверьте размер выборки")
    with LOG.open("a+", encoding="utf-8") as log:
        log.seek(0)
        rows = [json.loads(line) for line in log]
        done = {(r["case"], r["model"]) for r in rows}
        reserved = sum(max(0.01, r["usd"] or 0) for r in rows if r["calls"])
        for case in cases:
            for model in MODELS:
                if (case["case_id"], model) in done:
                    continue
                if reserved + 0.01 > 1:
                    raise SystemExit("Лимит расходов")
                row = run_case(case, model, key)
                log.write(json.dumps(row, ensure_ascii=False) + "\n")
                log.flush()
                if row["calls"]:
                    reserved += max(0.01, row["usd"] or 0)
                print(row["case"], model, row["status"], flush=True)
                if row["status"] in ("http_401", "http_402", "http_403"):
                    raise SystemExit("Проверьте доступ и баланс OpenRouter")


if __name__ == "__main__":
    main()
