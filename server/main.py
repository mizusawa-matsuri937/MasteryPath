"""应用入口。所有业务接口共用身份与存储，仅测试显式注入替身。"""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import token_urlsafe

from fastapi import FastAPI, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from contracts.materials import LibraryEngine

from . import documents, libraries, workspace
from .context import (
    COOKIE_NAME,
    COOKIE_SECONDS,
    Clock,
    DeactivateHook,
    Services,
    find_learner,
    identifier,
    session_hash,
    system_time,
)
from .db import ROOT, Database
from .http import ApiBoundary, install_error_handlers
from .migrate import MIGRATION_DIRS, migrate


def create_app(
    db_path: str | Path | None = None,
    *,
    engine: LibraryEngine | None = None,
    clock: Clock | None = None,
    web_dist: str | Path | None = None,
    on_deactivate: DeactivateHook | None = None,
    migration_dirs: tuple[Path, ...] = MIGRATION_DIRS,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(db_path)
        selected = engine
        if selected is None:
            from learning.library import create_engine

            selected = create_engine()
        migrate(db, migration_dirs)
        app.state.services = Services(db, selected, clock or system_time, on_deactivate)
        yield

    app = FastAPI(
        title="MasteryPath",
        version="0.2",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
    )
    allowed = os.getenv("MP_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")
    app.add_middleware(ApiBoundary)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[x.strip() for x in allowed.split(",")])
    install_error_handlers(app)

    @app.get("/api/v1/health")
    def health(request: Request):
        with request.app.state.services.database.transaction() as db:
            db.execute("SELECT 1 FROM schema_migrations LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.get("/api/v1/session")
    def session(request: Request, response: Response):
        services: Services = request.app.state.services
        token = request.cookies.get(COOKIE_NAME, "")
        if token:
            with services.database.transaction() as db:
                learner_id = find_learner(db, session_hash(token), services.clock())
                if learner_id:
                    return {"learnerId": learner_id}
        token, learner_id = token_urlsafe(32), identifier()
        with services.database.transaction(write=True) as db:
            now = services.clock()
            db.execute("INSERT INTO learners(id,created_at) VALUES (?,?)", (learner_id, now))
            db.execute(
                "INSERT INTO sessions(token_hash,learner_id,created_at,expires_at) VALUES (?,?,?,?)",
                (session_hash(token), learner_id, now, now + COOKIE_SECONDS * 1000),
            )
        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=COOKIE_SECONDS,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
            path="/",
        )
        return {"learnerId": learner_id}

    for router in (workspace.router, libraries.router, documents.router):
        app.include_router(router, prefix="/api/v1")

    dist = Path(web_dist) if web_dist is not None else ROOT / "web/dist"
    if dist.is_dir():

        @app.get("/favicon.ico", include_in_schema=False)
        def favicon():
            return RedirectResponse(url="/mark.svg", status_code=302)

        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


app = create_app()
