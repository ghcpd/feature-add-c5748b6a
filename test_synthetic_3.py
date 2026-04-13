"""Synthetic tests for session access tracking regression.

These tests verify that Flask correctly tracks whether a session was accessed
during a request, and that the ``Vary: Cookie`` response header is only
present when the session was actually used by the application code.
"""
import flask


def _make_app():
    """Create a minimal Flask app for testing session access tracking."""
    app = flask.Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test-key")

    @app.get("/no-session")
    def no_session():
        return "hello"

    @app.get("/read-session")
    def read_session():
        return flask.session.get("value", "none")

    @app.post("/write-session")
    def write_session():
        flask.session["value"] = flask.request.form["v"]
        return "ok"

    @app.get("/empty-view")
    def empty_view():
        return ""

    return app


def test_no_vary_cookie_when_session_not_accessed():
    """When a view does not access the session at all, the response must
    NOT include a ``Vary: Cookie`` header.  This is important for correct
    HTTP caching behaviour — responses that don't depend on cookies should
    be cacheable regardless of whether the client sends a cookie.
    """
    app = _make_app()
    client = app.test_client()
    rv = client.get("/no-session")
    assert rv.status_code == 200
    assert "cookie" not in rv.vary, (
        "Vary header should not contain 'Cookie' when the session was never accessed"
    )


def test_vary_cookie_present_when_session_read():
    """When a view reads from the session, the response must include a
    ``Vary: Cookie`` header so caches know the response depends on cookies.
    """
    app = _make_app()
    client = app.test_client()
    rv = client.get("/read-session")
    assert rv.status_code == 200
    assert "cookie" in rv.vary, (
        "Vary header should contain 'Cookie' when the session was read"
    )


def test_vary_cookie_present_when_session_written():
    """When a view writes to the session, the response must include a
    ``Vary: Cookie`` header.
    """
    app = _make_app()
    client = app.test_client()
    rv = client.post("/write-session", data={"v": "42"})
    assert rv.status_code == 200
    assert "cookie" in rv.vary


def test_session_accessed_flag_not_set_without_access():
    """The internal ``session.accessed`` flag must remain False when no
    application code touched the session during request handling.
    """
    app = _make_app()
    with app.test_client() as client:
        client.get("/no-session")
        ctx = flask.globals.app_ctx._get_current_object()
        assert not ctx._session.accessed, (
            "session.accessed should be False when view did not use the session"
        )


def test_session_accessed_flag_set_on_read():
    """The ``session.accessed`` flag must be True when application code
    reads from the session.
    """
    app = _make_app()
    with app.test_client() as client:
        client.get("/read-session")
        ctx = flask.globals.app_ctx._get_current_object()
        assert ctx._session.accessed


def test_empty_response_no_vary_cookie():
    """A view returning an empty string without touching the session
    must not add ``Vary: Cookie``.
    """
    app = _make_app()
    client = app.test_client()
    rv = client.get("/empty-view")
    assert rv.status_code == 200
    assert "cookie" not in rv.vary


def test_multiple_requests_session_access_independent():
    """Session access tracking must be independent per-request. A first
    request that reads the session should not cause a subsequent request
    (that does NOT read the session) to include ``Vary: Cookie``.
    """
    app = _make_app()
    client = app.test_client()

    # First request reads session
    rv1 = client.get("/read-session")
    assert "cookie" in rv1.vary

    # Second request does NOT read session
    rv2 = client.get("/no-session")
    assert "cookie" not in rv2.vary, (
        "Session access tracking should be per-request; a previous request "
        "that accessed the session should not affect subsequent responses."
    )
