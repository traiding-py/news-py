"""Entry point for production servers: gunicorn run:app"""
from main import app

if __name__ == "__main__":
    app.run()
