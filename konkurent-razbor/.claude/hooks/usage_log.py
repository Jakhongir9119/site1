#!/usr/bin/env python3
"""Учёт токенов Claude по дням.

Запускается Stop-хуком после каждого ответа Claude. Читает журнал текущей
сессии (и её субагентов), считает токены по дням (время Ташкента) и
обновляет usage/usage-log.csv и usage/SUMMARY.md в репозитории.
Никогда не ломает сессию: любые ошибки молча игнорируются.
"""
import csv, glob, json, os, subprocess, sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=5))  # Asia/Tashkent, без перехода на летнее время
FIELDS = ["date", "session_id", "project", "input", "output",
          "cache_write", "cache_read", "total"]


def read_usage(paths):
    """{message_id: (date, usage)} — один ответ модели пишется несколькими строками, берём один раз."""
    seen = {}
    for p in paths:
        try:
            fh = open(p, encoding="utf-8")
        except OSError:
            continue
        with fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                m = d.get("message")
                if not isinstance(m, dict) or not m.get("usage"):
                    continue
                key = m.get("id") or d.get("requestId") or d.get("uuid")
                ts = d.get("timestamp")
                try:
                    day = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(TZ).date().isoformat()
                except Exception:
                    day = datetime.now(TZ).date().isoformat()
                seen[key] = (day, m["usage"])
    return seen


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = {}
    transcript = data.get("transcript_path")
    session = data.get("session_id") or "unknown"
    root = os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()
    if not transcript or not os.path.exists(transcript):
        return

    paths = [transcript] + glob.glob(os.path.join(transcript[:-len(".jsonl")], "subagents", "*.jsonl"))
    per_day = defaultdict(lambda: defaultdict(int))
    for day, u in read_usage(paths).values():
        r = per_day[day]
        r["input"] += u.get("input_tokens") or 0
        r["output"] += u.get("output_tokens") or 0
        r["cache_write"] += u.get("cache_creation_input_tokens") or 0
        r["cache_read"] += u.get("cache_read_input_tokens") or 0
    if not per_day:
        return

    project = os.path.basename(os.path.abspath(root))
    out_dir = os.path.join(root, "usage")
    os.makedirs(out_dir, exist_ok=True)
    log = os.path.join(out_dir, "usage-log.csv")

    rows = []
    if os.path.exists(log):
        with open(log, encoding="utf-8") as fh:
            rows = [r for r in csv.DictReader(fh) if r.get("session_id") != session]
    for day, r in per_day.items():
        total = r["input"] + r["output"] + r["cache_write"] + r["cache_read"]
        rows.append({"date": day, "session_id": session, "project": project, **r, "total": total})
    rows.sort(key=lambda r: (r["date"], r["session_id"]))

    with open(log, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)

    write_summary(rows, os.path.join(out_dir, "SUMMARY.md"))
    save_to_git(root)


def save_to_git(root):
    """Коммитит и пушит только usage/, чтобы данные не терялись и не висели несохранёнными."""
    def git(*args):
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=25)
    try:
        if git("rev-parse", "--abbrev-ref", "@{u}").returncode != 0:
            return  # у ветки нет удалённой пары — пушить некуда
        if not git("status", "--porcelain", "--", "usage").stdout.strip():
            return
        git("add", "--", "usage")
        git("commit", "-q", "-m", "Учёт токенов: автообновление", "--", "usage")
        git("push", "-q")
    except Exception:
        pass


def fmt(n):
    return f"{int(n):,}".replace(",", " ")


def write_summary(rows, path):
    by = {"day": defaultdict(lambda: defaultdict(int)),
          "month": defaultdict(lambda: defaultdict(int)),
          "year": defaultdict(lambda: defaultdict(int))}
    for r in rows:
        for kind, key in (("day", r["date"]), ("month", r["date"][:7]), ("year", r["date"][:4])):
            for f in FIELDS[3:]:
                by[kind][key][f] += int(r[f])
            by[kind][key]["sessions"] += 1

    def table(kind, title):
        lines = [f"## {title}", "",
                 "| Период | Сессий | Ввод | Вывод | Запись в кэш | Чтение из кэша | Всего |",
                 "|---|---:|---:|---:|---:|---:|---:|"]
        for k in sorted(by[kind], reverse=True):
            v = by[kind][k]
            lines.append(f"| {k} | {v['sessions']} | {fmt(v['input'])} | {fmt(v['output'])} | "
                         f"{fmt(v['cache_write'])} | {fmt(v['cache_read'])} | **{fmt(v['total'])}** |")
        return "\n".join(lines)

    body = ["# Расход токенов", "",
            "> Обновляется автоматически после каждого ответа Claude. Время — Ташкент (UTC+5).",
            "> Подробности по сессиям — `usage-log.csv`. Что значат колонки — `README.md`.", "",
            table("year", "По годам"), "", table("month", "По месяцам"), "",
            table("day", "По дням"), ""]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(body))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
