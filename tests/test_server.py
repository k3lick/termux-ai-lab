import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent


def _request(method, url, payload=None, token=None, timeout=5):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-Pair-Token"] = token
    req = Request(url, data=data, headers=headers, method=method)
    with urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
        return resp.status, json.loads(body) if body else None


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.log_path = Path(cls.tmp.name) / "server.log"
        cls.port = 3779
        cls.token = "test-token-123"
        env = os.environ.copy()
        env.update({
            "HOST": "127.0.0.1",
            "PORT": str(cls.port),
            "PAIR_TOKEN": cls.token,
            "LOG_LEVEL": "INFO",
            "PYTHONUNBUFFERED": "1",
        })
        for k in ("OPENAI_API_KEY", "OLLAMA_HOST"):
            env.pop(k, None)
        cls.log_file = open(cls.log_path, "wb")
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py")],
            cwd=cls.tmp.name,
            env=env,
            stdout=cls.log_file,
            stderr=subprocess.STDOUT,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"
        deadline = time.time() + 10
        last_err = None
        while time.time() < deadline:
            try:
                status, body = _request("GET", cls.base + "/healthz", timeout=1)
                if status == 200 and body.get("status") == "ok":
                    return
            except Exception as e:  # noqa: BLE001
                last_err = e
                time.sleep(0.2)
        raise RuntimeError(f"server did not start: {last_err}")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=5)
        except Exception:
            cls.proc.kill()
        try:
            cls.log_file.close()
        except Exception:
            pass
        cls.tmp.cleanup()

    def test_healthz(self):
        status, body = _request("GET", self.base + "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertIn("timestamp", body)

    def test_session_create_list_and_chat_demo(self):
        status, body = _request("POST", self.base + "/sessions", {"title": "Test"}, token=self.token)
        self.assertEqual(status, 201)
        sid = body["session"]["id"]
        status, body = _request("GET", self.base + "/sessions", token=self.token)
        self.assertEqual(status, 200)
        self.assertIn(sid, [s["id"] for s in body["sessions"]])

        status, body = _request("POST", self.base + "/chat", {"session_id": sid, "message": "hello from test"}, token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body["session_id"], sid)
        self.assertTrue(body["demo"])
        self.assertIn("demo model", body["reply"].lower())
        self.assertIn("hello from test", body["reply"])

        status, body = _request("GET", self.base + f"/sessions/{sid}", token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(len(body["messages"]), 2)

    def test_auth_required_for_protected_routes(self):
        try:
            _request("GET", self.base + "/status")
            self.fail("expected unauthorized")
        except Exception as e:
            self.assertIn("401", str(e))

    def test_key_redaction_in_logs(self):
        secret = "sk-SECRET1234567890"
        try:
            _request("POST", self.base + "/chat", {"session_id": "missing", "message": f"use {secret}"}, token=self.token)
        except Exception:
            pass
        time.sleep(0.2)
        log = self.log_path.read_text(errors="ignore")
        self.assertNotIn(secret, log)
        self.assertNotIn("SECRET1234567890", log)


if __name__ == "__main__":
    unittest.main()
