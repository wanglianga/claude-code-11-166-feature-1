"""FastAPI entrypoint."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .routers import auth as auth_router
from .routers import catalog as catalog_router
from .routers import common as common_router
from .routers import external as external_router
from .routers import review as review_router
from .routers import registrar as registrar_router
from .routers import students as students_router
from .seed import init_db

app = FastAPI(
    title="高校履修与毕业预审 API",
    version="1.0.0",
    description=(
        "候选路线（有条件认可 + 教务整份一次正式化）认可协议。"
        "课程以稳定课号标识、整数半学分计；在修不计已得；"
        "同一课程在整份正式分配内只能出现一次。"
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router.router)
app.include_router(catalog_router.router)
app.include_router(common_router.router)
app.include_router(students_router.router)
app.include_router(review_router.router)
app.include_router(registrar_router.router)
app.include_router(external_router.router)


@app.on_event("startup")
def _startup() -> None:
    init_db()


@app.get("/")
def root():
    return {"app": "degree-audit", "protocol": "candidate-route", "status": "ok"}
