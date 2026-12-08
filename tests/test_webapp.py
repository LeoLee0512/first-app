import json
import os
import socket
import subprocess
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mechanics_mvp.auth import AuthService
from mechanics_mvp.webapp import (
    MechanicsWebHandler,
    report_project_payload,
    runtime_version_payload,
    solve_project_payload,
)


class WebAppTests(unittest.TestCase):
    def test_solve_project_payload_returns_result_dict(self):
        payload = {
            "materials": [{"id": "steel", "E": "200 GPa"}],
            "sections": [{"id": "default", "A": "10000 mm^2", "I": "80000000 mm^4"}],
            "nodes": [
                {"id": "N1", "x": "0 m", "y": "0 m", "restraints": ["ux", "uy", "rz"]},
                {"id": "N2", "x": "4 m", "y": "0 m"},
            ],
            "elements": [
                {
                    "id": "E1",
                    "node_i": "N1",
                    "node_j": "N2",
                    "material": "steel",
                    "section": "default",
                }
            ],
            "loads": {"nodes": [{"node": "N2", "fy": "-10 kN"}]},
        }

        result = solve_project_payload(payload)

        self.assertIn("displacements", result)
        self.assertIn("reactions", result)
        self.assertIn("element_end_forces", result)
        self.assertIn("summary", result)
        self.assertLess(result["displacements"]["N2"]["uy"], 0.0)
        self.assertAlmostEqual(result["reactions"]["N1"]["fy"], 10_000.0)

    def test_report_project_payload_returns_pdf(self):
        payload = {
            "materials": [{"id": "steel", "E": "200 GPa"}],
            "sections": [{"id": "default", "A": "10000 mm^2", "I": "80000000 mm^4"}],
            "nodes": [
                {"id": "N1", "x": "0 m", "y": "0 m", "restraints": ["ux", "uy", "rz"]},
                {"id": "N2", "x": "2 m", "y": "0 m"},
            ],
            "elements": [
                {
                    "id": "E1",
                    "node_i": "N1",
                    "node_j": "N2",
                    "material": "steel",
                    "section": "default",
                }
            ],
            "loads": {"nodes": [{"node": "N2", "fy": "-10 kN"}]},
        }

        report = report_project_payload(payload)

        self.assertTrue(report.startswith(b"%PDF-1.4"))

    def test_handler_sets_socket_timeout_supports_head_and_secures_404s(self):
        self.assertIsNotNone(MechanicsWebHandler.timeout)
        self.assertGreater(MechanicsWebHandler.timeout, 0)

        server = ThreadingHTTPServer(("127.0.0.1", 0), MechanicsWebHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            for path in ("/", "/api/version"):
                with urlopen(Request(base_url + path, method="HEAD"), timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.read(), b"")
                    self.assertGreater(int(resp.headers["Content-Length"]), 0)
                    self.assertEqual(resp.headers["X-Frame-Options"], "DENY")

            with self.assertRaises(HTTPError) as api_404:
                urlopen(base_url + "/api/unknown-endpoint", timeout=5)
            self.assertEqual(api_404.exception.code, 404)
            self.assertEqual(api_404.exception.headers["X-Frame-Options"], "DENY")
            self.assertIn("application/json", api_404.exception.headers.get("Content-Type", ""))
            api_err = json.loads(api_404.exception.read().decode("utf-8"))
            self.assertIn("error", api_err)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_slow_body_uploads_do_not_starve_solve_slots(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), MechanicsWebHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address[:2]
        stalled_sockets: list[socket.socket] = []
        try:
            partial = (
                f"POST /api/solve HTTP/1.0\r\nHost: {host}\r\n"
                "Content-Type: application/json\r\nContent-Length: 128\r\n\r\n{"
            ).encode("ascii")
            for _ in range(2):
                sock = socket.create_connection((host, port), timeout=5)
                sock.sendall(partial)
                stalled_sockets.append(sock)

            valid_project = {
                "materials": [{"id": "steel", "E": "200 GPa"}],
                "sections": [{"id": "default", "A": "10000 mm^2", "I": "80000000 mm^4"}],
                "nodes": [
                    {"id": "N1", "x": "0 m", "y": "0 m", "restraints": ["ux", "uy", "rz"]},
                    {"id": "N2", "x": "2 m", "y": "0 m"},
                ],
                "elements": [{"id": "E1", "node_i": "N1", "node_j": "N2", "material": "steel", "section": "default"}],
                "loads": {"nodes": [{"node": "N2", "fy": "-10 kN"}]},
            }
            req = Request(
                f"http://{host}:{port}/api/solve",
                data=json.dumps(valid_project).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                solved = json.loads(resp.read().decode("utf-8"))
                self.assertAlmostEqual(solved["reactions"]["N1"]["fy"], 10_000.0)
        finally:
            for sock in stalled_sockets:
                sock.close()
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_runtime_version_caches_git_subprocess_queries(self):
        import mechanics_mvp.webapp as webapp_mod

        if hasattr(webapp_mod._git_short_commit, "cache_clear"):
            webapp_mod._git_short_commit.cache_clear()
        if hasattr(webapp_mod._git_is_dirty, "cache_clear"):
            webapp_mod._git_is_dirty.cache_clear()

        fake_completed = subprocess.CompletedProcess(args=["git"], returncode=0, stdout="abcdef1\n", stderr="")
        clean_env = {k: v for k, v in os.environ.items() if k not in {"MECHANICS_GIT_COMMIT", "MECHANICS_GIT_DIRTY"}}
        with patch.dict(os.environ, clean_env, clear=True):
            with patch("mechanics_mvp.webapp.subprocess.run", return_value=fake_completed) as run_mock:
                first = runtime_version_payload()
                second = runtime_version_payload()
        self.assertEqual(first["git_commit"], "abcdef1")
        self.assertEqual(second["git_commit"], "abcdef1")
        self.assertEqual(run_mock.call_count, 2)

    def test_internal_auth_exception_is_logged_without_leaking_details(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), MechanicsWebHandler)
        broken_auth = MagicMock(spec=AuthService)
        broken_auth.session.side_effect = RuntimeError("secret-db-password-leak")
        server.auth_service = broken_auth
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with self.assertLogs("mechanics_mvp.webapp", level="ERROR") as captured_logs:
                with self.assertRaises(HTTPError) as err:
                    urlopen(base_url + "/api/auth/session", timeout=5)
            self.assertEqual(err.exception.code, 500)
            body_text = err.exception.read().decode("utf-8")
            self.assertNotIn("secret-db-password-leak", body_text)
            self.assertTrue(any("RuntimeError" in entry for entry in captured_logs.output))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
