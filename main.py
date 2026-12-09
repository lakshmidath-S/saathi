"""Entrypoint for launching the Saathi desktop application."""

import sys

if __name__ == "__main__":
    if "--headless-api" in sys.argv:
        import uvicorn

        uvicorn.run("saathi.api.server:app", host="127.0.0.1", port=8000, reload=False)
    else:
        from saathi.desktop import launch_desktop_app

        launch_desktop_app()
