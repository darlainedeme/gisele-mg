"""Object storage: buckets over the S3 API, a local folder, or public HTTPS.

Three backends share one small interface, so the same code reads the public
bucket and writes run folders on a laptop and on a server.

- `S3Store`, the S3 API at `GISELE_S3_ENDPOINT` with your own keys, for a team that keeps its
  prepared layers or its studies in a bucket.
- `LocalStore`, a folder. Local profile (run folders, cache) and tests.
- `HttpStore`, read-only range reads from a public base URL, for the keyless
  local profile once the public bucket has its custom domain
  (`GISELE_DATA_URL`).

Credentials come from the environment only and are never logged.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

PUBLIC_BUCKET_ENV = "GISELE_S3_PUBLIC_BUCKET"
PRIVATE_BUCKET_ENV = "GISELE_S3_PRIVATE_BUCKET"
DATA_URL_ENV = "GISELE_DATA_URL"
S3_ENV = ("GISELE_S3_ENDPOINT", "GISELE_S3_KEY_ID", "GISELE_S3_SECRET")


class _Stats:
    """Requests, bytes and seconds by store and operation, for run timings."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: defaultdict[str, list[float]] = defaultdict(lambda: [0, 0, 0.0])

    def add(self, op: str, nbytes: int, seconds: float) -> None:
        with self._lock:
            row = self._data[op]
            row[0] += 1
            row[1] += nbytes
            row[2] += seconds

    def snapshot(self) -> dict[str, tuple[int, int, float]]:
        with self._lock:
            return {k: (int(v[0]), int(v[1]), round(v[2], 3)) for k, v in self._data.items()}


STATS = _Stats()


class StoreError(RuntimeError):
    """A storage call failed. The message never carries credentials."""


class NotFound(StoreError):
    """The key does not exist."""


class ObjectStore(Protocol):
    """What every backend offers."""

    name: str

    def uri(self, key: str) -> str: ...

    def get_bytes(self, key: str) -> bytes: ...

    def get_range(self, key: str, start: int, length: int) -> bytes: ...

    def get_tail(self, key: str, length: int) -> tuple[bytes, int]: ...

    def size(self, key: str) -> int: ...

    def exists(self, key: str) -> bool: ...

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None: ...

    def list(self, prefix: str) -> list[str]: ...

    def delete(self, key: str) -> None: ...

    def delete_many(self, keys: Sequence[str]) -> int: ...


def s3_configured() -> bool:
    return all(os.environ.get(v) for v in S3_ENV)


# seconds a request may hear nothing before it is sent again, and how many times a get
# is sent when its body stops arriving
READ_TIMEOUT_S = 5
BODY_ATTEMPTS = 3


@dataclass
class S3Store:
    """A bucket through the S3 API."""

    bucket: str
    name: str = "s3"

    def __post_init__(self) -> None:
        self._lock = threading.Lock()
        self._shared: Any = None

    @property
    def _client(self) -> Any:
        # One client per store, shared by every thread: boto3 clients are
        # thread-safe (sessions are not), creating one costs about 0.4 s, and a
        # shared pool keeps its TLS connections warm between requests.
        if self._shared is None:
            with self._lock:
                if self._shared is None:
                    import boto3
                    from botocore.config import Config

                    if not s3_configured():
                        raise StoreError("no S3 storage is configured in this environment")
                    self._shared = boto3.session.Session().client(
                        "s3",
                        endpoint_url=os.environ["GISELE_S3_ENDPOINT"],
                        aws_access_key_id=os.environ["GISELE_S3_KEY_ID"],
                        aws_secret_access_key=os.environ["GISELE_S3_SECRET"],
                        region_name="auto",
                        config=Config(
                            signature_version="s3v4",
                            retries={"max_attempts": 4, "mode": "standard"},
                            max_pool_connections=96,
                            # a pooled connection the far end dropped without a word hangs a request
                            # until the read timeout: 60 s held a page request and a site's creation
                            # for a minute each, so a request that hears nothing for 5 s is sent
                            # again (the store answers in about 0.1 s)
                            connect_timeout=READ_TIMEOUT_S,
                            read_timeout=READ_TIMEOUT_S,
                            tcp_keepalive=True,
                        ),
                    )
        return self._shared

    def uri(self, key: str) -> str:
        return f"store://{self.bucket}/{key}"

    def _call(self, op: str, **kwargs: Any) -> Any:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            return getattr(self._client, op)(Bucket=self.bucket, **kwargs)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in {"NoSuchKey", "404", "NotFound"}:
                raise NotFound(f"{self.uri(kwargs.get('Key', ''))} not found") from None
            raise StoreError(f"S3 {op} failed on {self.bucket}: {code}") from None
        except BotoCoreError as exc:
            raise StoreError(f"S3 {op} failed on {self.bucket}: {type(exc).__name__}") from None

    def _get(self, **kwargs: Any) -> tuple[bytes, dict[str, Any]]:
        """An object's bytes and its response, the request sent again when its body stops
        arriving (botocore retries the request, not the body's stream)."""
        from botocore.exceptions import (
            ConnectionClosedError,
            IncompleteReadError,
            ReadTimeoutError,
            ResponseStreamingError,
        )
        from urllib3.exceptions import ProtocolError
        from urllib3.exceptions import ReadTimeoutError as Urllib3ReadTimeout

        stalled: tuple[type[BaseException], ...] = (
            ConnectionClosedError,
            IncompleteReadError,
            ReadTimeoutError,
            ResponseStreamingError,
            ProtocolError,
            Urllib3ReadTimeout,
        )
        for attempt in range(BODY_ATTEMPTS):
            resp = self._call("get_object", **kwargs)
            try:
                return resp["Body"].read(), resp
            except stalled as exc:
                if attempt == BODY_ATTEMPTS - 1:
                    raise StoreError(
                        f"S3 get_object on {self.bucket}: the body stopped ({type(exc).__name__})"
                    ) from None
        raise AssertionError("unreachable")

    def get_bytes(self, key: str) -> bytes:
        t = time.perf_counter()
        body, _ = self._get(Key=key)
        STATS.add("s3.get", len(body), time.perf_counter() - t)
        return body

    def get_range(self, key: str, start: int, length: int) -> bytes:
        if length <= 0:
            return b""
        t = time.perf_counter()
        rng = f"bytes={start}-{start + length - 1}"
        body, _ = self._get(Key=key, Range=rng)
        STATS.add("s3.range", len(body), time.perf_counter() - t)
        return body

    def get_tail(self, key: str, length: int) -> tuple[bytes, int]:
        """The last `length` bytes and the object's size, in one request."""
        t = time.perf_counter()
        body, resp = self._get(Key=key, Range=f"bytes=-{length}")
        STATS.add("s3.tail", len(body), time.perf_counter() - t)
        total = str(resp.get("ContentRange", "")).rsplit("/", 1)[-1]
        return body, int(total) if total.isdigit() else len(body)

    def size(self, key: str) -> int:
        t = time.perf_counter()
        n = int(self._call("head_object", Key=key)["ContentLength"])
        STATS.add("s3.head", 0, time.perf_counter() - t)
        return n

    def exists(self, key: str) -> bool:
        t = time.perf_counter()
        try:
            self._call("head_object", Key=key)
        except NotFound:
            return False
        finally:
            STATS.add("s3.head", 0, time.perf_counter() - t)
        return True

    def warm(self) -> None:
        """Create the client and open a connection ahead of the first request."""
        with contextlib.suppress(StoreError):
            self._call("head_bucket")

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        t = time.perf_counter()
        extra = {"ContentType": content_type} if content_type else {}
        self._call("put_object", Key=key, Body=data, **extra)
        STATS.add("s3.put", len(data), time.perf_counter() - t)

    def upload_file(self, key: str, path: Path, content_type: str | None = None) -> None:
        """Multipart upload for large files (extracts, rasters)."""
        from boto3.s3.transfer import TransferConfig

        extra = {"ContentType": content_type} if content_type else None
        cfg = TransferConfig(multipart_chunksize=64 * 2**20, max_concurrency=8)
        try:
            self._client.upload_file(str(path), self.bucket, key, ExtraArgs=extra, Config=cfg)
        except Exception as exc:  # boto3 raises several families here
            raise StoreError(f"S3 upload of {key} failed: {type(exc).__name__}") from None

    def list(self, prefix: str) -> list[str]:
        keys: list[str] = []
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Prefix": prefix, "MaxKeys": 1000}
            if token:
                kwargs["ContinuationToken"] = token
            page = self._call("list_objects_v2", **kwargs)
            keys.extend(obj["Key"] for obj in page.get("Contents", []))
            if not page.get("IsTruncated"):
                return keys
            token = page.get("NextContinuationToken")

    def delete(self, key: str) -> None:
        self._call("delete_object", Key=key)

    def delete_many(self, keys: Sequence[str]) -> int:
        """Delete keys a thousand at a time (the S3 API's limit per request); the
        count deleted. Any key the bucket refuses fails the call, naming one."""
        done = 0
        for i in range(0, len(keys), 1000):
            batch = [{"Key": k} for k in keys[i : i + 1000]]
            resp = self._call("delete_objects", Delete={"Objects": batch, "Quiet": True})
            errors = resp.get("Errors") or []
            if errors:
                raise StoreError(
                    f"S3 delete refused {len(errors)} keys on {self.bucket}, "
                    f"for example {errors[0].get('Key')}"
                )
            done += len(batch)
        return done


def _resolved(path: Path) -> Path:
    """`path.resolve()` without Windows' extended prefix, which resolve() keeps for a file not
    there yet while another thread makes its folders: `\\\\?\\C:\\x` reads as
    `C:\\x`, and the escape check then compares like with like. Elsewhere, resolve() as before."""
    out = path.resolve()
    text = str(out)
    if os.name == "nt" and text.startswith("\\\\?\\"):
        unc = text.startswith("\\\\?\\UNC\\")
        out = Path("\\\\" + text[8:] if unc else text[4:])
    return out


@dataclass
class LocalStore:
    """A folder standing in for a bucket."""

    root: Path
    name: str = "local"

    def __post_init__(self) -> None:
        self.root = Path(self.root).expanduser()

    def _path(self, key: str) -> Path:
        path = _resolved(self.root / key)
        if not path.is_relative_to(_resolved(self.root)):
            raise StoreError(f"key escapes the store root: {key}")
        return path

    def uri(self, key: str) -> str:
        return self._path(key).as_uri()

    def get_bytes(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise NotFound(f"{key} not found")
        return path.read_bytes()

    def get_range(self, key: str, start: int, length: int) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise NotFound(f"{key} not found")
        with path.open("rb") as fh:
            fh.seek(start)
            return fh.read(length)

    def size(self, key: str) -> int:
        path = self._path(key)
        if not path.is_file():
            raise NotFound(f"{key} not found")
        return path.stat().st_size

    def get_tail(self, key: str, length: int) -> tuple[bytes, int]:
        path = self._path(key)
        if not path.is_file():
            raise NotFound(f"{key} not found")
        size = path.stat().st_size
        with path.open("rb") as fh:
            fh.seek(max(0, size - length))
            return fh.read(), size

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # a part file of its own for each write, and the move tried again while another writer
        # holds the file: Windows refuses both where two threads write one key
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.part")
        tmp.write_bytes(data)
        for attempt in range(100):
            try:
                tmp.replace(path)
                return
            except PermissionError:
                if attempt == 99:
                    tmp.unlink(missing_ok=True)
                    raise
                time.sleep(0.01)

    def list(self, prefix: str) -> list[str]:
        base = self.root.resolve()
        out = []
        for path in base.rglob("*"):
            if path.is_file() and not path.name.endswith(".part"):
                key = path.relative_to(base).as_posix()
                if key.startswith(prefix):
                    out.append(key)
        return sorted(out)

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def delete_many(self, keys: Sequence[str]) -> int:
        for key in keys:
            self.delete(key)
        return len(keys)


@dataclass
class HttpStore:
    """Read-only access to a public bucket through its HTTPS domain."""

    base_url: str
    name: str = "https"

    def __post_init__(self) -> None:
        self.base_url = self.base_url.rstrip("/")

    def uri(self, key: str) -> str:
        return f"{self.base_url}/{key}"

    def _get(self, key: str, headers: dict[str, str] | None = None) -> bytes:
        import httpx

        resp = httpx.get(self.uri(key), headers=headers or {}, timeout=60, follow_redirects=True)
        if resp.status_code == 404:
            raise NotFound(f"{key} not found")
        if resp.status_code >= 400:
            raise StoreError(f"GET {key} returned {resp.status_code}")
        return resp.content

    def get_bytes(self, key: str) -> bytes:
        return self._get(key)

    def get_range(self, key: str, start: int, length: int) -> bytes:
        return self._get(key, {"Range": f"bytes={start}-{start + length - 1}"})

    def get_tail(self, key: str, length: int) -> tuple[bytes, int]:
        import httpx

        resp = httpx.get(
            self.uri(key), headers={"Range": f"bytes=-{length}"}, timeout=60, follow_redirects=True
        )
        if resp.status_code == 404:
            raise NotFound(f"{key} not found")
        if resp.status_code >= 400:
            raise StoreError(f"GET {key} returned {resp.status_code}")
        total = resp.headers.get("content-range", "").rsplit("/", 1)[-1]
        return resp.content, int(total) if total.isdigit() else len(resp.content)

    def size(self, key: str) -> int:
        import httpx

        resp = httpx.head(self.uri(key), timeout=30, follow_redirects=True)
        if resp.status_code == 404:
            raise NotFound(f"{key} not found")
        return int(resp.headers.get("content-length", "0"))

    def exists(self, key: str) -> bool:
        try:
            self.size(key)
        except NotFound:
            return False
        return True

    def put_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        raise StoreError("the public HTTPS store is read-only")

    def list(self, prefix: str) -> list[str]:
        raise StoreError("listing needs the S3 API; read the catalogue index instead")

    def delete(self, key: str) -> None:
        raise StoreError("the public HTTPS store is read-only")

    def delete_many(self, keys: Sequence[str]) -> int:
        raise StoreError("the public HTTPS store is read-only")


def public_store() -> ObjectStore | None:
    """The public data bucket, by the best path this environment has.

    S3 keys first, then the public HTTPS
    domain (keyless local profile), else None, which sends every adapter down
    its live path to the primary sources.
    """
    bucket = os.environ.get(PUBLIC_BUCKET_ENV, "public")
    if s3_configured():
        return S3Store(bucket=bucket)
    if os.environ.get(DATA_URL_ENV):
        return HttpStore(base_url=os.environ[DATA_URL_ENV])
    return None


def private_store(local_root: Path | None = None) -> ObjectStore:
    """Where run folders and the cache live."""
    if local_root is None and s3_configured() and os.environ.get(PRIVATE_BUCKET_ENV):
        return S3Store(bucket=os.environ[PRIVATE_BUCKET_ENV])
    return LocalStore(root=local_root or Path("~/.gisele").expanduser())
