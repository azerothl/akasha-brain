from datetime import date, timedelta
import gc
import json
import sys
import tkinter as tk
from urllib.parse import parse_qs, urlsplit

import pytest

from akasha_brain import youtube_oauth as oauth
from akasha_brain.desktop_youtube import YouTubeConversation, present_report
from akasha_brain.service_registry import ServiceError
from akasha_brain.youtube_analytics import YouTubeAnalytics
from bench.run_g13_youtube import replay


@pytest.mark.skipif(sys.platform != "win32", reason="Rejeu Tk avec le coffre Windows")
def test_desktop_youtube_consent_reports_isolation_and_revocation(tmp_path, monkeypatch):
    channel = "UC" + "X" * 22
    client = tmp_path / "oauth.json"
    client.write_text(json.dumps({"installed": {"client_id": "fixture.apps.googleusercontent.com"}}), encoding="utf8")
    end = date(2026, 11, 16)
    today = date(2026, 11, 18)
    monkeypatch.setattr(YouTubeAnalytics, "last_completed_day", lambda _: today)
    monkeypatch.setattr(oauth, "browser_code", lambda _: ("code", "http://127.0.0.1:6666/callback", "verifier"))

    def https(method, host, path, *, form=None, access=None):
        if host == oauth.TOKEN_HOST:
            assert method == "POST"
            if path == "/revoke":
                assert form["token"] == "test-refresh"
                return 200, b""
            assert path == "/token"
            response = {"scope": " ".join(oauth.SCOPES), "access_token": "test-access", "token_type": "Bearer"}
            if form["grant_type"] == "authorization_code":
                response["refresh_token"] = "test-refresh"
            else:
                assert form["refresh_token"] == "test-refresh"
            return 200, json.dumps(response).encode()
        assert (host, method, access) == (oauth.ANALYTICS_HOST, "GET", "test-access")
        query = parse_qs(urlsplit(path).query)
        assert query["ids"] == [f"channel=={channel}"]
        start = date.fromisoformat(query["startDate"][0])
        requested_end = date.fromisoformat(query["endDate"][0])
        assert requested_end in (today, end) and (requested_end - start).days == 27
        count = (min(end, requested_end) - start).days + 1
        response = {"columnHeaders": [{"name": key} for key in ("day", "views", "estimatedMinutesWatched")],
                    "rows": [[(start + timedelta(days=i)).isoformat(), 20, 5] for i in range(count)]}
        return 200, json.dumps(response).encode()

    monkeypatch.setattr(oauth, "https", https)
    # Finaliser les objets Tk des tests précédents sur le fil principal avant le rejeu.
    gc.collect()
    root = tk.Tk()
    try:
        result = replay(root, tmp_path / "runs", client, channel, end)
    finally:
        root.destroy()
        gc.collect()
    assert result["status"] == "passed"
    assert result["complete"]["views"] == 560 and result["complete"]["watch_minutes"] == 140
    assert result["partial"]["days_returned"] == 26
    assert result["session_isolation"] and result["google_revoked"] and result["post_revocation_network_calls"] == 0


def test_channel_choice_requires_an_exact_id_when_several_are_authorized():
    rows = [{"channel": key, "state": "connected", "connection": key + "-grant"} for key in ("first", "second")]

    class Store:
        def connections(self, session):
            assert session == "test"
            return rows

    with pytest.raises(ServiceError, match="youtube_channel_choice"):
        YouTubeConversation.select_connection(Store(), "test", None, "report")
    assert YouTubeConversation.select_connection(Store(), "test", "second", "report") == "second-grant"
    with pytest.raises(ServiceError, match="connection_unavailable"):
        YouTubeConversation.select_connection(Store(), "test", "other", "report")


def test_empty_period_does_not_display_zeros():
    result = present_report({
        "provenance": {"channel": "test", "observed_at": "2026-11-19T12:00:00+00:00",
                       "destination": "https://youtubeanalytics.googleapis.com/v2/reports"},
        "result": {"requested_start": "2026-10-22", "requested_end": "2026-11-18", "days_returned": 0},
    })
    assert "Aucun jour disponible" in result and "0 vues" not in result
