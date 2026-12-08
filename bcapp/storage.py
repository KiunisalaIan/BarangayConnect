"""Evidence storage behind one small interface.

Vercel functions have no persistent disk, so production uses a private object store:
STORAGE_BACKEND=supabase (a private Supabase Storage bucket, the default when SUPABASE_URL and a
secret key are set) or STORAGE_BACKEND=blob (a private Vercel Blob store). Files are always
served back through the app, which checks who may see them; storage URLs never reach the browser.
"""
import json
import os
import urllib.error
import urllib.request
import uuid
from urllib.parse import quote

from flask import current_app
from werkzeug.utils import secure_filename


class StorageError(Exception):
    pass


class LocalStorage:
    """Development only: writes under instance/uploads."""

    def __init__(self, root):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def save(self, key, data, content_type):
        path = os.path.join(self.root, key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return key

    def read(self, key):
        path = os.path.normpath(os.path.join(self.root, key))
        if not path.startswith(os.path.normpath(self.root)):
            raise StorageError("Bad key")
        with open(path, "rb") as f:
            return f.read()


class BlobStorage:
    """Vercel Blob, private access. Credentials come from the connected store on Vercel,
    or BLOB_READ_WRITE_TOKEN elsewhere."""

    def save(self, key, data, content_type):
        from vercel.blob import sync as blob
        result = blob.put_blob(key, data, access="private", content_type=content_type,
                               add_random_suffix=True)
        return result.pathname

    def read(self, key):
        from vercel.blob import sync as blob
        return blob.get_blob(key, access="private").body


class SupabaseStorage:
    """Private Supabase Storage bucket over its REST API, using the server-only secret key."""

    def __init__(self, url, key, bucket):
        if not url or not key:
            raise StorageError("Set SUPABASE_URL and SUPABASE_SECRET_KEY to store files in Supabase.")
        self.base, self.key, self.bucket = url.rstrip("/"), key, bucket

    def _headers(self, extra=None):
        h = {"apikey": self.key}
        if self.key.startswith("eyJ"):  # legacy service_role JWT; new sb_secret_ keys go in apikey only
            h["Authorization"] = f"Bearer {self.key}"
        h.update(extra or {})
        return h

    def _call(self, method, path, data=None, headers=None):
        req = urllib.request.Request(f"{self.base}/storage/v1/{path}", data=data, method=method,
                                     headers=self._headers(headers))
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code in (400, 404) and method == "GET":
                raise FileNotFoundError(path) from None
            raise StorageError(f"File storage error ({e.code}).") from None
        except urllib.error.URLError:
            raise StorageError("File storage is unreachable. Try again.") from None

    def save(self, key, data, content_type):
        self._call("POST", f"object/{self.bucket}/{quote(key)}", data,
                   {"Content-Type": content_type or "application/octet-stream", "x-upsert": "false"})
        return key

    def read(self, key):
        return self._call("GET", f"object/{self.bucket}/{quote(key)}")

    def ensure_bucket(self):
        """Create the private bucket if it does not exist yet. Returns True if it was created."""
        body = json.dumps({"id": self.bucket, "name": self.bucket, "public": False,
                           "file_size_limit": 5 * 1024 * 1024,
                           "allowed_mime_types": ["application/pdf", "image/jpeg", "image/png"]}).encode()
        try:
            self._call("POST", "bucket", body, {"Content-Type": "application/json"})
            return True
        except StorageError as e:
            if "(400)" in str(e) or "(409)" in str(e):  # already exists
                return False
            raise


def get_storage():
    cfg = current_app.config
    backend = cfg["STORAGE_BACKEND"]
    if backend == "supabase":
        return SupabaseStorage(cfg["SUPABASE_URL"], cfg["SUPABASE_KEY"], cfg["SUPABASE_BUCKET"])
    if backend == "blob":
        return BlobStorage()
    if os.environ.get("VERCEL"):
        raise StorageError("Local file storage does not persist on Vercel. Set STORAGE_BACKEND=supabase or blob.")
    return LocalStorage(os.path.join(current_app.instance_path, "uploads"))


def allowed(filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext in current_app.config["ALLOWED_UPLOADS"]


def store_upload(file_storage, folder):
    """Returns (storage_key, clean_filename, content_type, size) or raises StorageError."""
    name = secure_filename(file_storage.filename or "")
    if not name or not allowed(name):
        raise StorageError("Upload a PDF, JPG or PNG file.")
    data = file_storage.read()
    if not data:
        raise StorageError("The uploaded file is empty.")
    key = f"{folder}/{uuid.uuid4().hex}-{name}"
    ctype = file_storage.mimetype or "application/octet-stream"
    stored = get_storage().save(key, data, ctype)
    return stored, name, ctype, len(data)
