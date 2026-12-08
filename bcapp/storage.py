"""Evidence storage behind one small interface.

Vercel functions have no persistent disk, so production must use STORAGE_BACKEND=blob
(a *private* Vercel Blob store). Files are always served back through the app, which checks
who may see them; blob URLs are never handed to the browser.
"""
import os
import uuid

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


def get_storage():
    backend = current_app.config["STORAGE_BACKEND"]
    if backend == "blob":
        return BlobStorage()
    if os.environ.get("VERCEL"):
        raise StorageError("Local file storage does not persist on Vercel. Set STORAGE_BACKEND=blob.")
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
