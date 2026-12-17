"""fal.ai calls: pictures and LLM answers, behind a spending limit.

Money: every paid call is written to a ledger BEFORE it is sent; a call that would cross the limit is not sent. When fal
tells the real price, it replaces the reserved one.
Privacy: files at fal can be read only by the owner of the key and delete themselves; requests are not kept in the history.
"""
import base64
import io
import json
import os
import threading
import time
from functools import lru_cache
from pathlib import Path

import fal_client
import httpx
from PIL import Image

import config

REST = "https://rest.fal.ai"
CHAT = "https://fal.run/openrouter/router/openai/v1/chat/completions"
_lock = threading.Lock()


class OverBudget(RuntimeError):
    """The limit is reached: trying again would not help."""


class Refused(RuntimeError):
    """fal has not run the order and has taken nothing for it."""


class Blank(RuntimeError):
    """fal's safety filter returned an empty picture."""


# ---- money ---------------------------------------------------------------------------
def _rows():
    return json.loads(config.LEDGER.read_text(encoding="utf-8")) if config.LEDGER.exists() else []


def _write(rows):
    config.LEDGER.parent.mkdir(parents=True, exist_ok=True)
    tmp = config.LEDGER.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    config.replace(tmp, config.LEDGER)


def spent():
    return sum(r["usd"] for r in _rows())


def afford(usd):
    total = spent()
    if total + usd > config.LIMIT_USD + 1e-9:
        raise OverBudget(f"ліміт витрат: уже витрачено ${total:.2f} з ${config.LIMIT_USD:.2f}, цей крок коштує до "
                         f"${usd:.2f}. Нічого не надіслано. Ліміт змінюється у файлі .env (FAL_LIMIT_USD)")


def _reserve(endpoint, usd, note):
    with _lock:
        afford(usd)
        rows = _rows()
        rows.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "endpoint": endpoint, "usd": round(usd, 4), "note": note})
        _write(rows)


def _settle(note, usd):
    """The real price instead of the reserved one. Notes are unique."""
    with _lock:
        rows = _rows()
        next(r for r in reversed(rows) if r["note"] == note)["usd"] = round(usd, 4)
        _write(rows)


# ---- account and files -----------------------------------------------------------------
def key():
    if not os.environ.get("FAL_KEY"):
        raise RuntimeError("немає ключа fal.ai: натисніть «Ключ fal.ai» вгорі праворуч і вставте його")
    return {"Authorization": f"Key {os.environ['FAL_KEY']}"}


def _client():
    """fal's own client remembers the first key it has seen; this one follows the key set on the site."""
    key()
    return _client_of(os.environ["FAL_KEY"])


@lru_cache(None)
def _client_of(value):
    return fal_client.SyncClient(key=value)


def _account():
    key()
    return _account_of(os.environ["FAL_KEY"])


@lru_cache(None)
def _account_of(value):
    r = httpx.get(f"{REST}/users/current", headers={"Authorization": f"Key {value}"}, timeout=30)
    r.raise_for_status()
    return r.json()["nickname"]


def set_key(value):
    """Ask fal whose key it is (free) and keep it only when fal knows it."""
    try:
        _account_of(value)
    except httpx.HTTPStatusError as err:
        if err.response.status_code in (401, 403):
            raise ValueError("fal.ai не прийняв цей ключ. Перевірте, чи скопійовано його повністю")
        raise ValueError(f"fal.ai відповів помилкою {err.response.status_code}. Спробуйте ще раз за хвилину")
    except httpx.HTTPError:
        raise ValueError("не вдалося зв’язатися з fal.ai. Перевірте інтернет")
    config.save_key(value)


def _private(hours):
    """Only our own account may read the file. It has to be named: what a partner's endpoint makes belongs to the partner."""
    return {"expiration_duration_seconds": int(hours * 3600),
            "initial_acl": {"default": "forbid", "rules": [{"user": _account(), "decision": "allow"}]}}


def _bearer():
    r = httpx.post(f"{REST}/storage/auth/token", params={"storage_type": "fal-cdn-v3"}, headers=key(), json={}, timeout=60)
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _signed(url, hours):
    """A link to a private file that works without a key and dies after `hours`."""
    store, name = url.split("/files/b/")[1].split("?")[0].split("/")
    r = httpx.post(f"https://v3b.fal.media/files/b/{store}/{name}/sign", headers=_bearer(), timeout=60,
                   json={"duration": int(hours * 3600), "scope": ["read"]})
    r.raise_for_status()
    return r.text.strip().strip('"')


def _upload(path, hours):
    """Upload a file that only we can read. Small files go without the client library: on an error it may fall back to a storage
    that knows no access rules."""
    rule = _private(hours)
    if path.stat().st_size >= 100 * 1024 ** 2:
        url = _client().upload_file(path, repository="fal_v3", lifecycle=fal_client.StorageSettings(
            expires_in=rule["expiration_duration_seconds"], initial_acl=fal_client.StorageACL(
                default="forbid", rules=[fal_client.StorageACLRule(**x) for x in rule["initial_acl"]["rules"]])))
    else:
        r = httpx.post(f"{REST}/storage/upload/initiate", params={"storage_type": "fal-cdn-v3"}, timeout=60,
                       headers={**key(), "X-Fal-Object-Lifecycle-Preference": json.dumps(rule)},
                       json={"file_name": path.name, "content_type": "application/octet-stream"})
        r.raise_for_status()
        httpx.put(r.json()["upload_url"], headers={"Content-Type": "application/octet-stream"}, content=path.read_bytes(), timeout=900).raise_for_status()
        url = r.json()["file_url"]
    if httpx.get(url, headers={"Range": "bytes=0-0"}, timeout=60).status_code not in (401, 403, 404):
        _delete(url)
        raise RuntimeError("завантажений файл міг прочитати сторонній: його видалено, нічого не запущено")
    return url


def _delete(url):
    httpx.post(f"{REST}/storage/files/delete", headers=key(), json={"file_url": url}, timeout=60)  # it expires anyway


_lora_lock = threading.Lock()
LORA_DAYS = 7


def lora_link(file, name):
    """A link to a LoRA. The file is uploaded once and kept at fal for a week, readable only by us."""
    with _lora_lock:
        memo = config.DATA / "links" / f"{name}.json"
        have = json.loads(memo.read_text(encoding="utf-8")) if memo.exists() else {}
        if have.get("until", 0) < time.time() + 24 * 3600 or have.get("account") != _account():
            have = {"url": _upload(file, 24 * LORA_DAYS), "until": time.time() + LORA_DAYS * 24 * 3600, "account": _account()}
            memo.parent.mkdir(parents=True, exist_ok=True)
            memo.write_text(json.dumps(have), encoding="utf-8")
        return _signed(have["url"], hours=6)


# ---- calls -------------------------------------------------------------------------------
def data_uri(image, side=None, quality=93):
    im = image if isinstance(image, Image.Image) else Image.open(image)
    im = im.convert("RGB")
    if side and max(im.size) > side:
        im.thumbnail((side, side), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, subsampling=0)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def picture(endpoint, arguments, usd, note):
    """One paid picture. Returns (image, usd)."""
    key()
    rule = json.dumps(_private(24))
    _reserve(endpoint, usd, note)
    out = _client().submit(endpoint, arguments={**arguments, "num_images": 1},
                            headers={"X-Fal-Object-Lifecycle-Preference": rule, "X-Fal-Store-IO": "0"}).get()
    real = (out.get("usage") or {}).get("cost")
    if real:
        _settle(note, real)
    if any(out.get("has_nsfw_concepts") or []):
        raise Blank("фільтр безпеки fal повернув порожню картинку")
    url = out["images"][0]["url"]
    raw = base64.b64decode(url.split(",", 1)[1]) if url.startswith("data:") else httpx.get(
        url, headers=_bearer(), timeout=300, follow_redirects=True).raise_for_status().content
    return Image.open(io.BytesIO(raw)).convert("RGB"), real or usd


def _strict(schema):
    """Structured output wants every object closed and every field required."""
    if schema.get("type") == "object":
        return {**schema, "properties": {k: _strict(v) for k, v in schema["properties"].items()},
                "required": list(schema["properties"]), "additionalProperties": False}
    return {**schema, "items": _strict(schema["items"])} if schema.get("type") == "array" else schema


SYSTEM = ("You are a precise assistant inside an automated picture pipeline. Answer only through the structured output. "
          "Be strict and literal about what is visible.")


def ask(model, text, schema, note, images=(), side=1568, usd=0.15):
    """Text plus labelled pictures -> a dict that matches `schema`. Returns (answer, usd)."""
    content = []
    for label, image in images:
        content += [{"type": "text", "text": label}, {"type": "image_url", "image_url": {"url": data_uri(image, side)}}]
    body = {"model": model, "max_tokens": 6000,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content + [{"type": "text", "text": text}]}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": _strict(schema)}}}
    head = {**key(), "X-Fal-Store-IO": "0"}
    _reserve(model, usd, note)
    r = httpx.post(CHAT, headers=head, json=body, timeout=240)
    if r.status_code != 200:
        _settle(note, 0)
        raise RuntimeError(f"{model}: {r.status_code} {r.text[:300]}")
    out = r.json()
    cost = (out.get("usage") or {}).get("cost")
    if cost is not None:
        _settle(note, cost)
    said = out["choices"][0]["message"].get("content") or ""
    try:
        return json.loads(said), cost or 0
    except ValueError:
        raise RuntimeError(f"{model}: відповідь не у потрібній формі: {said[:200]}")


# ---- training -------------------------------------------------------------------------------
def train(pack, params, usd, note):
    """Order a training and return at once what is needed to pick it up later."""
    url = _upload(pack, hours=48)
    _reserve(config.TRAINER, usd, note)
    # The result gets no access rule, only a date of deletion: files of a partner's endpoint belong to the partner, and a "forbid" locks out
    # the one who paid. Its link is long and random, and the file is fetched at once.
    keep = {"X-Fal-Object-Lifecycle-Preference": json.dumps({"expiration_duration_seconds": 3 * 24 * 3600})}
    rid = _client().submit(config.TRAINER, arguments={"images_data_url": _signed(url, hours=24), **params}, headers=keep).request_id
    return {"request": rid, "dataset": url, "note": note}


def trained(job, path):
    """Wait for the training and save its LoRA as `path`."""
    while not isinstance(_client().status(config.TRAINER, job["request"]), fal_client.Completed):
        time.sleep(10)
    try:
        url = _client().result(config.TRAINER, job["request"])["lora_file"]["url"]
    except fal_client.FalClientHTTPError as err:
        if "User is locked" in str(err):
            _settle(job["note"], 0)
            raise Refused("fal не запустив навчання: на рахунку немає грошей. Поповніть його на fal.ai/dashboard/billing")
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    with httpx.stream("GET", url, headers=_bearer(), timeout=900, follow_redirects=True) as r, open(tmp, "wb") as f:
        r.raise_for_status()
        for block in r.iter_bytes():
            f.write(block)
    tmp.replace(path)
    _delete(job["dataset"])  # the arts are not left lying there
