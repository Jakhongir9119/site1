# Разбор конкурентов — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Скилл и YouTube-скрипт для поиска и разбора конкурентов вместо vidIQ.
**Architecture:** Скилл описывает процесс и формат отчёта; данные — IG Radar (Instagram) и `scripts/yt.py` (YouTube Data API v3, только stdlib); результаты — файлы в репозитории.
**Tech Stack:** Python 3 stdlib (`urllib`, `json`, `statistics`), pytest.
**Spec:** `docs/superpowers/specs/2026-11-29-konkurent-razbor-design.md`

## Global Constraints

- Ключ API — только из переменной `YOUTUBE_API_KEY` или подстановкой прокси (заголовок `X-Goog-Api-Key`); в репозиторий не пишется.
- Нет данных → `null` в JSON / «нет данных» в отчёте.
- Отчёты — на русском; адаптация для аудитории — на узбекском (латиница, «siz»).

## Review Focus

- Канал с < 3 роликами: оценка выброса = `null`, а не деление на ноль.
- Ролик со скрытыми просмотрами (нет `viewCount`): `views = null`, не падение.
- Нет ключа / ошибка API: понятное сообщение в stderr, код выхода 1, без трейсбека.
- Shorts vs длинные: длительность ≤ 180 c помечается `is_short: true`.
- Ответ поиска без `channelId`: такой элемент пропускается.

---

### Task 1: `scripts/yt.py` — чистые функции

**Files:** Create `scripts/yt.py`; Test `tests/test_yt.py`

**Produces:**
- `parse_duration(iso: str) -> int | None` — `"PT1M5S"` → `65`, `"PT2H"` → `7200`, мусор → `None`
- `outlier_score(views: int | None, baseline: list[int]) -> float | None` — `views / median(baseline)`, округл. до 1 знака; `None` если `views is None` или `len(baseline) < 3` или медиана 0
- `rank_videos(videos: list[dict]) -> list[dict]` — добавляет `outlier` (база — просмотры всех роликов списка, кроме `None`), сортирует по `outlier` убыв., `None` в конце

- [ ] Тесты: `test_parse_duration`, `test_outlier_basic` (`outlier_score(300,[100,100,100])==3.0`), `test_outlier_small_baseline` (`None` при 2 значениях), `test_outlier_hidden_views`, `test_rank_videos_order`
- [ ] Реализация, `pytest tests -q` → PASS, коммит

### Task 2: `scripts/yt.py` — вызовы API и CLI

**Consumes:** Task 1. **Produces:**
- `api_get(endpoint: str, params: dict) -> dict` — `https://www.googleapis.com/youtube/v3/<endpoint>`, заголовок `X-Goog-Api-Key`; при ошибке — `YtError`
- `search_channels(query, region=None, lang=None, limit=10) -> list[dict]` — `{id,title,subscribers,videos,views,country,description}`
- `recent_videos(channel_id, limit=30) -> list[dict]` — через плейлист загрузок; `{id,title,published,views,likes,comments,duration_s,is_short,url}`, затем `rank_videos`
- CLI: `yt.py channels "<запрос>" [--region UZ] [--lang ru] [--limit N]`, `yt.py videos <channel_id> [--limit N]` → JSON в stdout

- [ ] Тест: `test_search_channels_skips_missing_channel_id`, `test_recent_videos_hidden_views` (подмена `api_get`)
- [ ] Тест: `test_cli_error_exit` — без сети/ключа код выхода 1, сообщение в stderr
- [ ] Реализация, PASS, коммит

### Task 3: Скилл и база

**Files:** Create `.claude/skills/konkurent-razbor/SKILL.md`, `data/competitors.csv`; Modify `CLAUDE.md`, `PROGRESS.md`

- [ ] SKILL.md: триггеры, процесс (запросы → поиск → фильтр релевантности → топ-выбросы → хуки/транскрипты → воронка → сохранение), формат отчёта A–D, правила экономии кредитов
- [ ] `competitors.csv` с заголовком: `date_added,platform,handle,url,region,followers,positioning,offer,funnel,status,notes`
- [ ] Заполнить `CLAUDE.md` проекта, обновить `PROGRESS.md`, коммит
