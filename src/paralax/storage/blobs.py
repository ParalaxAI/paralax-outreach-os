"""A tiny local, content-addressed blob store (evidence snapshots, rendered reports).

``put(data, kind) -> (key, sha256)``. The key is ``<kind>/<sha[:2]>/<sha>``, so storing the same bytes twice
returns the same key and writes nothing new (idempotent). Files live under ``settings.blob_dir``.

Keys are relative POSIX paths; ``kind`` is sanitised to ``[a-z0-9_-]`` so a key can never escape the root.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

_KIND = re.compile(r"[^a-z0-9_\-]+")
_KEY = re.compile(r"^[a-z0-9_\-]+/[0-9a-f]{2}/[0-9a-f]{64}$")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _kind(kind: str) -> str:
    k = _KIND.sub("_", (kind or "blob").strip().lower()).strip("_")
    return k[:40] or "blob"


class BlobStore:
    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root)

    def key_for(self, sha: str, kind: str) -> str:
        return f"{_kind(kind)}/{sha[:2]}/{sha}"

    def path_for(self, key: str) -> Path:
        if not _KEY.match(key or ""):
            raise ValueError(f"not a blob key: {key!r}")
        return self.root.joinpath(*key.split("/"))

    def put(self, data: bytes | str, kind: str) -> tuple[str, str]:
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        sha = sha256_hex(raw)
        key = self.key_for(sha, kind)
        path = self.path_for(key)
        if path.is_file():
            return key, sha
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return key, sha

    def get(self, key: str) -> bytes:
        return self.path_for(key).read_bytes()

    def exists(self, key: str) -> bool:
        try:
            return self.path_for(key).is_file()
        except ValueError:
            return False

    def verify(self, key: str) -> bool:
        """The stored bytes still hash to the sha in the key."""
        return self.exists(key) and sha256_hex(self.get(key)) == key.rsplit("/", 1)[1]


def default_store() -> BlobStore:
    from paralax.core.config import get_settings

    return BlobStore(get_settings().blob_dir)


def put(data: bytes | str, kind: str, *, store: BlobStore | None = None) -> tuple[str, str]:
    return (store or default_store()).put(data, kind)


def get(key: str, *, store: BlobStore | None = None) -> bytes:
    return (store or default_store()).get(key)
