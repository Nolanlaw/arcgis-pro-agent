"""Exercise the standalone worker's path admission without an ArcPy license."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


WORKER = Path(__file__).resolve().parents[1] / "src" / "arcpy_worker.py"
WORKSPACE_ENV = "ARCGIS_PRO_AGENT_WORKSPACE_ROOT"
RUN_WITHOUT_ARCPY = """
import runpy
import sys
from types import SimpleNamespace
worker, request = sys.argv[1:]
sys.argv = [worker, request]
sys.modules["arcpy"] = SimpleNamespace(env=SimpleNamespace(), GetMessages=lambda *_: "")
runpy.run_path(worker, run_name="__main__")
"""


class WorkerRootTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="p1-0-worker-root-")
        self.addCleanup(temporary.cleanup)
        self.fixture = Path(temporary.name)
        self.workspace = self.fixture / "workspace with spaces"
        self.install = self.fixture / "installation"
        self.state = self.fixture / "runtime-state"
        for directory in (self.workspace, self.install, self.state):
            directory.mkdir()

    def script(self, directory):
        script = directory / "reviewed.py"
        script.write_text("RESULT = {'ran': True}\n", encoding="utf-8")
        return script

    def run_script(self, script, state=None, configured_root=None, **request_fields):
        state = self.state if state is None else state
        workers = state / "workers"
        workers.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=workers, suffix=".json", delete=False) as request:
            request_path = Path(request.name)
            request.write(json.dumps({
                "mode": "script", "scriptPath": str(script), **request_fields,
            }).encode("utf-8"))
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        if configured_root is None:
            env.pop(WORKSPACE_ENV, None)
        else:
            env[WORKSPACE_ENV] = str(configured_root)
        completed = subprocess.run(
            [sys.executable, "-B", "-c", RUN_WITHOUT_ARCPY, str(WORKER), str(request_path)],
            cwd=self.fixture, env=env, capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertTrue(request_path.with_suffix(".result.json").is_file(), completed.stderr)
        return completed.returncode, json.loads(request_path.with_suffix(".result.json").read_text(encoding="utf-8"))

    def test_explicit_root_admits_workspace_script_and_keeps_result_in_state(self):
        code, result = self.run_script(self.script(self.workspace), configured_root=self.workspace.name)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["execution_status"], "succeeded")
        self.assertEqual(result["script_result"], {"ran": True})
        self.assertEqual(Path(result["temporary_workspace"]).parent, self.state.resolve() / "workers")

    def test_explicit_root_rejects_install_and_state_scripts(self):
        for outside in (self.install, self.state):
            with self.subTest(outside=outside.name):
                code, result = self.run_script(
                    self.script(outside), configured_root=self.workspace, workspaceRoot=str(outside),
                )
                self.assertEqual(code, 1, result)
                self.assertEqual(result["execution_status"], "failed")
                self.assertEqual(result["error"], "Script must be inside this task project")
                self.assertNotIn("script_result", result)

    def test_empty_or_unset_root_retains_legacy_request_relative_workspace(self):
        legacy = self.fixture / "legacy"
        legacy.mkdir()
        script = self.script(legacy)
        for configured_root in (None, ""):
            with self.subTest(configured_root=configured_root):
                code, result = self.run_script(script, state=legacy / "state", configured_root=configured_root)
                self.assertEqual(code, 0, result)
                self.assertEqual(result["script_result"], {"ran": True})

    def test_invalid_configured_root_fails_before_execution(self):
        regular_file = self.fixture / "not-a-directory"
        regular_file.touch()
        script = self.script(self.workspace)
        for configured_root in (self.fixture / "missing", regular_file):
            with self.subTest(configured_root=configured_root.name):
                code, result = self.run_script(script, configured_root=configured_root)
                self.assertEqual(code, 1, result)
                self.assertEqual(result["execution_status"], "failed")
                self.assertIn(WORKSPACE_ENV, result["error"])
                self.assertIn("existing directory", result["error"])
                self.assertNotIn("temporary_workspace", result)


if __name__ == "__main__":
    unittest.main()
