"""应用入口。所有业务接口共用身份与存储，仅测试显式注入替身。"""

import os
from contextlib import asynccontextmanager
from importlib.util import find_spec
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from contracts.materials import LibraryEngine

from . import documents, libraries, settings, workspace
from .assessment.routes import router as assessment_router
from .context import (
    COOKIE_NAME,
    Clock,
    DeactivateHook,
    ObserveHook,
    Services,
    find_learner,
    session_hash,
    system_time,
)
from .courses.routes import router as course_router
from .db import ROOT, Database
from .http import ApiBoundary, install_error_handlers
from .identity import auth, governance, sessions
from .migrate import MIGRATION_DIRS, migrate
from .reports.routes import router as report_router
from .review.routes import router as review_router
from .review.schedule import deactivate


def create_app(
    db_path: str | Path | None = None,
    *,
    engine: LibraryEngine | None = None,
    clock: Clock | None = None,
    web_dist: str | Path | None = None,
    on_deactivate: DeactivateHook | None = None,
    observe: ObserveHook | None = None,
    include_learning: bool = True,
    migration_dirs: tuple[Path, ...] = MIGRATION_DIRS,
) -> FastAPI:
    routers = [
        auth.router,
        governance.router,
        settings.router,
        course_router,
        workspace.router,
        libraries.router,
        documents.router,
        assessment_router,
        review_router,
        report_router,
    ]
    hooks = [deactivate]
    if on_deactivate:
        hooks.append(on_deactivate)
    revoke = None
    if include_learning and find_spec("server.wechat"):
        from . import wechat

        routers.append(wechat.router)
    if include_learning and find_spec("learning.mistakes"):
        from learning import mistakes

        routers.append(mistakes.router)
    if include_learning and find_spec("learning.course"):
        from learning import course

        routers.append(course.router)
    if include_learning and find_spec("learning.tutor"):
        from learning import tutor

        routers.append(tutor.router)
    if include_learning and find_spec("learning.coach"):
        from learning import coach

        routers.append(coach.router)
        hooks.append(coach.deactivate)
        revoke = getattr(coach, "revoke", None)
        if observe is None:
            observe = coach.observe

    def on_disabled(db, scope, point, now):
        for callback in hooks:
            callback(db, scope, point, now)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(db_path)
        selected = engine
        if selected is None:
            from learning.library import create_engine

            selected = create_engine()
        migrate(db, migration_dirs)
        app.state.services = Services(db, selected, clock or system_time, on_disabled, observe, revoke)
        yield

    app = FastAPI(
        title="MasteryPath",
        version="0.5",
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
        with services.database.transaction(write=True) as db:
            token, learner_id, seconds = sessions.new_guest(db, services.clock())
        sessions.cookie(request, response, token, seconds)
        return {"learnerId": learner_id}

    for router in routers:
        app.include_router(router, prefix="/api/v1")

    dist = Path(web_dist) if web_dist is not None else ROOT / "web/dist"
    if dist.is_dir():

        @app.get("/favicon.ico", include_in_schema=False)
        def favicon():
            return RedirectResponse(url="/mark.svg", status_code=302)

        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


app = create_app()
