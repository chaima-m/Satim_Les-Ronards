from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.routers import auth, api


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(title="Transaction Forecast API", version="1.0.0", description="Synthetic-data transaction forecasting and event intelligence API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(auth.router, prefix="/api")
app.include_router(api.router, prefix="/api")


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok", "demo_mode": settings.demo_mode}
  
