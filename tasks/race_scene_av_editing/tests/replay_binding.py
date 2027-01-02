"""Host-side exact submission tree identity shared by replay producer and evaluator."""
import hashlib
import json
import os
import stat
from pathlib import Path

VERSION = 1
REPLAY_POLICY = "source-free-decodable-av-v1"

def sha256_file(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def project_binding(submission):
    root = Path(submission)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Submission must be a regular directory")
    manifest = []
    for folder, directories, filenames in os.walk(root, followlinks=False):
        for name in sorted(directories + filenames):
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            before = path.lstat()
            if stat.S_ISLNK(before.st_mode):
                raise ValueError("Symlinks are not supported in the submitted project: " + relative)
            if stat.S_ISDIR(before.st_mode):
                manifest.append({"path": relative, "type": "directory"})
            elif stat.S_ISREG(before.st_mode):
                digest = sha256_file(path)
                after = path.lstat()
                if (before.st_ino, before.st_size, before.st_mtime_ns, before.st_mode) != (after.st_ino, after.st_size, after.st_mtime_ns, after.st_mode):
                    raise ValueError("Submission changed while hashing: " + relative)
                manifest.append({"path": relative, "type": "file", "sha256": digest,
                                 "executable": bool(before.st_mode & 0o111)})
            else:
                raise ValueError("Only regular files and directories are supported: " + relative)
    manifest.sort(key=lambda row: row["path"])
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return {"project_manifest_version": VERSION, "project_tree_sha256": hashlib.sha256(encoded).hexdigest(),
            "project_manifest": manifest}

def receipt_matches(receipt, submission):
    current = project_binding(submission)
    return (receipt.get("submission_sha256") == sha256_file(Path(submission) / "final.mp4")
            and all(receipt.get(key) == value for key, value in current.items()))
