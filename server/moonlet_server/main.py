from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .bootstrap import seed
from .config import Settings, get_settings
from .db import Database
from .routers import admin, auth, features, me
from .security import GoogleIdTokenVerifier, GoogleVerifier


def create_app(settings: Settings | None = None, google_verifier: GoogleVerifier | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database_url)
        db.create_all()
        with db.open() as session:
            seed(session, settings.owner_email)
        app.state.db = db
        yield
        db.engine.dispose()

    app = FastAPI(title="Moonlet", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.google_verifier = google_verifier or GoogleIdTokenVerifier(settings.google_client_id_list)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for module in (auth, me, features, admin):
        app.include_router(module.router)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    return app


app = create_app()
