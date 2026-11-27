"""Process-side admission of local ArcGIS paths for cold and warm workers."""
import json
import os
from pathlib import Path
import re


SDE_WARNING = "sde_file_ro_is_not_db_role_ro"
_CONTAINERS = {".gdb", ".geodatabase", ".sde"}
_DEVICE = re.compile(r"^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)", re.I)


def local_path(value):
    value = os.fspath(value)
    if not value.strip() or any(token in value for token in ("\0", "\r", "\n")):
        raise ValueError("MOUNT_INVALID_PATH: expected a local path")
    if re.match(r"^[\\/]{2}", value):
        raise ValueError("MOUNT_INVALID_PATH: UNC and device paths are not admitted")
    windows = os.name == "nt" or bool(re.match(r"^[a-z]:", value, re.I)) or "\\" in value
    body = re.sub(r"^[a-z]:[\\/]", "", value, flags=re.I) if windows else value
    parts = re.split(r"[\\/]", body)
    if ".." in parts:
        raise ValueError("MOUNT_INVALID_PATH: parent traversal is not admitted")
    if windows and (":" in body or re.match(r"^[\\/]", value) or any(
            part != "." and (part.endswith((".", " ")) or _DEVICE.match(part)) for part in parts)):
        raise ValueError("MOUNT_INVALID_PATH: ADS, ambiguous names and device paths are not admitted")
    return Path(value)


def dataset_container(location):
    for item in reversed((location, *location.parents)):
        if item.suffix.lower() in _CONTAINERS:
            return item
    return location


def _nearest_real(location):
    tail = []
    parent = location
    while True:
        try:
            parent.lstat()
        except (FileNotFoundError, NotADirectoryError):
            if parent == parent.parent:
                raise
            tail.append(parent.name)
            parent = parent.parent
            continue
        real = local_path(parent.resolve(strict=True))
        if real.is_file() and real.stat().st_nlink > 1:
            raise ValueError("MOUNT_INVALID_PATH: hard-linked datasets are not admitted")
        return real.joinpath(*reversed(tail))


def _records(name):
    entries = json.loads(os.environ.get("ARCGIS_PRO_AGENT_" + name + "_MOUNTS", "[]"))
    if not isinstance(entries, list):
        raise ValueError("Expected JSON array for " + name + " mounts")
    for entry in entries:
        entry = {"path": entry} if isinstance(entry, str) else entry
        root = local_path(entry["path"])
        if not root.is_absolute():
            raise ValueError("Mount paths must be absolute")
        real = root.resolve(strict=True)
        if not real.is_dir():
            raise ValueError("Mount root must be a directory")
        alias = local_path(entry.get("declaredPath", entry["path"]))
        if not alias.is_absolute() or alias.resolve(strict=True) != real:
            raise ValueError("Mount alias changed before worker dispatch")
        extensions = entry.get("allowedExtensions")
        if extensions is not None and (not isinstance(extensions, list) or any(
                not isinstance(ext, str) or not re.fullmatch(r"\.[a-z0-9][a-z0-9.-]*", ext, re.I) for ext in extensions)):
            raise ValueError("Invalid mount allowedExtensions")
        mode = entry.get("mode")
        if mode is not None and mode not in ("ro", "rw"):
            raise ValueError("Invalid mount mode")
        yield (real, alias, mode, extensions, entry.get("allowSdeWrite") is True)


class MountACL:
    def __init__(self, root):
        self.root = Path(root).resolve()
        configured = os.environ.get("ARCGIS_PRO_AGENT_WORKSPACE_ROOT")
        alias = Path(configured).absolute() if configured else self.root
        if alias.resolve() != self.root:
            alias = self.root
        self.workspace = (self.root, alias, "rw", None, False)
        writes = list(_records("WRITE"))
        writable = {m[0] for m in writes if m[2] != "ro"}
        reads = list(_records("READ"))
        self.reads = [self.workspace, *reads, *writes]
        self.writes = [self.workspace, *(m for m in writes if m[2] != "ro")]
        self.protected = [m for m in reads + writes if m[2] == "ro" or m[0] not in writable]
        self.warnings = set()

    def check(self, value, *, write=False, workspace_only=False, directory=False, format_of=None):
        target = self.workspace[1] / local_path(value)
        code = "MOUNT_WRITE_DENIED" if write else "MOUNT_READ_DENIED"

        def deny(reason):
            raise ValueError(f"{code}: {reason}: {value}")

        def matches(mount, candidate, allow_alias):
            return candidate.is_relative_to(mount[0]) or allow_alias and candidate.is_relative_to(mount[1])

        if write and any(matches(m, target, True) for m in self.protected):
            deny("read-only mount")
        real = _nearest_real(target)
        if write and any(matches(m, real, False) for m in self.protected):
            deny("path resolves into a read-only mount")
        roots = [self.workspace] if workspace_only else self.writes if write else self.reads
        spelled = [m for m in roots if matches(m, target, True)]
        actual = [m for m in roots if matches(m, real, False)]
        if not spelled or not actual:
            deny("path resolves outside this project and configured mounts")
        for candidate, mounts in ((target, spelled), (real, actual)):
            if not directory:
                filename = dataset_container(format_of or candidate).name.lower()
                if any(m[3] is not None and not any(filename.endswith(ext.lower()) for ext in m[3]) for m in mounts):
                    deny("extension is not allowed")
        if any(dataset_container(candidate).suffix.lower() == ".sde" for candidate in (target, real)):
            if write and not any(m[4] and matches(m, target, True) for m in actual):
                deny(".sde writes require an explicit rw mount with allowSdeWrite")
            if not write:
                self.warnings.add(SDE_WARNING)
        return real

    def in_place(self, value):
        real = self.check(value, write=True)
        copies = self.root / "workspace"
        if ((not real.is_relative_to(copies) or real == copies) and
                not any(real.is_relative_to(m[0]) for m in self.writes[1:])):
            raise ValueError("MOUNT_WRITE_DENIED: In-place targets must be workspace working copies or rw mounts")
        return real

    def validate_writes(self, request):
        for key in ("outputPath", "reportPath"):
            if request.get(key):
                self.check(request[key], write=True)
        for value in request.get("outputPaths", []):
            self.check(value, write=True)
        for value in request.get("inPlacePaths", []):
            self.in_place(value)
