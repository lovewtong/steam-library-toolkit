import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

from steam_library_toolkit.cli import collect
from steam_library_toolkit.sources import auth, http
from steam_library_toolkit.sources.reconcile import AccountMismatchError


ACCOUNT = "76561198000000001"
RESULT = json.dumps({"event": "result", "steam_id": ACCOUNT})
PRIVATE = "private-worker-canary"


class ClientCleanupTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(auth, "saved_credentials", return_value=(ACCOUNT, PRIVATE)))
        self.enterContext(patch.object(auth.shutil, "which", return_value="node"))
        self.enterContext(patch.object(auth.urllib.request, "proxy_bypass", return_value=True))

    def test_real_helper_hangs_after_result_and_is_reaped(self):
        popen = subprocess.Popen
        children = []

        def launch(args, **kwargs):
            script = f"import sys,time; sys.stdin.read(); print({RESULT!r}, flush=True); time.sleep(30)"
            child = popen([sys.executable, "-I", "-B", "-c", script], **kwargs)
            children.append(child)
            return child

        with patch.object(auth.subprocess, "Popen", side_effect=launch), self.assertRaises(auth.AuthError) as error:
            auth.collect_client(timeout=2, on_progress=lambda _: None)
        self.assertEqual(error.exception.code, "HELPER_EXIT_TIMEOUT")
        self.assertIsNotNone(children[0].poll())
        self.assertTrue(children[0].stdout.closed)
        self.assertTrue(children[0].stdin.closed)

    def test_exit_and_cleanup_timeouts_keep_sanitized_cli_diagnostic(self):
        process = Mock(stdin=io.StringIO(), stdout=io.StringIO(RESULT))
        process.poll.return_value = None
        process.wait.side_effect = subprocess.TimeoutExpired(PRIVATE, 5)
        console = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "library.json"
            args = ["collect", "--source", "client", "--no-store", "-o", str(output)]
            with patch.object(sys, "argv", args), patch.object(collect, "load_config", return_value={}), \
                    patch.object(auth.subprocess, "Popen", return_value=process), \
                    patch("steam_library_toolkit.storage.runs.new_run_metadata", return_value={"run_id": "00000000000040008000000000000001"}), \
                    redirect_stderr(console), redirect_stdout(console), self.assertRaises(SystemExit) as error:
                collect.main()
            self.assertEqual(error.exception.code, 1)
            self.assertFalse(output.exists())
            self.assertFalse(output.with_suffix(".current.json").exists())
            diagnostic = next(Path(directory).rglob("diagnostic.json")).read_text(encoding="utf-8")
            self.assertEqual(json.loads(diagnostic)["sources"]["client_library"]["error_code"], "HELPER_EXIT_TIMEOUT")
            self.assertIn("HELPER_EXIT_TIMEOUT", console.getvalue())
            self.assertNotIn("Traceback", console.getvalue())
            self.assertNotIn(PRIVATE, diagnostic + console.getvalue())
        process.kill.assert_called_once()
        self.assertTrue(all(0 < call.kwargs["timeout"] <= 5 for call in process.wait.call_args_list))

    def test_kill_race_and_cleanup_timeout_do_not_mask_interrupt(self):
        process = Mock(stdin=io.StringIO(), stdout=io.StringIO(RESULT))
        process.poll.return_value = None
        process.wait.side_effect = [KeyboardInterrupt(), subprocess.TimeoutExpired(PRIVATE, 2)]
        process.kill.side_effect = ProcessLookupError(PRIVATE)
        with patch.object(auth.subprocess, "Popen", return_value=process), self.assertRaises(KeyboardInterrupt):
            auth.collect_client(on_progress=lambda _: None)
        self.assertEqual(process.wait.call_count, 2)
        self.assertTrue(process.stdout.closed)


class HTTPCleanupTests(unittest.TestCase):
    def test_drain_timeout_preserves_deadline_cancellation_and_interrupt(self):
        for original, message in ((requests.Timeout, "HTTP_DEADLINE_EXCEEDED"),
                                  (http.RequestCancelled, "HTTP_CANCELLED"), (KeyboardInterrupt, "")):
            with self.subTest(original=original):
                process = Mock()
                process.poll.return_value = None
                timeout = subprocess.TimeoutExpired(PRIVATE, 2)
                process.communicate.side_effect = [KeyboardInterrupt() if original is KeyboardInterrupt else timeout, timeout]
                process.wait.side_effect = timeout
                cancel = Mock()
                cancel.is_set.side_effect = [False, False, original is http.RequestCancelled]
                with patch.object(http.subprocess, "Popen", return_value=process), patch.object(http, "time") as clock, \
                        self.assertRaises(original) as error:
                    clock.monotonic.side_effect = [0, 0, 1]
                    http.request_once("https://example.invalid", params={"key": PRIVATE}, timeout=1,
                                      deadline=1, cancel_event=cancel)
                self.assertEqual(str(error.exception), message)
                process.kill.assert_called_once()
                self.assertEqual(process.communicate.call_count, 2)
                self.assertTrue(0 < process.communicate.call_args.kwargs["timeout"] <= 2)
                self.assertTrue(0 < process.wait.call_args.kwargs["timeout"] <= 2)

    def test_completed_worker_is_not_drained_twice(self):
        process = Mock()
        process.communicate.side_effect = [(b'{"status":200,"headers":{},"body":"b2s="}', None)]
        with patch.object(http.subprocess, "Popen", return_value=process):
            response = http.request_once("https://example.invalid", params={}, timeout=1,
                                         deadline=http.time.monotonic() + 5)
        self.assertEqual(response.content, b"ok")
        process.kill.assert_not_called()


class CollectionIdentityTests(unittest.TestCase):
    def test_invalid_cli_account_fails_before_collection(self):
        for value in ("７" * 17, ACCOUNT[:-1] + "²", ""):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as directory:
                args = ["collect", "--account", value, "-o", str(Path(directory) / "output.json")]
                with patch.object(sys, "argv", args), patch.object(collect, "collect") as run, \
                        redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                    collect.main()
                self.assertEqual(error.exception.code, 2)
                run.assert_not_called()
                self.assertFalse(list(Path(directory).iterdir()))

    def test_non_ascii_helper_account_cannot_bind_collection(self):
        with patch.object(collect, "load_config", return_value={}), \
                patch.object(collect, "collect_client", return_value={"steam_id": "７" * 17}), \
                self.assertRaises(AccountMismatchError):
            collect.collect(fetch_store=False, use_client=True, use_api=False)
