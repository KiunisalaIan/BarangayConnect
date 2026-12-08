"""Vercel entrypoint: Vercel looks for a Flask instance named `app` here."""
from bcapp import create_app

app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
