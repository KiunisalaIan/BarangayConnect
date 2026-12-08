import os

from dotenv import load_dotenv
from flask import Flask

from .config import Config, engine_options
from .extensions import csrf, db, login_manager

load_dotenv()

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

    from .views import admin, auth, main, reports, requests, resources
    for bp in (auth.bp, main.bp, requests.bp, resources.bp, reports.bp, admin.bp):
        app.register_blueprint(bp)

    from . import cli, template_helpers
    cli.register(app)
    template_helpers.register(app)
    return app
