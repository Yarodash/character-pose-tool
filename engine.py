"""Both flowcharts as a program: a pose to a picture, and a folder of arts to a LoRA. `path` is the order of the steps and `ready` the
next one. A run goes through them by itself; a person only continues one that has stopped (an error, a restart of the site).

Every run is a folder with run.json and its pictures. `examples` next to the code holds ready runs, new ones go to DATA/runs."""
import json
import re
import threading
import time
import traceback

import characters
import config
import fal
import steps
import training

CARDS = {"pose": ("plan", "comp", "check", "klein", "tone", "done"), "train": ("arts", "look", "captions", "teach", "lora")}
DO = {**steps.DO, **training.DO}
TITLES = {"plan": "промпти", "comp": "композицію", "check": "перевірку композиції", "klein": "картинку від Klein", "tone": "tone mapping",
          "arts": "картинки", "look": "картку персонажа", "captions": "підписи", "teach": "навчання"}
ATTEMPTS = 3  # compositions at most; the first good one goes on, and if all are bad, the best of them
RETRIES = 2  # the automatic mode repeats a step this many times after a technical error (network, a busy service)
RUNS, EXAMPLES = config.DATA / "runs", config.HERE / "examples"


class Run(dict):
    """id, kind, character, pose and lora or steps, auto, tries {card: [{at, state, ...}]}. `at` is {"comp": 1, 2 or 3} for a composition and its check, else {}."""

    def __init__(self, data, folder):
        super().__init__({"kind": "pose", "character": "roxy", "lora": "klein_800", "queued": False, "list": [], **data})
        self.lock = threading.RLock()
        self.dir = folder

    # -- files
    def save(self, image, name):
        image.save(self.dir / name, compress_level=3)
        small = image.copy()
        small.thumbnail((900, 1200))
        small.save(self.dir / f"{name}.jpg", quality=88)
        return name

    def file(self, name):
        return self.dir / name

    def write(self):
        tmp = self.dir / "run.tmp"
        tmp.write_text(json.dumps(self, ensure_ascii=False, indent=1), encoding="utf-8")
        config.replace(tmp, self.dir / "run.json")

    # -- what has happened
    def all(self, card):
        return [t for t in self["tries"][card] if t["state"] == "done"]

    def get(self, card, **at):
        return next((t for t in reversed(self.all(card)) if t["at"] == at), None)

    def plan(self):
        return self.all("plan")[-1]["plan"]

    # -- a training that has been ordered and may outlive this program
    def get_job(self):
        return dict.get(self, "job")

    def set_job(self, job):
        with self.lock:
            self["job"] = job
            self.write()


def path(run):
    """Every step of this run in its order, one after another. A bad composition adds another one with its own check."""
    if run["kind"] == "train":
        return [(card, {}) for card in CARDS["train"]]
    shots = []
    for n in range(1, ATTEMPTS + 1):
        shots += [("comp", {"comp": n}), ("check", {"comp": n})]
        seen = run.get("check", comp=n)
        if not seen or seen["good"] or (run.all("klein") and not run.get("comp", comp=n + 1)):  # what has gone on to Klein stays as it was
            break
    return [("plan", {}), *shots, ("klein", {}), ("tone", {}), ("done", {})]


def ready(run):
    """{card: attempt} of the step that may start now; empty while one is working or when all are done."""
    if any(t["state"] == "work" for tries in run["tries"].values() for t in tries):
        return {}
    return next(({card: at} for card, at in path(run) if not run.get(card, **at)), {})


def waits(run):
    """{card: what it is waiting for} for the cards that cannot start yet."""
    steps_, out = path(run), {}
    for (before, b), (card, at) in zip(steps_, steps_[1:]):
        if not run.get(before, **b) and not run.get(card, **at):
            out[card] = "чекає на " + TITLES[before]
    return out


def start(run, card):
    """Start one step in the background. Returns False when it may not start now."""
    with run.lock:
        at = ready(run).get(card)
        if at is None:
            return False
        run["queued"] = False
        t = {"at": dict(at), "state": "work", "started": time.time()}
        run["tries"][card].append(t)
        note = f"{run['id']} {card} #{len(run['tries'][card])}"
        run.write()
    threading.Thread(target=_work, args=(run, card, t, note), daemon=True).start()
    return True


def _work(run, card, t, note):
    try:
        got = {**DO[card](run, t["at"], note), "state": "done"}
    except Exception as err:
        traceback.print_exc()
        got = {"state": "error", "error": (str(err) if isinstance(err, (fal.OverBudget, characters.Stop)) else f"{type(err).__name__}: {err}")[:600], "fatal": isinstance(err, (fal.OverBudget, characters.Stop))}
    with run.lock:
        t.update(got, seconds=round(time.time() - t["started"], 1))
        run.write()
    advance(run)


def advance(run):
    """The automatic mode: start the next step; after the last one, the next pose of the list."""
    with run.lock:
        if not run["auto"] or any(t["state"] == "work" for tries in run["tries"].values() for t in tries):
            return
        for card, at in ready(run).items():
            bad = [t for t in run["tries"][card] if t["state"] == "error" and t["at"] == at]
            if any(t.get("fatal") for t in bad):
                return  # no money left, or no LoRA: the rest of the list would stop at the same place
            if len(bad) <= RETRIES:
                start(run, card)
                return
    for rid in run["list"]:
        other = load(rid)
        with other.lock:
            if other["queued"]:
                other.update(queued=False, auto=True)
                other.write()
                break
    else:
        return
    advance(other)


# ---- runs on the disk ----------------------------------------------------------------------
_runs, _guard = {}, threading.RLock()


def _add(rid, **what):
    run = Run({"id": rid, **what, "created": time.time(), "tries": {c: [] for c in CARDS[what["kind"]]}}, RUNS / rid)
    run.dir.mkdir(parents=True)
    run.write()
    with _guard:
        _runs[rid] = run
    return run


def _free():
    """An id that is also the time; two orders within one second do not meet."""
    with _guard:
        while (RUNS / (rid := time.strftime("%m%d_%H%M%S"))).exists() or (RUNS / f"{rid}_01").exists():
            time.sleep(0.2)
        return rid


def new(poses, auto, character="roxy", lora="klein_800"):
    """One run for each pose. The first one starts, the others wait in the queue. Returns the first."""
    with _guard:
        rid = _free()
        ids = [rid] if len(poses) == 1 else [f"{rid}_{n:02d}" for n in range(1, len(poses) + 1)]
        made = [_add(i, kind="pose", character=character, lora=lora, pose=pose, auto=auto and i == ids[0], queued=i != ids[0], list=ids) for i, pose in zip(ids, poses)]
    advance(made[0])
    return made[0]


def new_training(character, steps_, auto):
    with _guard:
        run = _add(_free(), kind="train", character=character, steps=steps_, auto=auto)
    advance(run)
    return run


def load(rid):
    with _guard:
        if rid not in _runs:
            folder = next(d for d in (RUNS / rid, EXAMPLES / rid) if (d / "run.json").is_file())
            run = Run(json.loads((folder / "run.json").read_text(encoding="utf-8")), folder)
            for t in (t for ts in run["tries"].values() for t in ts if t["state"] == "work"):  # the server was stopped meanwhile
                t.update(state="error", error="сайт було зупинено під час цього кроку", seconds=0)
            run.update(auto=False, queued=False)  # nothing paid starts by itself after a restart
            _runs[rid] = run
        return _runs[rid]


def _every(kind, character):
    """Runs of one character, the oldest first."""
    for p in [*EXAMPLES.glob("*/run.json"), *RUNS.glob("*/run.json")]:
        try:
            load(p.parent.name)
        except (OSError, ValueError, KeyError):
            continue  # a damaged folder does not take the site down
    return sorted((r for r in list(_runs.values()) if r["kind"] == kind and r["character"] == character), key=lambda r: r["created"])


def state(run):
    with run.lock:
        end, tries = run.all(CARDS[run["kind"]][-1]), [t for ts in run["tries"].values() for t in ts]
        return (("accepted" if end[-1].get("accepted", True) else "best") if end else "work" if any(t["state"] == "work" for t in tries)
                else "queued" if run["queued"] else "open" if tries else "none")


def key(pose):
    """The same words are the same pose, whatever the case and the punctuation."""
    return re.sub(r"[\W_]+", " ", pose.lower()).strip()


def _best(runs):
    """What a person wants to see first: what works now, else the newest finished run, else the newest."""
    for wanted in (("work",), ("queued",), ("accepted", "best"), ("open", "none")):
        for r in reversed(runs):
            if state(r) in wanted:
                return r


def gallery(character, lora):
    """The poses of the task and every other pose ever asked for with this character and LoRA, each with its runs."""
    poses = {key(p): p for p in (config.HERE / "poses.txt").read_text(encoding="utf-8").splitlines() if p.strip()}
    runs = {k: [] for k in poses}
    for r in _every("pose", character):
        if r["lora"] == lora:
            poses.setdefault(key(r["pose"]), r["pose"])
            runs.setdefault(key(r["pose"]), []).append(r)
    out = []
    for k, pose in poses.items():
        r = _best(runs[k])
        done = r and r.all("done")
        out.append({"pose": pose, "run": r and r["id"], "state": state(r) if r else "none", "image": done[-1]["image"] if done else None,
                    "runs": [{"id": x["id"], "created": x["created"], "state": state(x)} for x in runs[k]]})
    return out


def trainings(character):
    runs = _every("train", character)
    best = _best(runs)
    return {"run": best and best["id"], "runs": [{"id": r["id"], "created": r["created"], "state": state(r)} for r in runs]}
