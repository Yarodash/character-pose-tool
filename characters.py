"""Datasets: one folder per character.

    about.json       title
    arts/            the arts as they were uploaded
    dataset/         what the trainer gets: pictures with their captions
    card.json        looks, style and wardrobe in words; arts.jpg: a collage; colours.json: light and colour of the arts
    loras/<id>.*     each training: the LoRA file and its record

`characters` next to the code holds the ready one and is never written to; everything made on the site goes to DATA."""
import hashlib
import io
import json
import os
import re
import time

from PIL import Image, ImageOps

import config

READY, OWN = config.HERE / "characters", config.DATA / "characters"
EXT = {".png", ".jpg", ".jpeg", ".webp"}


def _join():
    """GitHub takes no file over 100 MB, so the ready LoRA is stored there in parts: put it together at the first start."""
    for note in READY.glob("*/loras/*.parts.json"):
        want, whole = json.loads(note.read_text(encoding="utf-8")), note.with_name(note.name.replace(".parts.json", ".safetensors"))
        if whole.is_file() and whole.stat().st_size == want["size"]:
            continue
        tmp, sha = whole.with_suffix(f".{os.getpid()}.tmp"), hashlib.sha256()
        with open(tmp, "wb") as out:
            for name in want["parts"]:
                data = (note.parent / name).read_bytes()
                sha.update(data)
                out.write(data)
        if sha.hexdigest() != want["sha256"]:
            tmp.unlink()
            raise SystemExit(f"Файл {whole.name} завантажено з пошкодженням. Завантажте репозиторій ще раз.")
        config.replace(tmp, whole)


_join()


class Stop(RuntimeError):
    """Something a person has to change; trying again would not help."""


def home(cid):
    for base in (OWN, READY):
        if re.fullmatch(r"\w{1,40}", cid) and (base / cid / "about.json").is_file():
            return base / cid
    raise KeyError(cid)


def own(cid):
    return home(cid).parent == OWN


def _json(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def pictures(folder):
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in EXT) if folder.is_dir() else []


def card(cid):
    return _json(home(cid) / "card.json")


def colours(cid):
    return _json(home(cid) / "colours.json")


def dataset(cid):
    return [{"file": p.name, "text": t.read_text(encoding="utf-8") if (t := p.with_suffix(".txt")).is_file() else ""} for p in pictures(home(cid) / "dataset")]


def loras(cid):
    """Records of the finished trainings, the newest first."""
    found = [_json(p) for base in (OWN, READY) for p in (base / cid / "loras").glob("*.json") if not p.name.endswith(".parts.json") and p.with_suffix(".safetensors").is_file()]
    return sorted(found, key=lambda r: -r["created"])


def lora_file(cid, lid):
    for base in (OWN, READY):
        if re.fullmatch(r"\w{1,60}", lid) and (p := base / cid / "loras" / f"{lid}.safetensors").is_file():
            return p
    raise Stop("для цього датасету ще немає такої LoRA: спершу навчіть її")


def short(cid):
    h = home(cid)
    about, arts = _json(h / "about.json"), pictures(h / "arts")
    return {"id": cid, "title": about["title"], "own": own(cid), "arts": len(arts) or about.get("arts", 0), "collage": (h / "arts.jpg").is_file(),
            "first": arts[0].name if arts else None, "loras": loras(cid)}


def everything():
    ids = {p.parent.name: _json(p).get("created", 0) for base in (READY, OWN) for p in base.glob("*/about.json")}
    return [short(cid) for cid in sorted(ids, key=ids.get)]


def full(cid):
    h = home(cid)
    return {**short(cid), "card": card(cid), "files": [p.name for p in pictures(h / "arts")]}


def create(title):
    cid = time.strftime("c%m%d_%H%M%S")
    (OWN / cid / "arts").mkdir(parents=True)
    (OWN / cid / "about.json").write_text(json.dumps({"title": title, "created": time.time()}, ensure_ascii=False), encoding="utf-8")
    return cid


def _arts(cid):
    if not own(cid):
        raise Stop("готовий датасет не змінюється: створіть свій")
    return home(cid) / "arts"


def add_art(cid, raw):
    """The name comes from the content, so the same art cannot get in twice."""
    folder = _arts(cid)
    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGBA")
    except Exception:
        raise Stop("файл не схожий на картинку (потрібні PNG, JPG або WEBP)")
    if min(im.size) < 200:
        raise Stop("картинка замала: потрібно від 200 пікселів за коротшою стороною")
    flat = Image.new("RGB", im.size, "white")
    flat.paste(im, mask=im.getchannel("A"))
    name = f"art_{hashlib.sha1(raw).hexdigest()[:10]}.png"
    flat.save(folder / name, compress_level=3)
    return name


def remove_art(cid, name):
    path = _arts(cid) / name
    if path in pictures(path.parent):
        path.unlink()
