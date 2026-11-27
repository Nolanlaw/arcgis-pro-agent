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
from contextlib import nullcontext
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
worker, request = sys.argv[1:]
sys.path.insert(0, str(Path(worker).parent))
sys.argv = [worker, request]
def get_count(source):
    count = len(Path(source).read_text(encoding="utf-8").splitlines()) - 1
    return SimpleNamespace(outputCount=1, getOutput=lambda _: count, getMessages=lambda: "")
sys.modules["arcpy"] = SimpleNamespace(
    env=SimpleNamespace(), GetMessages=lambda *_: "", EnvManager=lambda **_: nullcontext(),
    ListTools=lambda: ["GetCount_management"],
    GetParameterInfo=lambda _: [
        SimpleNamespace(name="source", direction="Input", parameterType="Required", datatype="Table"),
        SimpleNamespace(name="count", direction="Output", parameterType="Derived", datatype="Long"),
    ],
    GetCount_management=get_count,
    Exists=lambda value: Path(value).exists(),
)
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

    def run_script(self, script, state=None, configured_root=None, *, read_mounts=(), write_mounts=(), **request_fields):
        state = self.state if state is None else state
        workers = state / "workers"
        workers.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=workers, suffix=".json", delete=False) as request:
            request_path = Path(request.name)
            request.write(json.dumps({
                "mode": "script", "scriptPath": str(script), **request_fields,
            }).encode("utf-8"))
        env = {**os.environ, "PYTHONIOENCODING": "utf-8",
               "ARCGIS_PRO_AGENT_READ_MOUNTS": json.dumps(read_mounts),
               "ARCGIS_PRO_AGENT_WRITE_MOUNTS": json.dumps(write_mounts)}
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

    def test_external_read_mount_admits_the_original_file_for_query(self):
        original = self.install / "rows.csv"
        original.write_text("id\n10\n20\n", encoding="utf-8")
        code, result = self.run_script(
            None, configured_root=self.workspace, mode="gp", executionMode="query",
            tool="GetCount_management", parameters=[str(original)], read_mounts=[str(self.install)],
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(result["derivedValues"][0]["value"], 2)
        self.assertFalse((self.workspace / "rows.csv").exists())

    def test_read_only_mount_rejects_every_declared_output_form_before_tool_dispatch(self):
        original = self.install / "source.csv"
        original.write_text("id\n1\n", encoding="utf-8")
        output = self.install / "new.csv"
        for key, value, mode in [
            ("outputPath", str(output), "create"), ("outputPaths", [str(output)], "create"),
            ("inPlacePaths", [str(original)], "in_place"),
        ]:
            with self.subTest(field=key):
                code, result = self.run_script(
                    None, configured_root=self.workspace, mode="gp", executionMode=mode,
                    tool="CopyRows_management", parameters=[str(original), str(output)],
                    read_mounts=[{"path": str(self.install), "mode": "ro"}],
                    write_mounts=[str(self.install)], **{key: value},
                )
                self.assertEqual(code, 1)
                self.assertIn("MOUNT_WRITE_DENIED: read-only mount", result["error"])
                self.assertFalse(output.exists())
        self.assertEqual(original.read_text(encoding="utf-8"), "id\n1\n")

    @unittest.skipUnless(os.name == "nt", "NTFS and Windows UNC path guards")
    def test_worker_rejects_ads_and_unc_in_query_parameters(self):
        for source in [str(self.workspace / "input.csv") + ":hidden", r"\\server\share\file.gdb",
                       r"\\?\E:\data.gdb", r"..\other.csv"]:
            with self.subTest(source=source):
                code, result = self.run_script(
                    None, configured_root=self.workspace, mode="gp", executionMode="query",
                    tool="GetCount_management", parameters=[source],
                )
                self.assertEqual(code, 1)
                self.assertIn("MOUNT_INVALID_PATH", result["error"])

    def test_sde_read_discloses_that_filesystem_admission_does_not_control_the_database_role(self):
        connection = self.install / "fake.sde"
        connection.write_text("id\n5\n", encoding="utf-8")
        code, result = self.run_script(
            None, configured_root=self.workspace, mode="gp", executionMode="query",
            tool="GetCount_management", parameters=[str(connection)], read_mounts=[str(self.install)],
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(result["mountWarnings"], ["sde_file_ro_is_not_db_role_ro"])


if __name__ == "__main__":
    unittest.main()
