"""Dev entry point: `uv run main.py` applies pending migrations, then serves with reload.
The app itself lives in app/main.py."""

if __name__ == "__main__":
    import uvicorn
    from alembic.config import main as alembic

    from app.config import settings

    alembic(["upgrade", "head"])
    uvicorn.run("app.main:app", host="127.0.0.1", port=settings.port, reload=True, reload_dirs=["app"])
