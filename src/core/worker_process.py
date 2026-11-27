"""Establish the process-tree lifetime before loading the tool runtime."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import threading


def windows_lifetime(parent_pid):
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
    job = kernel.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (job and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())):
        isolation = {"isolationMechanism": "windows_job_object"}
        # The OS closes this non-inheritable handle when the root exits, even on
        # TerminateProcess. No descendant can keep the tree alive via the handle.
    else:
        error = ctypes.get_last_error()
        if job:
            kernel.CloseHandle(job)
        isolation = {"isolationMechanism": "taskkill", "isolationError": error}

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
