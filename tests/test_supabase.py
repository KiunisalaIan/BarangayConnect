"""Supabase-specific behaviour: connection strings and the Storage REST client (against a local fake)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from bcapp.config import engine_options, is_transaction_pooler, normalize_db_url
from bcapp.storage import StorageError, SupabaseStorage

POOLED = ("postgres://postgres.abcd:secret@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres"
          "?sslmode=require&supa=base-pooler.x")


def test_supabase_url_is_cleaned_for_psycopg():
    url = normalize_db_url(POOLED)
    assert url.startswith("postgresql+psycopg://postgres.abcd:secret@")
    assert "supa=" not in url and "sslmode=require" in url
    assert "sslmode=require" in normalize_db_url("postgresql://u:p@db.abcd.supabase.co:5432/postgres")
    assert "sslmode" not in normalize_db_url("postgresql://u:p@localhost:5432/x")


def test_transaction_pooler_disables_prepared_statements():
    assert is_transaction_pooler(POOLED)
    assert engine_options(POOLED)["connect_args"] == {"prepare_threshold": None}
    assert "connect_args" not in engine_options("postgresql://u:p@host:5432/db")


class FakeStorage(BaseHTTPRequestHandler):
    objects, buckets, seen_headers = {}, set(), []

    def log_message(self, *a):
        pass

    def _reply(self, code, body=b""):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.seen_headers.append(dict(self.headers))
        data = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("apikey") != "sb_secret_test":
            return self._reply(401)
        if self.path == "/storage/v1/bucket":
            name = json.loads(data)["name"]
            if name in self.buckets:
                return self._reply(400, b'{"error":"Duplicate"}')
            self.buckets.add(name)
            return self._reply(200, b"{}")
        self.objects[self.path] = data
        self._reply(200, b"{}")

    def do_GET(self):
        if self.path in self.objects:
            return self._reply(200, self.objects[self.path])
        self._reply(400, b'{"error":"not_found"}')


@pytest.fixture()
def fake_supabase():
    srv = HTTPServer(("127.0.0.1", 0), FakeStorage)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_storage_round_trip(fake_supabase, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    s = SupabaseStorage(fake_supabase, "sb_secret_test", "evidence")
    assert s.ensure_bucket() is True
    assert s.ensure_bucket() is False  # second deploy: bucket already there
    key = s.save("requests/REQ-2026-0001/abc-id card.png", b"\x89PNG", "image/png")
    assert s.read(key) == b"\x89PNG"
    # New-style secret keys go only in the apikey header.
    assert "Authorization" not in FakeStorage.seen_headers[-1]
    with pytest.raises(FileNotFoundError):
        s.read("requests/missing.png")
    with pytest.raises(StorageError):
        SupabaseStorage(fake_supabase, "wrong", "evidence").save("x.png", b"1", "image/png")
