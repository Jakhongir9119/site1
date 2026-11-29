#!/usr/bin/env python3
"""YouTube Data API v3 для разбора конкурентов — бесплатная замена YouTube-части vidIQ.

Примеры:
    python3 scripts/yt.py channels "маркетинг для бизнеса" --region UZ --lang ru --limit 10
    python3 scripts/yt.py videos UCxxxxxxxx --limit 30

Ключ: переменная YOUTUBE_API_KEY. В облачной сессии Claude ключ подставляет прокси
(заголовок X-Goog-Api-Key), тогда переменная не нужна. Ключ в репозиторий не кладём.
Квота: бесплатно 10 000 единиц в день; поиск стоит 100, остальные запросы — по 1.
"""
import argparse
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from statistics import median

API_BASE = os.environ.get("YT_API_BASE", "https://www.googleapis.com/youtube/v3")
SHORT_MAX_S = 180  # эвристика: API не отличает Shorts, ≤3 мин считаем коротким
FRESH_DAYS = 3     # ролики моложе — ещё набирают просмотры, в базу медианы не идут


class YtError(Exception):
    pass


# --- чистые функции ---

def parse_duration(iso):
    """ISO 8601 (PT1M5S) → секунды; непонятное → None."""
    if not isinstance(iso, str):
        return None
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", iso)
    if not m or iso in ("P", "PT"):
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def outlier_score(views, baseline):
    """Во сколько раз ролик обогнал медиану канала. Мало данных или нет просмотров → None."""
    if views is None or len(baseline) < 3:
        return None
    med = median(baseline)
    if not med:
        return None
    return round(views / med, 1)


def _published(v):
    try:
        return datetime.fromisoformat(v["published"].replace("Z", "+00:00"))
    except Exception:
        return None


def rank_videos(videos, now=None):
    """Добавляет outlier и fresh, сортирует: сильнейшие выбросы сверху, без данных — в конце.

    Shorts и длинные ролики сравниваются только внутри своей группы.
    Свежие ролики (моложе FRESH_DAYS) получают оценку, но в базу медианы не входят.
    """
    now = now or datetime.now(timezone.utc)
    for v in videos:
        pub = _published(v)
        v["fresh"] = pub is not None and now - pub < timedelta(days=FRESH_DAYS)
    for v in videos:
        baseline = [o["views"] for o in videos
                    if o.get("views") is not None and not o["fresh"]
                    and bool(o.get("is_short")) == bool(v.get("is_short"))]
        v["outlier"] = outlier_score(v.get("views"), baseline)
    return sorted(videos, key=lambda v: (v["outlier"] is None, -(v["outlier"] or 0)))


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


# --- API ---

def api_get(endpoint, params):
    url = f"{API_BASE}/{endpoint}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={
        "X-Goog-Api-Key": os.environ.get("YOUTUBE_API_KEY", "proxy-injects-key"),
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        raise YtError(f"HTTP {e.code} {msg}".strip()) from None
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        raise YtError(str(getattr(e, "reason", e))) from None


def search_channels(query, region=None, lang=None, limit=10):
    params = {"part": "snippet", "type": "channel", "q": query, "maxResults": min(limit, 50)}
    if region:
        params["regionCode"] = region
    if lang:
        params["relevanceLanguage"] = lang
    ids = [it["id"]["channelId"] for it in api_get("search", params).get("items", [])
           if it.get("id", {}).get("channelId")]
    if not ids:
        return []
    out = []
    for it in api_get("channels", {"part": "snippet,statistics", "id": ",".join(ids)}).get("items", []):
        sn, st = it.get("snippet", {}), it.get("statistics", {})
        out.append({"id": it["id"], "title": sn.get("title"),
                    "subscribers": _int(st.get("subscriberCount")),
                    "videos": _int(st.get("videoCount")), "views": _int(st.get("viewCount")),
                    "country": sn.get("country"), "description": sn.get("description"),
                    "url": f"https://www.youtube.com/channel/{it['id']}"})
    return out


def recent_videos(channel_id, limit=30):
    """channel_id — UC... или @handle."""
    key = "forHandle" if channel_id.startswith("@") else "id"
    ch = api_get("channels", {"part": "contentDetails", key: channel_id}).get("items", [])
    if not ch:
        raise YtError(f"канал {channel_id} не найден")
    uploads = ch[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    items = api_get("playlistItems", {"part": "contentDetails", "playlistId": uploads,
                                      "maxResults": min(limit, 50)}).get("items", [])  # максимум 50 за запрос
    ids = [it["contentDetails"]["videoId"] for it in items]
    if not ids:
        return []
    videos = []
    for it in api_get("videos", {"part": "snippet,statistics,contentDetails",
                                 "id": ",".join(ids)}).get("items", []):
        sn, st = it.get("snippet", {}), it.get("statistics", {})
        dur = parse_duration(it.get("contentDetails", {}).get("duration"))
        videos.append({"id": it["id"], "title": sn.get("title"), "published": sn.get("publishedAt"),
                       "views": _int(st.get("viewCount")), "likes": _int(st.get("likeCount")),
                       "comments": _int(st.get("commentCount")), "duration_s": dur,
                       "is_short": dur is not None and dur <= SHORT_MAX_S,
                       "url": f"https://www.youtube.com/watch?v={it['id']}"})
    return rank_videos(videos)


def main(argv=None):
    ap = argparse.ArgumentParser(description="YouTube: поиск конкурентов и выбросы")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("channels", help="найти каналы по запросу")
    c.add_argument("query")
    c.add_argument("--region")
    c.add_argument("--lang")
    c.add_argument("--limit", type=int, default=10)
    v = sub.add_parser("videos", help="последние ролики канала с оценкой выброса")
    v.add_argument("channel_id", help="UC... или @handle")
    v.add_argument("--limit", type=int, default=30)
    a = ap.parse_args(argv)
    try:
        res = (search_channels(a.query, a.region, a.lang, a.limit) if a.cmd == "channels"
               else recent_videos(a.channel_id, a.limit))
    except YtError as e:
        hint = ""
        if "HTTP 400" in str(e) or "HTTP 403" in str(e):
            if not os.environ.get("YOUTUBE_API_KEY"):
                hint = " (вне облачной сессии задайте YOUTUBE_API_KEY)"
        print(f"Ошибка YouTube API: {e}{hint}", file=sys.stderr)
        return 1
    except (KeyError, TypeError, IndexError) as e:
        print(f"Ошибка YouTube API: неожиданный ответ ({e!r})", file=sys.stderr)
        return 1
    json.dump(res, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
