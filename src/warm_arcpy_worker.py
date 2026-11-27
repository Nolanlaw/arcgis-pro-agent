"""Serial JSON-RPC service for the admitted ArcPy operations."""
from contextlib import contextmanager
import ctypes
import gc
import json
import os
from pathlib import Path
import re
import sys

from arcpy_worker import resolve_workspace_root, run_request, task_temp, write_result
from core.mount_acl import MountACL


POLICY = json.loads((Path(__file__).parent / "core" / "warm_worker_policy.json").read_text(encoding="utf-8"))


def admits(request):
    mode = request.get("mode")
    if mode not in POLICY["modes"]:
        return False
    if mode != "gp":
        return True
    tool = re.fullmatch(r"[a-z][a-z0-9_]*_([a-z0-9]+)", request.get("tool", ""), re.I)
    return (request.get("executionMode", "create") in ("query", "create")
            and tool is not None and tool[1].lower() in POLICY["standardGpAliases"]
            and not any(request.get(key) for key in ("toolbox", "toolboxPath", "scriptPath", "confirmInPlace", "inPlacePaths"))
            and not re.search(POLICY["externalToolOrModel"], json.dumps(request), re.I))


def set_std_handle(fd):
    if os.name == "nt":
        import msvcrt
        from ctypes import wintypes
        set_handle = ctypes.windll.kernel32.SetStdHandle
        set_handle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
        if not set_handle(-10 - fd, msvcrt.get_osfhandle(fd)):
            raise ctypes.WinError()


@contextmanager
def capture_output(log_path):
    # Redirect both Python I/O and native callers that write to fd 1/2 or
    # GetStdHandle. The protocol owns a separate, non-inheritable duplicate.
    sys.stdout.flush()
    sys.stderr.flush()
    saved = [os.dup(fd) for fd in (1, 2)]
    try:
        with log_path.open("ab", buffering=0) as log:
            for fd in (1, 2):
                os.dup2(log.fileno(), fd)
                set_std_handle(fd)
            try:
                yield
            finally:
                sys.stdout.flush()
                sys.stderr.flush()
    finally:
        for fd, original in zip((1, 2), saved):
            os.dup2(original, fd)
            set_std_handle(fd)
            os.close(original)


def current_rss_mb():
    if os.name == "nt":
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("PoolAndPagefile", ctypes.c_size_t * 6),
            ]

        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        memory = ctypes.windll.psapi.GetProcessMemoryInfo
        memory.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if not memory(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError()
        return counters.WorkingSetSize / (1024 * 1024)
    if sys.platform.startswith("linux"):
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
    import subprocess
    return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])) / 1024


def run_task(arcpy, worker_dir, params):
    job_id = params["jobId"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id):
        raise ValueError("Invalid worker job ID")
    request_path = Path(params["requestPath"]).resolve(strict=True)
    if request_path != worker_dir / (job_id + ".json"):
        raise ValueError("Request path does not match the registered worker job")
    root = resolve_workspace_root(request_path, declared_root=params["workspaceRoot"])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    if not admits(request):
        raise ValueError("Mode or tool requires an isolated process")
    cleanup_errors = []
    acl = MountACL(root)
    with capture_output(worker_dir / (job_id + ".log")), task_temp(request_path) as worker_temp:
        scratch = worker_temp / "scratch"
        scratch.mkdir()
        try:
            with arcpy.EnvManager(workspace=str(worker_temp), scratchWorkspace=str(scratch), overwriteOutput=False):
                result = run_request(arcpy, root, request_path, request, worker_temp, scratch_workspace=scratch, acl=acl)
        finally:
            for cleanup in (arcpy.ResetEnvironments, gc.collect, arcpy.management.ClearWorkspaceCache):
                try:
                    cleanup()
                except Exception as exc:
                    cleanup_errors.append(str(exc))
    write_result(request_path, result)
    return cleanup_errors


def serve(protocol, worker_dir):
    import arcpy

    task_count = 0
    for line in sys.stdin:
        request = None
        shutdown = False
        try:
            request = json.loads(line)
            if request.get("jsonrpc") != "2.0" or "id" not in request:
                raise ValueError("Expected a correlated JSON-RPC 2.0 request")
            method = request.get("method")
            reply = {"pid": os.getpid()}
            if method == "run":
                errors = run_task(arcpy, worker_dir, request.get("params", {}))
                task_count += 1
                if errors:
                    reply["cleanupErrors"] = errors
            elif method == "shutdown":
                shutdown = True
            elif method != "ping":
                raise ValueError("Unknown worker method")
            try:
                reply["rssMb"] = round(current_rss_mb(), 3)
            except (OSError, ValueError) as exc:
                reply.setdefault("cleanupErrors", []).append(f"RSS read failed: {exc}")
            response = {"id": request["id"], "result": {**reply, "task_count": task_count}}
        except (KeyError, OSError, TypeError, ValueError) as exc:
            response = {"id": request.get("id") if isinstance(request, dict) else None,
                        "error": {"code": -32602, "message": str(exc)}}
        protocol.write(json.dumps({"jsonrpc": "2.0", **response}) + "\n")
        protocol.flush()
        if shutdown:
            return


def main():
    worker_dir = Path(sys.argv[1]).resolve(strict=True)
    with os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n") as protocol:
        with capture_output(Path(sys.argv[2])):
            serve(protocol, worker_dir)


if __name__ == "__main__":
    main()
