import logging
import os
import threading

from flask import Flask, render_template

try:  # Local development only; on Vercel the environment variables are set by the platform.
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None
if load_dotenv:
    load_dotenv()  # must run before .config reads os.environ

from .config import Config, engine_options  # noqa: E402
from .extensions import csrf, db, login_manager  # noqa: E402

log = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def create_app(config_overrides=None):
    # Static files live in public/static so Vercel's CDN serves them; Flask serves the same
    # folder locally.
    app = Flask(__name__, static_folder=os.path.join(ROOT, "public", "static"), static_url_path="/static",
                instance_path=os.path.join(ROOT, "instance"))
    app.config.from_object(Config)
    if config_overrides:
        app.config.update(config_overrides)
    app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", engine_options(app.config["RAW_DATABASE_URL"]))

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please sign in to continue."
    login_manager.login_message_category = "info"

    from . import models  # noqa: F401  (register models)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(models.User, int(user_id))

    @login_manager.request_loader
    def load_user_from_token(req):
        # The mobile app signs in with a bearer token, only on /api/ routes.
        if not req.path.startswith("/api/"):
            return None
        from .views.api import user_from_token
        return user_from_token(req.headers.get("Authorization", ""))

    from .views import admin, api, auth, drives, main, matching, reports, requests, resources, settings
    for bp in (auth.bp, main.bp, requests.bp, resources.bp, drives.bp, matching.bp, reports.bp, admin.bp,
               settings.bp, api.bp):
        app.register_blueprint(bp)

    from . import cli, push, template_helpers  # noqa: F401  (push registers its commit hooks)
    cli.register(app)
    template_helpers.register(app)
    _auto_setup(app)
    return app


def _auto_setup(app):
    """Prepare the database (and storage bucket) once per server start, on the first request.

    Idempotent and guarded by a Postgres advisory lock, so parallel cold starts are safe.
    Turn off with AUTO_SETUP=0 (for example once migrations are managed by hand).
    """
    if not app.config.get("AUTO_SETUP") or app.config.get("TESTING"):
        return
    state = {"done": False}
    lock = threading.Lock()

    @app.before_request
    def _ensure_setup():
        if state["done"]:
            return None
        with lock:
            if state["done"]:
                return None
            from .cli import setup
            try:
                log.info("setup: %s", setup(seed_demo=app.config.get("SEED_DEMO")))
            except Exception:
                log.exception("Automatic database setup failed")
                db.session.rollback()
                return render_template("error.html", code=503, title="The app can't reach its database",
                                       message="Check DATABASE_URL in the hosting settings, then reload."), 503
            state["done"] = True
        return None
