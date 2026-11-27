"""Establish the process-tree lifetime before loading the tool runtime."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import threading


def create_windows_job(*, process_limit=None, memory_mb=None):
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits), ("IoInfo", ctypes.c_ulonglong * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, restype, argtypes in [
        ("CreateJobObjectW", wintypes.HANDLE, [ctypes.c_void_p, wintypes.LPCWSTR]),
        ("SetInformationJobObject", wintypes.BOOL, [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]),
        ("CloseHandle", wintypes.BOOL, [wintypes.HANDLE]),
    ]:
        function = getattr(kernel, name)
        function.restype, function.argtypes = restype, argtypes

    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if process_limit is not None:
        limits.BasicLimitInformation.LimitFlags |= 0x8  # JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        limits.BasicLimitInformation.ActiveProcessLimit = process_limit
    if memory_mb is not None:
        limits.BasicLimitInformation.LimitFlags |= 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
        limits.ProcessMemoryLimit = memory_mb * 1024 * 1024
    if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        error = ctypes.get_last_error()
        kernel.CloseHandle(job)
        raise ctypes.WinError(error)
    return job


def windows_lifetime(parent_pid, *, required=False, process_limit=None, memory_mb=None):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, restype, argtypes in [
        ("AssignProcessToJobObject", wintypes.BOOL, [wintypes.HANDLE, wintypes.HANDLE]),
        ("GetCurrentProcess", wintypes.HANDLE, []),
        ("OpenProcess", wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]),
        ("WaitForSingleObject", wintypes.DWORD, [wintypes.HANDLE, wintypes.DWORD]),
        ("CloseHandle", wintypes.BOOL, [wintypes.HANDLE]),
    ]:
        function = getattr(kernel, name)
        function.restype, function.argtypes = restype, argtypes

    parent = kernel.OpenProcess(0x00100000, False, parent_pid)  # SYNCHRONIZE
    if not parent:
        raise ctypes.WinError(ctypes.get_last_error())
    job = None
    try:
        job = create_windows_job(process_limit=process_limit, memory_mb=memory_mb)
        if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
            raise ctypes.WinError(ctypes.get_last_error())
        # Only this process holds the job handle. Windows closes it on exit.
        isolation = {"isolationMechanism": "windows_job_object"}
    except OSError as error:
        if job is not None:
            kernel.CloseHandle(job)
        if required:
            kernel.CloseHandle(parent)
            raise
        isolation = {"isolationMechanism": "taskkill", "isolationError": error.winerror}

    def watch_parent():
        waited = kernel.WaitForSingleObject(parent, 0xFFFFFFFF)
        kernel.CloseHandle(parent)
        if waited == 0:
            if isolation["isolationMechanism"] == "taskkill":
                subprocess.Popen(
                    ["taskkill.exe", "/PID", str(os.getpid()), "/T", "/F"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            else:
                os._exit(1)

    threading.Thread(target=watch_parent, daemon=True).start()
    return isolation


def run_propy(propy, script, args):
    # Let Esri's launcher select and activate the application's Conda environment.
    # A fixed command expands trusted file arguments inside double quotes.
    values = [propy, script, *args]
    if any(any(char in value for char in '"%\r\n') for value in values):
        raise ValueError("The propy launcher requires paths without quotes, percent signs or newlines")
    variables = {f"ARCGIS_AGENT_PROPY_ARG_{index}": value for index, value in enumerate(values)}
    command = '"' + ' '.join(f'"%{name}%"' for name in variables) + '"'
    cmd = str(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe")
    return subprocess.call(f'"{cmd}" /d /v:off /s /c {command}', executable=cmd, env={**os.environ, **variables})


def main():
    if sys.argv[1:2] == ["--camel"]:
        if os.name != "nt":
            raise RuntimeError("CodeAct requires Windows AppContainer and Job Object isolation")
        _, parent_pid, directory, *policy = sys.argv[1:]
        try:
            windows_lifetime(int(parent_pid), required=True, process_limit=2, memory_mb=256)
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from camel_windows import launch_compute
            return launch_compute(Path(directory), create_windows_job, strict=policy == ["--strict-appcontainer"])
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            print(json.dumps({"launcherError": {"code": "CAMEL_ISOLATION_UNAVAILABLE", "message": str(error)}}), flush=True)
            return 1

    parent_pid, startup_path, propy, script, *args = sys.argv[1:]
    if os.name == "nt":
        isolation = windows_lifetime(int(parent_pid))
    else:
        isolation = {"isolationMechanism": "process_group"}
    Path(startup_path).write_text(json.dumps({"pid": os.getpid(), **isolation}), encoding="utf-8")
    if propy != "-":
        return run_propy(propy, script, args)
    sys.argv = [script, *args]
    sys.path.insert(0, str(Path(script).parent))
    runpy.run_path(script, run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
