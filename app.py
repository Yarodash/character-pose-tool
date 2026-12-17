"""The site: python app.py, then http://127.0.0.1:7870

Only this computer can open it (it shows the customer's arts), and only its own page may start steps: they cost money.
"""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

import characters
import config
import engine
import fal
import training

app = FastAPI(title="Pose flow", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
MAX_ART = 40 * 1024 ** 2


@app.middleware("http")
async def only_from_the_page(request: Request, call_next):
    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin")
        if request.headers.get("sec-fetch-site", "same-origin") != "same-origin" or (
                origin and urlsplit(origin).netloc != request.headers.get("host")):
            return JSONResponse({"detail": "запит не з цієї сторінки"}, 403)
    answer = await call_next(request)
    answer.headers["X-Content-Type-Options"] = "nosniff"
    if not request.url.path.startswith("/img/"):
        answer.headers["Cache-Control"] = "no-cache"
    return answer


@app.exception_handler(characters.Stop)
async def stop(request, err):
    return JSONResponse({"detail": str(err)}, 400)


# ---- the key of fal.ai -----------------------------------------------------------------------
class Key(BaseModel):
    key: str = Field(min_length=1, max_length=300)


@app.get("/api/key")
def has_key():
    """Never the key itself, only its last characters."""
    value = os.environ.get("FAL_KEY", "")
    return {"set": bool(value), "end": value[-4:] if len(value) > 20 else ""}


@app.post("/api/key")
def set_key(new: Key):
    value = new.key.strip().strip("\"'")
    if not re.fullmatch(r"[\x21-\x7e]{10,300}", value):
        raise HTTPException(400, "Це не схоже на ключ fal.ai: у ньому не буває пробілів і кирилиці")
    try:
        fal.set_key(value)
    except ValueError as err:
        raise HTTPException(400, str(err))
    return has_key()


# ---- datasets ------------------------------------------------------------------------------
def _known(cid):
    try:
        characters.home(cid)
    except KeyError:
        raise HTTPException(404, "немає такого датасету")
    return cid


def _full(cid):
    return {**characters.full(_known(cid)), "training": engine.trainings(cid)}


class Title(BaseModel):
    title: str = Field(min_length=1, max_length=60)


@app.get("/api/characters")
def all_characters():
    return [{**c, "training": engine.trainings(c["id"])} for c in characters.everything()]


@app.post("/api/characters")
def create(new: Title):
    if not new.title.strip():
        raise HTTPException(400, "Назвіть датасет")
    return _full(characters.create(new.title.strip()))


@app.get("/api/characters/{cid}")
def character(cid: str):
    return _full(cid)


@app.post("/api/characters/{cid}/arts")
async def add_art(cid: str, request: Request):
    """One file per request, as it is."""
    raw = bytearray()
    async for part in request.stream():
        raw += part
        if len(raw) > MAX_ART:
            raise HTTPException(413, "файл більший за 40 МБ")
    await run_in_threadpool(characters.add_art, _known(cid), bytes(raw))
    return _full(cid)


@app.delete("/api/characters/{cid}/arts/{name}")
def remove_art(cid: str, name: str):
    characters.remove_art(_known(cid), name)
    return _full(cid)


# ---- runs ------------------------------------------------------------------------------------
def _run(rid):
    try:
        if re.fullmatch(r"\w{1,60}", rid):
            return engine.load(rid)
    except StopIteration:
        pass
    raise HTTPException(404, "немає такого запуску")


def _state(run):
    with run.lock:
        shown = {k: v for k, v in run.items() if k != "job"}
        return {**shown, "ready": list(engine.ready(run)), "waits": engine.waits(run), "spent": round(fal.spent(), 2), "limit": config.LIMIT_USD}


def _key():
    try:
        fal.key()
    except RuntimeError as err:
        raise HTTPException(400, str(err))


class Pose(BaseModel):
    pose: str = Field(min_length=3, max_length=8000)  # one pose, or a list with one pose per line
    character: str
    lora: str


class Training(BaseModel):
    character: str
    steps: int = Field(ge=100, le=3000)


@app.get("/api/poses")
def poses(character: str, lora: str = ""):
    return engine.gallery(_known(character), lora)


@app.post("/api/runs")
def new(order: Pose):
    lines = [re.sub(r"\s+", " ", re.sub(r"^\s*(\d+\s*[.)]|[-*•])\s+", "", line)).strip() for line in order.pose.splitlines()]
    wanted = [p for p in lines if p]
    if not wanted or len(wanted) > 30 or any(not 3 <= len(p) <= 400 for p in wanted):
        raise HTTPException(400, "Одна поза на рядок: від 3 до 400 символів, не більше 30 поз за раз")
    characters.lora_file(_known(order.character), order.lora)
    _key()
    return _state(engine.new(wanted, True, order.character, order.lora))


@app.post("/api/trainings")
def train(order: Training):
    if engine.trainings(_known(order.character))["run"] and any(r["state"] == "work" for r in engine.trainings(order.character)["runs"]):
        raise HTTPException(409, "цей датасет уже навчається")
    _key()
    return _state(engine.new_training(order.character, order.steps, True))


@app.get("/api/runs/{rid}")
def state(rid: str):
    return _state(_run(rid))


@app.post("/api/runs/{rid}/start/{card}")
def start(rid: str, card: str):
    """Go on from the step where the run has stopped: after an error or a restart of the site. The rest follows by itself."""
    run = _run(rid)
    _key()
    with run.lock:
        run["auto"] = True
    if not engine.start(run, card):
        raise HTTPException(409, "ця картка ще не може стартувати: " + engine.waits(run).get(card, "вона вже працює або не потрібна"))
    return _state(run)


# ---- pictures -----------------------------------------------------------------------------------
@app.get("/img/character/{cid}/{folder}/{name}")
def of_character(cid: str, folder: str, name: str):
    home = characters.home(_known(cid))
    path = home / "arts.jpg" if folder == "collage" else home / folder / name
    if folder not in ("arts", "dataset", "collage") or not re.fullmatch(r"\w{1,80}\.(png|jpe?g|webp)", name) or not path.is_file():
        raise HTTPException(404, "немає такої картинки")
    return FileResponse(path, headers={"Cache-Control": "no-cache" if folder == "collage" else "private, max-age=3600"})


@app.get("/img/{rid}/{name}")
def img(rid: str, name: str, download: bool = False):
    folder = _run(rid).dir
    if not re.fullmatch(r"\w{1,40}\.png(\.jpg)?", name) or not (folder / name).is_file():
        raise HTTPException(404, "немає такої картинки")
    return FileResponse(folder / name, headers={"Cache-Control": "private, max-age=86400"},
                        filename=(f"{rid}_4K.png" if name in ("klein.png", "final.png") else f"{rid}_{name}") if download else None)


@app.get("/favicon.ico", include_in_schema=False)
def icon():
    return Response(status_code=204)


app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent / "site", html=True), name="site")

if __name__ == "__main__":
    import uvicorn
    print(f"http://127.0.0.1:{config.PORT}", flush=True)
    if os.environ.get("FLOW_OPEN"):  # set by start.cmd and start.sh
        import threading
        import webbrowser
        threading.Timer(1.5, webbrowser.open, [f"http://127.0.0.1:{config.PORT}"]).start()
    uvicorn.run(app, host="127.0.0.1", port=config.PORT, log_level="warning")
