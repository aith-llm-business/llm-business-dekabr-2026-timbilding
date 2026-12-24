"""Пересчёт журнала без вызовов API."""
import json
from statistics import quantiles
from math import floor

from .run import LOG, MODELS, ROOT

HOURS = 176
FIXED = 3699.99 / 36 + 30 + 0.1 * HOURS * 0.15


def metrics(row):
    usage = row["usage"]
    default = None if row["calls"] else 0
    inp = usage.get("prompt_tokens", default)
    out = usage.get("completion_tokens", default)
    return row["seconds"], inp, out, None if None in (inp, out) else inp + out


def chart(rates, capacity, variable, points):
    ymax = max(FIXED + capacity * variable, capacity * max(rates.values()))
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="480">',
           '<rect width="100%" height="100%" fill="white"/>',
           '<g font-family="sans-serif" font-size="14" fill="#172642">']

    def label(x, y, text):
        svg.append(f'<text x="{x}" y="{y}">{text}</text>')

    def line(x, y, end_x, end_y, color):
        svg.append(f'<path d="M{x} {y} L{end_x} {end_y}" stroke="{color}" stroke-width="2"/>')

    label(16, 22, "USD / месяц")
    if not points:
        label(290, 22, "В пределах мощности пересечений нет")
    for i in range(6):
        y = 380 - 64 * i
        line(80, y, 900, y, "#dee5ef")
        label(8, y + 5, f"{i*ymax/5:.2f}")
        label(80 + 164 * i, 403, str(round(capacity * i / 5)))
    label(350, 432, "Решённых задач в месяц")
    for i, (name, rate) in enumerate([*rates.items(), ("Сервер", variable)]):
        color = ["#076cce", "#c74800", "#007750"][i]
        base = FIXED if name == "Сервер" else 0
        line(80, 380 - 320 * base / ymax, 900, 380 - 320 * (base + rate * capacity) / ymax, color)
        line(110 + 270*i, 460, 142 + 270*i, 460, color)
        label(150 + 270*i, 465, name)
    for count, title in [(20, "Пилот"), (capacity, "Предел")]:
        x = 80 + 820 * count / capacity
        line(x, 50, x, 380, "#78849a")
        label(min(x, 790), 42, f"{title} {count}")
    for i, point in enumerate(points):
        x = 80 + 820 * point / capacity
        y = 380 - 320 * (FIXED + variable * point) / ymax
        svg.append(f'<circle cx="{x}" cy="{y}" r="5"/>')
        label(min(x, 810), y + 18 * (i+1), f"{point:.1f}")
    return "\n".join(svg + ["</g></svg>"])


def report(rows):
    cases = json.loads((ROOT / "evaluation/golden.json").read_text(encoding="utf-8"))
    pairs = {(case["case_id"], m) for case in cases for m in MODELS}
    if len(rows) != len(pairs) or {(r["case"], r["model"]) for r in rows} != pairs:
        raise ValueError("Нужен полный журнал для обеих моделей без дублей")
    lines = ["# Результаты", "", "|Модель|Показатель|Пропуски|p50|p90|p95|",
             "|---|---|---:|---:|---:|---:|"]
    costs = ["", "|API|Запуски|Решено|Ошибки и неполные|USD за набор|USD за решение|USD за 20|",
             "|---|---:|---:|---:|---:|---:|---:|"]
    rates, delays = {}, {}
    for model in MODELS:
        group = [r for r in rows if r["model"] == model]
        solved = sum(r["solved"] for r in group)
        columns = zip(*(metrics(r) for r in group))
        for title, column in zip(["секунды", "вход", "выход", "всего"], columns):
            values = [v for v in column if v is not None]
            qs = quantiles(values, n=100, method="inclusive") if len(values) >= 2 else None
            cells = "|".join(f"{qs[i]:.4f}" for i in (49, 89, 94)) if qs else "—|—|—"
            lines.append(f"|{model}|{title}|{len(group)-len(values)}|{cells}|")
            if title == "секунды":
                delays[model] = qs[94]
        missing = sum(r["usd"] is None for r in group)
        total = sum(r["usd"] or 0 for r in group)
        price = f"пропусков {missing}" if missing else f"{total:.9f}"
        units = "—|—"
        if solved and not missing:
            rates[model] = total / solved
            units = f"{rates[model]:.8f}|{20*rates[model]:.6f}"
        costs.append(f"|{model}|{len(group)}|{solved}|{len(group)-solved}|{price}|{units}|")
    lines.extend(costs)
    local_rows = [r for r in rows if r["model"] == MODELS[0]]
    if len(rates) < 2 or any(metrics(r)[3] is None for r in local_rows):
        lines.append("\nНедостаточно данных об оплате, токенах или решённых задачах.")
        return lines, None
    seconds = sum(r["calls"] * 0.25 + metrics(r)[1]/1000 + metrics(r)[2]/50 for r in local_rows)
    per_task = seconds / sum(r["solved"] for r in local_rows)
    capacity = floor(HOURS * 3600 / (2 * per_task))
    variable = 0.45 * 0.15 * per_task / 3600
    lines.append(f"\nСервер требует {per_task:.4f} с на решение. Предел {capacity} задач/мес. "
                 f"Расходы USD = {FIXED:.4f} + {variable:.9f} × N. При 20 задачах "
                 f"{FIXED+20*variable:.4f} USD/мес., {FIXED/20+variable:.4f} USD за решение.")
    points = []
    for model, rate in rates.items():
        point = FIXED / (rate-variable) if rate > variable else float("inf")
        interval = (f"Сервер дешевле {model} от {floor(point)+1} до {capacity} задач/мес."
                    if point < capacity else f"{model} дешевле сервера во всём диапазоне до {capacity} задач/мес.")
        lines.append(f"\n{interval}")
        if point <= capacity:
            points.append(point)
    best = min(rates, key=lambda m: (rates[m], delays[m]))
    lines.append(f"\nДля пилота по минимуму затрат среди API выбран {best}, p95 {delays[best]:.2f} с. "
                 "Приоритет у стоимости, ограничение времени ожидания командой не установлено.")
    lines.append("\n![Бюджет](cost.svg)")
    return lines, chart(rates, capacity, variable, points)


if __name__ == "__main__":
    lines, svg = report([json.loads(s) for s in LOG.read_text(encoding="utf-8").splitlines()])
    LOG.with_name("results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if svg:
        LOG.with_name("cost.svg").write_text(svg, encoding="utf-8")
