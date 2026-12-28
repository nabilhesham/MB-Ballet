"""
A database that cannot be reached, mid-shift rather than at startup.

Startup has explained this in plain language for a long time; the same
failure an hour later escaped every route as a raw driver exception, so the
console got the eighty-line ServerDescription wall per request and the
browser got a bare 500 whose body is not even JSON -- which the admin's
fetch wrapper read as "request failed". The academy hit it when one Atlas
shard stopped resolving mid-afternoon.
"""
import pytest
from fastapi.testclient import TestClient

import config
import repo as data
import server

pymongo_errors = pytest.importorskip("pymongo.errors")
ServerSelectionTimeoutError = pymongo_errors.ServerSelectionTimeoutError
ConfigurationError = pymongo_errors.ConfigurationError
OperationFailure = pymongo_errors.OperationFailure
DuplicateKeyError = pymongo_errors.DuplicateKeyError


@pytest.fixture
def client(academy):
    with TestClient(server.app) as c:
        c.academy = academy
        yield c


def _breaks(monkeypatch, exc):
    """
    Make the dashboard's first act fail, then classify as the hosted backend.

    In that order on purpose: the client fixture above runs the real
    lifespan, which connects -- so switching the backend before it exists
    would send startup at an Atlas that is not there.
    """
    import api.dashboard as dash
    monkeypatch.setattr(dash.data, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(exc))
    monkeypatch.setattr(config, "backend", lambda: config.MONGO)


@pytest.fixture
def on_mongo(monkeypatch):
    """Classify as the hosted backend without talking to one."""
    monkeypatch.setattr(config, "backend", lambda: config.MONGO)


def test_sqlite_never_reports_an_outage(monkeypatch):
    """
    Not a gap. SQLite is a file on the same disk as the process, so there is
    no unreachable state to be in -- a failure there is the disk or the file
    itself, and a sentence about the internet would send somebody the wrong
    way entirely.
    """
    monkeypatch.setattr(config, "backend", lambda: config.SQLITE)
    assert data.outage(ServerSelectionTimeoutError("No replica set members")) is None


def test_a_failed_srv_lookup_is_recognised_though_it_is_not_a_connection_error(
        on_mongo):
    """
    **The one the academy actually had, and the one a narrower rule misses.**
    `mongodb+srv://` resolves its host list before any socket is opened, so
    pymongo files a DNS failure as ConfigurationError -- outside the
    ConnectionFailure family that every other unreachable case belongs to.
    Recognising only that family would have skipped precisely this.
    """
    advice = data.outage(ConfigurationError(
        "The DNS query name does not exist: _mongodb._tcp.c0.example.net."))
    assert advice and "mongodb://host1" in advice


def test_the_three_causes_are_told_apart(on_mongo):
    """They need different actions from different people, so one message for
    all three would be no better than the dump it replaces."""
    cert = data.outage(ServerSelectionTimeoutError(
        "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"))
    assert cert and "fault in the" in cert and "certifi" in cert

    nothing = data.outage(ServerSelectionTimeoutError(
        "No replica set members match selector, Timeout: 20.0s"))
    assert nothing and "Network Access" in nothing
    assert nothing != cert


def test_an_answer_from_the_database_is_not_an_outage(on_mongo):
    """
    A bug keeps its traceback. The database answered in each of these, so
    nothing is unreachable: not-authorised and a duplicate key are faults in
    this app or its settings, and a ConfigurationError that is not about DNS
    is a malformed URI.
    """
    assert data.outage(OperationFailure("not authorized on mb_ballet")) is None
    assert data.outage(DuplicateKeyError("E11000 duplicate key")) is None
    assert data.outage(ConfigurationError("Invalid URI scheme")) is None
    assert data.outage(ValueError("ordinary bug")) is None


def test_an_outage_answers_503_in_words_the_two_surfaces_both_read(
        client, monkeypatch):
    """
    One body, two readers. The admin's `api()` throws `data.error`; the
    kiosk's `show()` renders a verdict from `granted`/`message` and treats
    neither as optional. A surface that had to special-case an outage would
    be a second place for this to be got wrong.
    """
    _breaks(monkeypatch,
            ServerSelectionTimeoutError("No replica set members match selector"))

    r = client.get("/api/dashboard")
    assert r.status_code == 503, r.status_code
    body = r.json()
    assert body["granted"] is False
    assert body["error"] == body["message"] == data.PLAIN
    assert "Network Access" in body["detail"]
    assert "ServerSelectionTimeoutError" in body["technical"]
    # The sentence reception reads must not be the driver's words.
    assert "ServerSelectionTimeoutError" not in body["error"]


def test_the_outage_reply_is_still_told_not_to_cache(client, monkeypatch):
    """
    It is caught inside `cache_policy` for exactly this: a 503 a browser felt
    free to reuse would outlive the outage, and the screen would go on saying
    the database is down after it came back.
    """
    _breaks(monkeypatch,
            ServerSelectionTimeoutError("No replica set members match selector"))

    r = client.get("/api/dashboard")
    assert "no-store" in r.headers["Cache-Control"]


def test_an_ordinary_bug_is_not_swallowed(client, monkeypatch):
    """
    The one thing a handler written to make failures quieter must not do.
    `outage()` answers None and the exception goes on exactly as before.
    """
    _breaks(monkeypatch, ValueError("a real bug"))

    with pytest.raises(ValueError, match="a real bug"):
        client.get("/api/dashboard")


def test_the_console_names_the_cause_and_the_screen_does_not(capsys, on_mongo):
    """
    The split door.py already makes: the sentence is for the counter, the
    cause and the driver's own words are for the console, which is the only
    thing that explains a fault weeks later.
    """
    server._outage_or_raise(ServerSelectionTimeoutError("No replica set members"))
    out = capsys.readouterr().out
    assert "Database unreachable" in out
    assert "Network Access" in out
    assert "ServerSelectionTimeoutError" in out
