from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from urllib.parse import quote

from .config import UPLOAD_DIR
from .database import Base, SessionLocal, engine
from .deps import NotAuthenticated
from .models import Utilisateur
from .routers import ai, auth, m1_edt, m2_presences, notifications, pages, progres, ressources
from .seed import seed
from .templating import render

app = FastAPI(title="PUI - R2 Pédagogie", description="Portail Universitaire Interactif")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

for module in (auth, pages, notifications, ressources, m1_edt, m2_presences, progres, ai):
    app.include_router(module.router)


@app.on_event("startup")
def demarrage():
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)
    db = SessionLocal()
    if db.query(Utilisateur).count() == 0:
        seed(db)
    db.close()


@app.exception_handler(NotAuthenticated)
async def non_connecte(request: Request, exc: NotAuthenticated):
    if request.url.path.startswith("/api"):
        return JSONResponse({"detail": "Authentification requise"}, status_code=401)
    chemin = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    cible = "/login" if chemin == "/" else f"/login?next={quote(chemin)}"
    return RedirectResponse(cible, status_code=303)


@app.exception_handler(HTTPException)
async def erreur_http(request: Request, exc: HTTPException):
    if "text/html" in request.headers.get("accept", ""):
        return render(request, "erreur.html", status_code=exc.status_code,
                      code=exc.status_code, detail=exc.detail)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
