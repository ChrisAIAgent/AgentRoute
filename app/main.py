import asyncio
from contextlib import asynccontextmanager, ExitStack

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import sessionmaker

from app.session import install_sessions
from app.config import DATABASE_URL, WEB_DIST
from app.db import make_engine, migrate
from app.errors import AppError
from app.api import health, projects, imports, drivers, visits, solve, jobs, solutions, schema, exports, maintenance, road_routes, events, planning, planning_intake, tac, dashboard, geo
from app.api import plan_collaboration, shadow_audit, shots
from app.services.importer import ImportStore
from app.services.jobs import JobStore
from app.services.idempotency import IdempotencyStore
from app.services.events import EventBus
from app.services.maintenance import Maintenance, database_lease, database_path, log
from app.services.tac_runs import TacStore


def create_app(database_url=DATABASE_URL):
    @asynccontextmanager
    async def lifespan(application):
        engine = make_engine(database_url)
        with ExitStack() as shutdown:
            path = database_path(engine)
            storage = Maintenance(path) if path else None
            application.state.maintenance = storage
            if storage:
                shutdown.enter_context(database_lease(path))
                shutdown.enter_context(storage.logging())
            shutdown.callback(engine.dispose)
            migrate(engine)
            application.state.engine = engine
            application.state.sessions = sessionmaker(engine, expire_on_commit=False)
            if storage:
                storage.clean_shots(application.state.sessions)
            application.state.imports = ImportStore()
            shutdown.callback(application.state.imports.close)
            application.state.idempotency = IdempotencyStore(application.state.sessions)
            application.state.events.bind_loop(asyncio.get_running_loop())
            application.state.jobs = JobStore(application.state.sessions, storage, application.state.events)
            shutdown.callback(application.state.jobs.close)
            application.state.tac = TacStore(application.state.sessions, application.state.events)
            shutdown.callback(application.state.tac.close)
            log.info('service ready version=%s', application.version)
            yield

    application = FastAPI(title="ChrisDispatch", version="0.2.5", lifespan=lifespan)

    @application.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message, "detail": exc.detail})

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        forbidden = {'arrival_min','start_min','finish_min','arrival','start','finish'}
        if request.method == 'PATCH' and request.url.path.endswith('/steps'):
            def fields(value, prefix=''):
                found = []
                if isinstance(value, dict):
                    for key, item in value.items():
                        path = f'{prefix}.{key}' if prefix else key
                        if key in forbidden:
                            found.append(path)
                        found.extend(fields(item, path))
                elif isinstance(value, list):
                    for i, item in enumerate(value):
                        found.extend(fields(item, f'{prefix}.{i}'))
                return found
            illegal = fields(exc.body)
            if illegal:
                return JSONResponse(status_code=422, content={'code':'E_TIME_FIELD_NOT_ALLOWED', 'message':'请只提交停点目标位置，时间由服务端计算', 'detail':{'fields':illegal}})
        return JSONResponse(status_code=422, content={"code": "E_VALIDATION", "message": "输入不合法，请检查字段",
                            "detail": {"errors": [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()]}})

    install_sessions(application)
    application.state.agent_activity = {}
    application.state.events = EventBus()
    for module in (health, projects, imports, drivers, visits, solve, jobs, solutions, schema, exports, maintenance, road_routes, events, planning, planning_intake, tac, plan_collaboration, dashboard, geo, shadow_audit, shots):
        application.include_router(module.router)
    application.include_router(imports.lab_router)
    application.include_router(imports.address_router)
    application.include_router(tac.model_router)

    @application.api_route("/api/{path:path}", methods=["GET", "POST", "PATCH", "DELETE", "PUT"], include_in_schema=False)
    def unknown_api(path: str):
        raise AppError(404, "E_NOT_FOUND", "接口不存在，请检查路径")

    if WEB_DIST.exists():
        application.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    else:
        @application.get("/")
        def missing_build():
            return JSONResponse(status_code=503, content={"message": "请先在 web 目录执行 npm ci 和 npm run build"})
    return application


app = create_app()
