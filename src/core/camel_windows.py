"""Trusted Win32 bootstrap. The compute process inherits only its three RPC handles."""
import ctypes as c
from ctypes import wintypes as w
from contextlib import ExitStack
import json
import msvcrt
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
import zipfile


class Startup(c.Structure):
    _fields_ = [
        ("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR),
        ("position_and_size", w.DWORD * 7), ("flags", w.DWORD), ("show", w.WORD), ("reserved_size", w.WORD),
        ("reserved_bytes", c.c_void_p), ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE),
    ]


class StartupEx(c.Structure):
    _fields_ = [("startup", Startup), ("attributes", c.c_void_p)]


class Process(c.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


class SecurityCapabilities(c.Structure):
    _fields_ = [("sid", c.c_void_p), ("capabilities", c.c_void_p), ("count", w.DWORD), ("reserved", w.DWORD)]


PYTHON_MODULES = """
    _collections_abc _opcode_metadata _pydatetime _pydecimal _weakrefset abc ast bisect codecs
    contextlib copy copyreg dataclasses datetime decimal dis enum fnmatch fractions functools
    genericpath glob inspect io keyword linecache locale ntpath numbers opcode operator os
    posixpath random reprlib stat statistics token tokenize types typing warnings weakref
    zipimport
""".split()


def api(dll, name, returns, *arguments):
    method = getattr(dll, name)
    method.restype, method.argtypes = returns, arguments
    return method


def checked(status):
    if not status:
        raise c.WinError(c.get_last_error())
    return status


def stage_runtime(directory):
    prefix = Path(sys.base_prefix)
    version = f"python{sys.version_info.major}{sys.version_info.minor}"
    exe = directory / "python.exe"
    shutil.copyfile(sys.executable, exe)
    for name in (version + ".dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        if (prefix / name).is_file():
            shutil.copyfile(prefix / name, directory / name)

    # Isolated standard library from the configured interpreter, without Conda
    # activation, third-party packages, executable .pth files or user profiles.
    lib = prefix / "Lib"
    with zipfile.ZipFile(directory / (version + ".zip"), "w") as archive:
        for name in PYTHON_MODULES:
            module = lib / (name + ".py")
            if module.is_file():
                archive.write(module, module.name)
        for package in ("collections", "encodings", "importlib", "json", "pathlib", "re", "tokenize"):
            for module in (lib / package).glob("*.py"):
                archive.write(module, module.relative_to(lib))
    (directory / (version + "._pth")).write_text(version + ".zip\n.\n", encoding="ascii")
    # Some CPython distributions build these as extension modules.
    for name in ("math", "_datetime", "_json", "_statistics", "_decimal"):
        source = prefix / "DLLs" / (name + ".pyd")
        if source.is_file():
            shutil.copyfile(source, directory / source.name)
    source_dir = Path(__file__).resolve().parent.parent
    for name in ("camel_runner.py", "camel_ast_audit.py"):
        shutil.copyfile(source_dir / name, directory / name)
    return exe


def grant_appcontainer(directory, kernel, security, resources):
    userenv = c.WinDLL("userenv", use_last_error=True)
    derive_sid = api(userenv, "DeriveAppContainerSidFromAppContainerName", c.c_long, w.LPCWSTR, c.POINTER(c.c_void_p))
    free_sid = api(security, "FreeSid", c.c_void_p, c.c_void_p)
    sid_to_string = api(security, "ConvertSidToStringSidW", w.BOOL, c.c_void_p, c.POINTER(w.LPWSTR))
    local_free = api(kernel, "LocalFree", c.c_void_p, c.c_void_p)
    sid = c.c_void_p()
    status = derive_sid("ArcGIS.CodeAct." + uuid.uuid4().hex, c.byref(sid))
    if status < 0:
        raise OSError(f"DeriveAppContainerSidFromAppContainerName failed ({status & 0xffffffff:#x})")
    resources.callback(free_sid, sid)
    sid_text = w.LPWSTR()
    checked(sid_to_string(sid, c.byref(sid_text)))
    resources.callback(local_free, c.cast(sid_text, c.c_void_p))
    system_root = Path(os.environ["SystemRoot"])
    grant = subprocess.run(
        [str(system_root / "System32" / "icacls.exe"), str(directory),
         "/grant:r", f"*{sid_text.value}:(OI)(CI)(RX)", "/Q"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW, timeout=10,
    )
    if grant.returncode:
        raise OSError(f"AppContainer runtime read/execute grant failed (icacls exit {grant.returncode})")
    return SecurityCapabilities(sid, None, 0, 0)


def launch_compute(directory, create_job, *, strict):
    kernel = c.WinDLL("kernel32", use_last_error=True)
    security = c.WinDLL("advapi32", use_last_error=True)
    close = api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    wait = api(kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
    terminate = api(kernel, "TerminateProcess", w.BOOL, w.HANDLE, w.UINT)
    get_exit = api(kernel, "GetExitCodeProcess", w.BOOL, w.HANDLE, c.POINTER(w.DWORD))
    initialize = api(kernel, "InitializeProcThreadAttributeList", w.BOOL, c.c_void_p, w.DWORD, w.DWORD, c.POINTER(c.c_size_t))
    update = api(kernel, "UpdateProcThreadAttribute", w.BOOL, c.c_void_p, w.DWORD, c.c_size_t,
                 c.c_void_p, c.c_size_t, c.c_void_p, c.c_void_p)
    delete = api(kernel, "DeleteProcThreadAttributeList", None, c.c_void_p)
    create = api(kernel, "CreateProcessW", w.BOOL, w.LPCWSTR, w.LPWSTR, c.c_void_p, c.c_void_p,
                 w.BOOL, w.DWORD, c.c_void_p, w.LPCWSTR, c.POINTER(StartupEx), c.POINTER(Process))
    exe = stage_runtime(directory)
    system_root = os.environ["SystemRoot"]
    with ExitStack() as resources:
        job = create_job(process_limit=1, memory_mb=256)
        resources.callback(close, job)
        handles = (w.HANDLE * 3)(*(msvcrt.get_osfhandle(fd) for fd in range(3)))
        for handle in set(handles):
            previous = os.get_handle_inheritable(handle)
            os.set_handle_inheritable(handle, True)
            resources.callback(os.set_handle_inheritable, handle, previous)
        child_policy = w.DWORD(1)  # PROCESS_CREATION_CHILD_PROCESS_RESTRICTED
        job_list = (w.HANDLE * 1)(job)
        environment = c.create_unicode_buffer(f"SystemRoot={system_root}\0")

        def start(capabilities=None):
            attrs = [(0x00020002, handles), (0x0002000e, child_policy), (0x0002000d, job_list)]
            if capabilities is not None:
                attrs.append((0x00020009, capabilities))
            size = c.c_size_t()
            initialize(None, len(attrs), 0, c.byref(size))
            attributes = c.create_string_buffer(size.value)
            checked(initialize(attributes, len(attrs), 0, c.byref(size)))
            try:
                for key, value in attrs:
                    checked(update(attributes, 0, key, c.byref(value), c.sizeof(value), None, None))
                startup = StartupEx()
                startup.startup.cb = c.sizeof(startup)
                startup.startup.flags = 0x100  # STARTF_USESTDHANDLES
                startup.startup.stdin, startup.startup.stdout, startup.startup.stderr = handles
                startup.attributes = c.cast(attributes, c.c_void_p)
                process = Process()
                command = c.create_unicode_buffer(subprocess.list2cmdline(
                    [str(exe), "-I", "-S", "-B", "-u", "-X", "utf8", str(directory / "camel_runner.py")]))
                # Attach the job as part of creation so killing the launcher
                # cannot strand a suspended process between create and assign.
                # Use the inherited pipes without allocating a console host,
                # which would conflict with the one-process Job Object.
                flags = 0x0008040c  # DETACHED_PROCESS | EXTENDED_STARTUPINFO | UNICODE_ENVIRONMENT | SUSPENDED
                checked(create(str(exe), command, None, None, True, flags, environment,
                               str(directory), c.byref(startup), c.byref(process)))
                return process
            finally:
                delete(attributes)

        fallback = None
        try:
            capabilities = grant_appcontainer(directory, kernel, security, resources)
            process = start(capabilities)
        except (OSError, subprocess.TimeoutExpired) as error:
            reason = f"AppContainer launch failed: {error}"
            if strict:
                raise RuntimeError(reason) from error
            fallback = reason
            process = start()
        resources.callback(close, process.thread)
        resources.callback(close, process.process)
        try:
            verify_isolation(kernel, security, process.process, job, appcontainer=fallback is None)
            isolation = {"isolationMechanism": "windows_job_object", "pid": process.pid,
                         "launcherPid": os.getpid(), "activeProcessLimit": 1}
            if fallback is None:
                isolation.update(identity="windows_appcontainer", networkCapabilityCount=0)
            else:
                # The fallback inherits the host token. The computational
                # interpreter and typed broker provide file/network mediation.
                isolation.update(identity="windows_restricted_job_object", appContainerFallbackReason=fallback)
            print(json.dumps({"launcher": isolation}), flush=True)
            resume = api(kernel, "ResumeThread", w.DWORD, w.HANDLE)
            if resume(process.thread) != 1:
                raise c.WinError(c.get_last_error())
            if wait(process.process, 0xffffffff) != 0:
                raise c.WinError(c.get_last_error())
            code = w.DWORD()
            checked(get_exit(process.process, c.byref(code)))
            if code.value:
                print(json.dumps({"launcherError": {"code": "CAMEL_COMPUTE_EXIT",
                                                     "message": f"Compute process exited with {code.value:#010x}"}}), flush=True)
            return 0 if code.value == 0 else 1
        finally:
            if wait(process.process, 0) != 0:
                terminate(process.process, 1)
                wait(process.process, 0xffffffff)


def verify_isolation(kernel, security, process, job, *, appcontainer):
    in_job = w.BOOL()
    checked(api(kernel, "IsProcessInJob", w.BOOL, w.HANDLE, w.HANDLE, c.POINTER(w.BOOL))
            (process, job, c.byref(in_job)))
    token = w.HANDLE()
    checked(api(security, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, c.POINTER(w.HANDLE))
            (process, 0x8, c.byref(token)))
    try:
        is_container, size = w.DWORD(), w.DWORD()
        get_info = api(security, "GetTokenInformation", w.BOOL, w.HANDLE, c.c_int, c.c_void_p,
                       w.DWORD, c.POINTER(w.DWORD))
        checked(get_info(token, 29, c.byref(is_container), c.sizeof(is_container), c.byref(size)))
        if not in_job or bool(is_container.value) != appcontainer:
            raise RuntimeError("CodeAct identity or Job Object verification failed")
        if appcontainer:
            get_info(token, 30, None, 0, c.byref(size))
            groups = c.create_string_buffer(size.value)
            checked(get_info(token, 30, groups, size, c.byref(size)))
            if w.DWORD.from_buffer(groups).value != 0:
                raise RuntimeError("CodeAct AppContainer has unexpected capabilities")
    finally:
        api(kernel, "CloseHandle", w.BOOL, w.HANDLE)(token)
