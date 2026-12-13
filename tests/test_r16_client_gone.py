"""A browser that hangs up before the answer (reload, closed tab, phone locking) is not an
error: the server neither prints a traceback nor tries to answer a second time."""
import types
import unittest
from unittest import mock

from goveelights import app_server


class Dead:
    def write(self, b):
        raise ConnectionAbortedError(10053, "An established connection was aborted")

    def flush(self):
        pass


class ClientGone(unittest.TestCase):
    def setUp(self):
        self.H = app_server.make_handler(types.SimpleNamespace(), lambda: None, None)

    def stub(self):
        h = mock.MagicMock()
        h.wfile = Dead()
        h.close_connection = False
        return h

    def test_a_closed_connection_while_writing_the_body_is_quiet(self):
        h = self.stub()
        self.H._send(h, 200, b'{"ok": true}')          # must not raise
        self.assertTrue(h.close_connection)

    def test_a_closed_connection_while_sending_headers_is_quiet(self):
        for err in (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            h = self.stub()
            h.end_headers.side_effect = err()
            self.H._send(h, 200, b"{}")
            self.assertTrue(h.close_connection, err.__name__)

    def test_json_answers_once(self):
        h = self.stub()
        h._send = lambda *a, **k: self.H._send(h, *a, **k)
        self.H._json(h, {"ok": True})
        self.assertEqual(h.send_response.call_count, 1)


if __name__ == "__main__":
    unittest.main()
