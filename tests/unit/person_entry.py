"""What the host's token gate does for an authenticated request, for tests that mount blueprints on a bare Flask app.

akasa's HTTP route wrapper invents no origin (Origins and Authority, Layer 0): the entry names it. A bare Flask app
has no token gate, so `as_person(app)` opens a person's frame ('ui' by default) around each request instead, unless
the test already opened a frame (a test that checks a machine is refused calls the client inside an 'mcp' frame).
"""
from flask import g

from akasa.context import execution_frame, get_current_frame


def as_person(app, origin="ui"):
    @app.before_request
    def _open_person_frame():
        if get_current_frame() is not None:
            return
        frame = execution_frame(origin=origin)
        frame.__enter__()
        g._person_frame = frame

    @app.teardown_request
    def _close_person_frame(_exc):
        frame = g.pop("_person_frame", None)
        if frame is not None:
            frame.__exit__(None, None, None)

    return app
