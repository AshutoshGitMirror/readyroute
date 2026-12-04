from __future__ import annotations

from fastapi import FastAPI, HTTPException


def create_app(*args, **kwargs) -> FastAPI:
    app = FastAPI(title="ReadyRoute API")

    @app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def _not_implemented(full_path: str):
        raise HTTPException(status_code=501, detail="M5: API not implemented yet")

    return app


app = create_app()
