"""From a folder of arts to a LoRA: the cards of the second flowchart. What is ready for the same arts is not made again."""
import hashlib
import json
import math
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

import characters
import config
import fal
import tone
from characters import Stop

MIN_ARTS = 5
MAX_AREA = 1.5e6        # the trainer works at about one megapixel: larger files only make the upload longer
LEARNING_RATE = 1e-4


def _stamp(files):
    return hashlib.sha1("|".join(f.name for f in files).encode()).hexdigest()[:12]


def _sheets(files, per=10, cols=5, cell=(360, 600)):
    for s in range(0, len(files), per):
        chunk = files[s:s + per]
        sheet = Image.new("RGB", (cell[0] * min(cols, len(chunk)), cell[1] * math.ceil(len(chunk) / cols)), (238, 241, 245))
        for i, f in enumerate(chunk):
            im = Image.open(f).convert("RGB")
            im.thumbnail((cell[0] - 8, cell[1] - 8), Image.LANCZOS)
            sheet.paste(im, (i % cols * cell[0] + (cell[0] - im.width) // 2, i // cols * cell[1] + (cell[1] - im.height) // 2))
        yield sheet


# ---- 1. pictures ----------------------------------------------------------------------------
def arts(run, at, note):
    home = characters.home(run["character"])
    files, ds, mark = characters.pictures(home / "arts"), home / "dataset", home / "arts.json"
    if files and len(files) < MIN_ARTS:
        raise Stop(f"замало артів: {len(files)}, потрібно щонайменше {MIN_ARTS}")
    if not files and not characters.pictures(ds):
        raise Stop("додайте арти персонажа")
    ready = not files or (mark.is_file() and json.loads(mark.read_text())["stamp"] == _stamp(files))
    if not ready:
        ds.mkdir(exist_ok=True)
        wanted = set()
        for f in files:
            im = Image.open(f).convert("RGB")
            parts = [(f.stem, im)]
            if im.width / im.height < 0.5:  # a very tall comic panel: the upper body once more, large
                parts.append((f.stem + "_top", im.crop((0, 0, im.width, min(im.height, int(im.width / 0.72))))))
            for stem, part in parts:
                k = min(1.0, (MAX_AREA / (part.width * part.height)) ** 0.5)
                if k < 1:
                    part = part.resize((round(part.width * k), round(part.height * k)), Image.LANCZOS)
                part.save(ds / f"{stem}.jpg", quality=97, subsampling=0)
                wanted.add(stem)
        for p in list(ds.iterdir()):  # of arts that have been taken out
            if p.stem not in wanted:
                p.unlink()
        sheet = next(_sheets(files[:8], per=8, cols=4))
        sheet.save(home / "arts.jpg", quality=88)
        (home / "colours.json").write_text(json.dumps(tone.target(files)))
        mark.write_text(json.dumps({"stamp": _stamp(files)}))
    n = characters.short(run["character"])["arts"]
    sheet = Image.open(home / "arts.jpg").convert("RGB")
    return {"image": run.save(sheet, "arts.png"), "size": sheet.size, "usd": 0, "reused": ready,
            "text": f"Артів: {n}. Картинок у датасеті: {len(characters.pictures(ds))}."}


# ---- 2. the character in words ----------------------------------------------------------------
_TEXT = {"type": "string"}
LOOK = {"type": "object", "properties": {
    "noun": {"type": "string", "description": 'what to call the character, one or two English words: "woman", "man", "girl", "boy", "robot"...'},
    "summary": {"type": "string", "description": "3-5 sentences: face, hair, eyes, skin marks, body type, small accessories; what makes the character recognisable"},
    "figure": {"type": "string", "description": "one plain sentence about the build and proportions as the arts show them, for the same models, beginning with 'The character is'"},
    "style": {"type": "string", "description": "2-3 sentences: the drawing style of the arts: line, shading, colours, backgrounds, proportions"},
    "drawing": {"type": "string", "description": "the same style as an instruction to an image model, 25-45 words, ending with the proportions of body and face"},
    "line": {"type": "string", "description": 'only line and shading, 10-18 words, continuing "drawn with ..."'},
    "outfits": {"type": "array", "items": {"type": "object", "properties": {"id": _TEXT, "description": _TEXT}}}}}
LOOK_RULES = """These sheets show arts of ONE character. Describe the character and the style for models that will never see the arts.
Answer in English. outfits: every distinct outfit that appears, each garment with its colour and the shoes when they are in view; say so when an
outfit is seen only down to the waist. Ignore other people, speech bubbles and comic effects. Describe only what is visible."""


def trigger(title, cid):
    """A word no model knows yet: it will mean this character."""
    return "ohwx_" + (re.sub(r"[aeiou\W\d_]", "", title.lower().encode("ascii", "ignore").decode())[:8] or cid[-4:])


def look(run, at, note):
    cid = run["character"]
    home = characters.home(cid)
    files, card, usd = characters.pictures(home / "arts"), characters.card(cid), 0
    ready = bool(card) and (not files or card.get("stamp") == _stamp(files))
    if not ready:
        some = files[::math.ceil(len(files) / 40)]
        card, usd = fal.ask(config.CHECK_MODEL, LOOK_RULES, LOOK, note, usd=0.12, images=[(f"Sheet {i}:", s) for i, s in enumerate(_sheets(some), 1)])
        title = characters.short(cid)["title"]
        card = {"name": title, "trigger": trigger(title, cid), "stamp": _stamp(files), **card}
        (home / "card.json").write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"card": card, "usd": usd, "reused": ready}


# ---- 3. captions ---------------------------------------------------------------------------------
CAPTION_RULES = """You write training captions for a text-to-image LoRA of ONE character. The images are labelled.
For every image write 35-80 words of plain English sentences. Call the character only "{trigger}" - the trainer must learn from that word who this is
and how the character is drawn. So never mention the hair, eyes, skin marks, face shape, figure or age, and never the drawing style, the medium or the quality.
Describe everything that changes from picture to picture, in this order:
1) framing and camera angle ("Full-body view from a low angle.");
2) the pose: how the character stands or sits, where both arms, hands and legs are, where the eyes look, what is held;
3) the expression;
4) every garment with its colour, and the shoes if they are in view;
5) the place and the light;
6) things that do not belong to a clean picture, each in plain words: a speech bubble or its tail, speed lines, sweat drops, symbols, a cropped second
   person, a part of the body cut off by the frame.
Left and right of the body are the character's own. Describe only what is visible. Answer with one caption per label."""


def captions(run, at, note):
    cid = run["character"]
    word, files = characters.card(cid)["trigger"], characters.pictures(characters.home(cid) / "dataset")
    todo = [f for f in files if not f.with_suffix(".txt").is_file()]

    def batch(i):
        part = todo[i:i + 4]
        said, usd = fal.ask(config.CHECK_MODEL, CAPTION_RULES.replace("{trigger}", word), {"type": "object", "properties": {f"image_{n}": _TEXT for n in range(1, len(part) + 1)}},
                            f"{note} {i // 4 + 1}", usd=0.05, side=1200, images=[(f"image_{n}:", f) for n, f in enumerate(part, 1)])
        for n, f in enumerate(part, 1):
            text = " ".join(said[f"image_{n}"].split())
            f.with_suffix(".txt").write_text(text if word in text else f"{word}. {text}", encoding="utf-8")
        return usd

    with ThreadPoolExecutor(4) as pool:
        usd = sum(pool.map(batch, range(0, len(todo), 4)))
    return {"usd": usd, "reused": not todo, "captions": characters.dataset(cid)}


# ---- 4. training -----------------------------------------------------------------------------------
def price(steps):
    return round(0.0043 * max(steps, 100), 2)


def teach(run, at, note):
    """The order is written down before waiting: after a crash or a restart the same training is picked up, not paid twice."""
    cid, steps = run["character"], run["steps"]
    word, usd = characters.card(cid)["trigger"], price(steps)
    if not run.get_job():
        fal.afford(usd)  # before anything leaves the computer
        pack = run.dir / "dataset.zip"
        with zipfile.ZipFile(pack, "w", zipfile.ZIP_STORED) as z:
            for f in characters.pictures(characters.home(cid) / "dataset"):
                z.write(f, f.name)
                z.write(f.with_suffix(".txt"), f.stem + ".txt")
        run.set_job(fal.train(pack, {"steps": steps, "learning_rate": LEARNING_RATE, "resolution": 1024, "trigger_phrase": word}, usd, note))
        pack.unlink()
    job = run.get_job()
    path = characters.OWN / cid / "loras" / f"{run['id']}.safetensors"
    try:
        fal.trained(job, path)
    except fal.Refused as why:  # it has not run and has cost nothing: the next press orders it anew
        run.set_job(None)
        raise Stop(str(why))
    return {"usd": usd, "params": {"кроки": steps, "learning rate": LEARNING_RATE, "роздільність": 1024, "слово-тригер": word,
                                   "картинок": len(characters.pictures(characters.home(cid) / "dataset"))},
            "text": f"Файл LoRA: {path.stat().st_size / 1e6:.0f} МБ."}


# ---- 5. ready ------------------------------------------------------------------------------------------
def lora(run, at, note):
    cid = run["character"]
    t = run.all("teach")[-1]
    record = {"id": run["id"], "title": f"{run['steps']} кроків, {time.strftime('%d.%m %H:%M')}", "steps": run["steps"], "created": time.time(), "usd": t["usd"], "run": run["id"]}
    (characters.OWN / cid / "loras" / f"{run['id']}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"lora": record["id"], "title": record["title"]}


DO = {"arts": arts, "look": look, "captions": captions, "teach": teach, "lora": lora}
