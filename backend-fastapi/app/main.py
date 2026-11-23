from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import auth, body, health, workouts
from app.core.config import get_settings
from app.core.error_handlers import register_error_handlers
from app.core.rate_limit import RateLimitMiddleware

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    description="Backend do FitAI em FastAPI (migração incremental do Spring Boot).",
    version="0.1.0",
)

# Adicionado antes do CORS para ficar por dentro dele: o 429 também sai com headers CORS.
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(workouts.router)
app.include_router(body.measurements_router)
app.include_router(body.photos_router)
app.include_router(body.goals_router)

register_error_handlers(app)
