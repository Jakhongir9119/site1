import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import yt  # noqa: E402

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "yt.py")


# --- Task 1: чистые функции ---

def test_parse_duration():
    assert yt.parse_duration("PT1M5S") == 65
    assert yt.parse_duration("PT2H") == 7200
    assert yt.parse_duration("PT45S") == 45
    assert yt.parse_duration("P0D") == 0
    assert yt.parse_duration("garbage") is None
    assert yt.parse_duration(None) is None


def test_outlier_basic():
    assert yt.outlier_score(300, [100, 100, 100]) == 3.0
    assert yt.outlier_score(150, [100, 200, 50, 100]) == 1.5


def test_outlier_small_baseline():
    assert yt.outlier_score(300, [100, 100]) is None


def test_outlier_hidden_views():
    assert yt.outlier_score(None, [100, 100, 100]) is None
    assert yt.outlier_score(100, [0, 0, 0]) is None


def test_rank_videos_order():
    vids = [{"id": "a", "views": 100}, {"id": "b", "views": 1000},
            {"id": "c", "views": None}, {"id": "d", "views": 100}]
    ranked = yt.rank_videos(vids)
    assert [v["id"] for v in ranked] == ["b", "a", "d", "c"]
    assert ranked[0]["outlier"] == 10.0
    assert ranked[-1]["outlier"] is None


# --- Task 2: API и CLI (api_get подменяется) ---

def test_search_channels_skips_missing_channel_id(monkeypatch):
    def fake(endpoint, params):
        if endpoint == "search":
            return {"items": [{"id": {"channelId": "UC1"}}, {"id": {}}]}
        assert endpoint == "channels"
        assert params["id"] == "UC1"
        return {"items": [{"id": "UC1",
                           "snippet": {"title": "Kanal", "description": "d", "country": "UZ"},
                           "statistics": {"subscriberCount": "1200", "videoCount": "40", "viewCount": "99000"}}]}
    monkeypatch.setattr(yt, "api_get", fake)
    res = yt.search_channels("marketing")
    assert len(res) == 1
    assert res[0] == {"id": "UC1", "title": "Kanal", "subscribers": 1200, "videos": 40,
                      "views": 99000, "country": "UZ", "description": "d",
                      "url": "https://www.youtube.com/channel/UC1"}


def test_recent_videos_hidden_views(monkeypatch):
    def fake(endpoint, params):
        if endpoint == "channels":
            return {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}
        if endpoint == "playlistItems":
            return {"items": [{"contentDetails": {"videoId": v}} for v in ("v1", "v2", "v3", "v4")]}
        assert endpoint == "videos"
        stats = {"v1": {"viewCount": "100"}, "v2": {"viewCount": "100"},
                 "v3": {"viewCount": "900"}, "v4": {}}
        return {"items": [{"id": v,
                           "snippet": {"title": v, "publishedAt": "2026-11-01T00:00:00Z"},
                           "statistics": stats[v],
                           "contentDetails": {"duration": "PT59S" if v != "v3" else "PT10M"}}
                          for v in ("v1", "v2", "v3", "v4")]}
    monkeypatch.setattr(yt, "api_get", fake)
    res = yt.recent_videos("UC1")
    assert res[0]["id"] == "v3" and res[0]["outlier"] == 9.0 and res[0]["is_short"] is False
    hidden = [v for v in res if v["id"] == "v4"][0]
    assert hidden["views"] is None and hidden["outlier"] is None and hidden["is_short"] is True
    assert hidden["url"] == "https://www.youtube.com/watch?v=v4"


def test_cli_error_exit():
    env = dict(os.environ, YT_API_BASE="http://127.0.0.1:9/youtube/v3")
    p = subprocess.run([sys.executable, SCRIPT, "channels", "test"],
                       capture_output=True, text=True, env=env, timeout=30)
    assert p.returncode == 1
    assert "Ошибка YouTube API" in p.stderr
    assert "Traceback" not in p.stderr
