"""
Main FastAPI application entry point for RouteSure – Mangaluru City Bus Journey Planner.
Reuses SureRoute's FastAPI + Jinja2 + StaticFiles structure with local JSON fallback.
"""

from __future__ import annotations

import os

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from backend.routes_api import router as api_router
from backend.transit_data import get_transit_network

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = FastAPI(
    title="RouteSure – Mangaluru City Bus Journey Planner",
    description="Reliability-aware Mangaluru city bus journey planner powered by A* search.",
    version="1.0.0",
)

origins = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))


@app.on_event("startup")
def warm_transit_graph():
    """Pre-load the Mangaluru transit graph and hash maps on startup."""
    network = get_transit_network()
    print(
        f"RouteSure ready: {len(network.stops_map)} stops, "
        f"{len(network.routes_map)} routes, "
        f"{sum(len(v) for v in network.graph_adj.values())} graph edges."
    )


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse(request, "index.html")


@app.get("/auth", response_class=HTMLResponse)
async def auth_page(request: Request):
    return templates.TemplateResponse(request, "auth.html")


if __name__ == "__main__":
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port)
