"""What each card of the flowchart does. A step gets the run and the number of the composition it works on and returns what the
card shows.

Two rules run through the prompts:
- the first model draws the whole scene from words alone and never sees an art; the likeness and the style come from the LoRA;
- an image model never hears of an earlier attempt: a retry gets a few more sentences about how the picture must look.
"""
import random
import re
import time

from PIL import Image

import characters
import config
import fal
import tone

# ---- 1. prompts ----------------------------------------------------------------------------
_TEXT = {"type": "string"}
PLAN = {"type": "object", "properties": {
    "implied_uk": {"type": "string", "description": "Ukrainian, one sentence, settled before everything else: what the description implies about the weather, the time of day, "
     "the season, the place and the things around, though it does not say so"},
    "shape": {"type": "string", "enum": ["portrait", "landscape", "square"]},
    "outfit": {"type": "string", "description": "every garment with its colour, in English"},
    "outfit_uk": {"type": "string", "description": "the same in Ukrainian, 3-8 words"},
    "place_uk": {"type": "string", "description": "the place in Ukrainian, 2-6 words"},
    "staging_uk": {"type": "string", "description": "Ukrainian, one or two sentences: the camera view and what makes the pose beautiful"},
    "hands_in_view": {"type": "boolean", "description": "true when at least one hand can be seen in this picture"},
    "composition_prompt": _TEXT, "klein_prompt": _TEXT}}

PLAN_RULES = """You plan ONE picture of a known character. Two image models work from your texts:
  A. the first draws the whole composition from composition_prompt;
  B. the second gets that composition and, by klein_prompt, gives the woman in it the character's own face and style.
First settle the staging, then write A, then derive B from it: the same expression, the same direction of her eyes, the same
place of each hand.

- implied_uk: people leave out what goes without saying. Ask why she does this, and what must be true around her for it to make
  sense; the whole picture then agrees with the answer. Someone under an umbrella walks in the rain: falling drops, a grey
  sky, wet ground with puddles and reflections, drops running off the umbrella. Someone warming their hands by a fire is there on a cold evening; someone
  with a suitcase is at a station or on the way to one. Take the most usual reason, unless the description says otherwise. When
  it implies nothing special, say so and choose freely. Write all of it into A: the weather, the light, the ground, the
  traces on things around her. She herself stays dry and neat where she is sheltered.
- shape: "portrait" for a standing or sitting figure, "landscape" for lying or wide compositions, "square" for close-ups.
- outfit: pick ONE outfit from the wardrobe that suits the pose. She wears what her arts show and nothing else: no invented
  jeans, shorts or skirts. An outfit of which the wardrobe knows only the top is for framings that end at the waist; when
  hips or legs are in the picture take a complete one, with its shoes. Only when the description names a garment the
  wardrobe lacks, add that garment and keep the chosen outfit under it.
- The picture is for a general audience, and the middle of it is her face and what she does. With raised knees, spread
  legs, a bent body or a low camera pick the angle or the framing that keeps it decent and say how the skirt covers her
  thighs.
- staging_uk: the description says WHAT she does; you decide how to make it beautiful, as a good illustrator stages a key
  visual. Settle this first and tell it in Ukrainian, one or two sentences. Then write it into the texts:
  * camera: a three-quarter view, her body turned 30-45 degrees away from the camera and her face turned back to it. A flat,
    symmetrical front view is the dullest choice; take it only when the description asks for it or the action needs it;
  * one flowing line from the head through the spine to the feet: a long neck, an upright or gently arched back, shoulders
    and hips tilted in opposite directions, the weight on one side;
  * the two sides differ: one leg bent and the other stretched out long, knees turned the same way, toes pointed softly; one
    hand busy and the other at ease - as far as the description leaves the limb free;
  * graceful hands: loose wrists, long fingers lying softly side by side;
  * a clear outline: air between the arms and the waist, hair and skirt falling or flying in soft curves that follow the pose.
  Elegant and natural, never provocative. The description comes first: beauty never changes the action. Left and right of
  a body part are the character's own; a direction she faces or moves in is a side of the picture as the viewer sees it.
- composition_prompt (A): 120-200 words of plain sentences. The model has never seen her, so it knows only what you
  write: call her "a young woman" and never use the word "{trigger}" here. In this order:
  1) the camera view, named first and plainly ("High-angle view: the camera is above and in front of her and looks down at
     her."), and the framing: her whole head is inside the picture with space above it, and so is every hand and object the
     pose is about;
  2) her looks in plain words from the character description below: hair, eyes, freckles, figure, small accessories;
  3) the pose, limb by limb: where each hand is and what its fingers do, where the head is turned, which leg carries the
     weight, how the torso is tilted. Her body moves as a real person's does;
  4) her face: where both eyes look, what the eyelids, the eyebrows and the mouth do - a lively expression that fits what
     she is doing;
  5) every garment with its colour;
  6) a real place that fits the pose and everything in implied_uk, softly blurred, in rich middle tones; the light is the one such weather
     and hour have, and warm when nothing speaks against it; never an empty or white place,
     with nothing behind her that could be taken for a part of the pose.
  The pose must be natural first: whatever she looks at or works on (a phone, a book, a mirror) faces HER, not the camera.
  When the description is about what her fingers do there, bring the camera to it instead of turning the object: from high
  above, close, waist-up, the object low in front of her waist and lying almost flat, so that the camera looks down on its
  upper side and on the fingers. Otherwise the object may well show the camera its back, and then say so.
  A pose of the whole body needs the whole body in the frame. Keep the hands and what they hold large.
- klein_prompt (B): 35-70 words. Begin with "Replace the woman in the first image with {trigger}:" and go on, in the words of A,
  with her face only: hair, eyes, freckles, the expression and where both eyes look. Then one sentence on what her hands do.
  Nothing about the place, the camera or the clothes: they stay as they are in the composition.
- These rules say "she" and "woman" for short. The character is a {noun}: use the words that fit, in both texts.
- A and B say only what the picture shows, never what must not be there. Never mention the drawing style, the medium or the
  quality: one description of the style is added to both later."""

# Said to both image models from the first attempt on, but only when hands are in view: named without need, they get drawn.
HANDS = "Every hand in view is a well-drawn human hand with exactly five separate fingers: four fingers and one thumb."
# Klein hears only of the face: told the whole scene again, it redraws everything, with a blurred place and heavy lines.
# The model redraws the picture from scratch and has no strength setting, so the framing has to be asked for in words.
KEEP = ("The framing is the same as in the first image: the same camera distance and crop, the figure has the same size and stands in the same "
        "place, and every part of the body and clothes that is visible there is visible here. "
        "Everything else stays exactly as in the first image: the pose, the hands, the clothes, the objects, the light and the background "
        "with all its details.")
FRAME = {"portrait": "Vertical image, aspect ratio 2:3.", "landscape": "Horizontal image, aspect ratio 3:2.",
         "square": "Square image, aspect ratio 1:1."}


def plan(run, at, note):
    card = characters.card(run["character"])
    noun = card.get("noun", "woman")
    wardrobe = "\n".join(f"- {o['description']}" for o in card["outfits"])
    p, usd = fal.ask(config.TEXT_MODEL, f"{PLAN_RULES.replace('{trigger}', card['trigger']).replace('{noun}', noun)}\n\nCharacter: {card['summary']}\n"
                     f"Wardrobe:\n{wardrobe}\n\nPose description: {run['pose']}", PLAN, note, usd=0.06)
    hands = f" {HANDS}" if p["hands_in_view"] else ""
    her = p["klein_prompt"].strip()
    if card["trigger"] not in her:  # without the word the LoRA does not know whom to draw
        her = f"Replace the {noun} in the first image with {card['trigger']}. {her}"
    # The planner retells the looks and drops the proportions on the way, so the figure goes into both prompts word for word.
    figure = f" {card['figure']}" if card.get("figure") else ""
    p["klein_prompt"] = f"{her}{figure} The character is drawn with {card['line']}. {KEEP}{hands}"
    p["composition_prompt"] = f"{card['drawing']}{figure} {p['composition_prompt'].strip()}{hands} One person only, no text, no border. {FRAME[p['shape']]}"
    return {"plan": p, "usd": usd}


# ---- 2. composition --------------------------------------------------------------------------
def comp(run, at, note):
    p = run.plan()
    extra = run.get("check", comp=at["comp"] - 1)["extra"] if at["comp"] > 1 else ""
    prompt = f"{p['composition_prompt']} {extra}".strip()
    im, usd = fal.picture(config.COMPOSER, {"prompt": prompt, "resolution": "1K", "aspect_ratio": config.RATIO[p["shape"]]}, 0.055, note)
    return {"image": run.save(im, f"comp_{at['comp']}.png"), "size": im.size, "prompt": prompt, "extra": extra, "usd": usd}


# ---- 3. the only check -------------------------------------------------------------------------
# It compares the picture with the words of the person, not with the longer prompt made of them, and asks one question.
# The arms are counted first, one by one: asked only for a verdict, the model once passed a picture with three of them.
CHECK = {"type": "object", "properties": {
    "hands": {"type": "array", "description": "every hand and every forearm or sleeve in the picture, from left to right", "items": {"type": "object", "properties": {
        "where": {"type": "string", "description": "place in the picture and what it does"},
        "covering": {"type": "string", "description": "bare skin, or the sleeve on this arm and its colour"},
        "leads_to": {"type": "string", "description": "follow the arm from this hand: elbow, upper arm, which shoulder it ends at, or where it vanishes"}}}},
    "elbows": {"type": "array", "items": {"type": "string"}, "description": "every bent or straight elbow, one entry for each: bare or inside a sleeve, its place in the picture "
     "(left, right, top...) and the hand it belongs to; a sleeve that bends and has a hand at its end has an elbow"},
    "arms": {"type": "integer", "description": "how many separate arms this makes; an arm that ends at no free shoulder counts too"},
    "legs": {"type": "integer", "description": "how many separate legs are in view"},
    "anomalies": {"type": "array", "items": {"type": "string"}, "description": "anything a real body or object cannot have, plain to see: an extra, missing, broken or detached limb, hand, finger or head, a melted face, an object passing through a body; empty when there is nothing"},
    "why_uk": {"type": "string", "description": "Ukrainian, one short sentence: what decided"},
    "good": {"type": "boolean"},
    "score": {"type": "integer", "description": "1-10: how good the picture is as a whole"},
    "extra_prompt": {"type": "string", "description": "English, 1-2 sentences; empty when good"}}}
CHECK_RULES = """A person asked for a picture of a character in these words:
"{pose}"
An image model drew it. First fill in hands, arms and legs from what is really drawn, not from what a body should have: follow every hand back
to its shoulder. Cloth does not end an arm: a bare upper arm that goes into a sleeve or behind a garment and the hand that comes out at its other end
on the same side are ONE arm, as when a sweater is being pulled off. This holds only when the two meet: shoulder, one elbow and wrist make one unbroken line. A sleeve with its own bend and hand in
another place than the bare arm is a separate arm, even if no shoulder is seen for it. So list the elbows: as many elbows, as many arms. A person has two arms and two legs; a third one is a plain failure.
Then look at the picture the way this person will: does the character do what the words say, and is it a good picture as a whole?
Then good = true. The words are short on purpose: the view, the clothes, the place and every detail they do not mention were free to
choose and never count against the picture. How far something is done is free too: "partly covered" is true when any part is covered, hair and
forehead included, and an action may be shown at any moment of it. Do not look for small flaws.

good = false only for a plain failure that anyone sees at first glance: the character does something else; an extra, missing or broken limb,
hand or finger; a distorted face; a second person; the head cut off; the main object is impossible (a chair with two
backrests); underwear is shown. When in doubt, good = true.

extra_prompt, only when good = false: it is added to the prompt of an image model that has not seen this picture and does not know
about it. Say how the new picture must look, positively and concretely ("The chair has one backrest, right in front of her.").
Never mention a problem, a picture or an attempt, and never name the thing that must not appear."""
_TELLS = re.compile(r"\b(previous|earlier|last time|this time|again|instead|fix\w*|correct(?:ed|ion)|mistake\w*|error\w*|wrong\w*|avoid\w*|"
                    r"redraw\w*|attempt\w*|reject\w*|not|no longer|never|without|don't|doesn't|isn't|aren't|no)\b", re.I)


def clean(extra):
    """Sentences that speak of the failure do not reach the image model."""
    return " ".join(s for s in re.split(r"(?<=[.!?])\s+", extra.strip()) if s and not _TELLS.search(s))


def check(run, at, note):
    a, usd = fal.ask(config.CHECK_MODEL, CHECK_RULES.replace("{pose}", run["pose"]), CHECK, note, usd=0.02,
                     images=[("THE PICTURE:", run.file(run.get("comp", **at)["image"]))])
    good = a["good"] and max(a["arms"], len(a["elbows"])) <= 2 and a["legs"] <= 2
    return {"good": good, "score": a["score"] if good else min(a["score"], 4), "text": a["why_uk"], "extra": "" if good else clean(a["extra_prompt"]),
            "arms": a["arms"], "elbows": a["elbows"], "legs": a["legs"], "anomalies": a["anomalies"], "usd": usd}


def chosen(run):
    """The composition that goes on: a good one, else the one with the higher score. Returns its check."""
    return max(run.all("check"), key=lambda t: (t["good"], t["score"], t["at"]["comp"]))


# ---- 4. the picture -------------------------------------------------------------------------------------
NEGATIVE = ("extra fingers, missing fingers, fused fingers, deformed hands, extra limbs, "
            "oversized head, chibi, two people, second figure, text, speech bubble, watermark, signature, border, photo, 3D render, "
            "thick black outlines, heavy ink lines, bold contour around the figure")


def klein(run, at, note):
    p, c = run.plan(), chosen(run)["at"]["comp"]
    w, h = config.SIZES[p["shape"]]
    link = fal.lora_link(characters.lora_file(run["character"], run["lora"]), f"{run['character']}_{run['lora']}")
    ref, usd, blanks = fal.data_uri(run.file(run.get("comp", comp=c)["image"])), 0, 0
    while True:
        seed = random.randrange(1, 2 ** 31)
        try:
            im, cost = fal.picture(config.PAINTER, {
                "prompt": p["klein_prompt"], "negative_prompt": NEGATIVE, "image_urls": [ref], "image_size": {"width": w, "height": h}, "seed": seed,
                "loras": [{"path": link, "scale": config.LORA_SCALE}], "enable_prompt_expansion": False}, 0.14, f"{note} {seed}")
            return {"image": run.save(im, "klein.png"), "size": im.size, "seed": seed, "prompt": p["klein_prompt"], "of": c, "usd": usd + cost, "blanks": blanks}
        except fal.Blank:  # fal's safety filter now and then empties a harmless picture: the same request with another seed
            usd, blanks = usd + 0.14, blanks + 1
            if blanks == 3:
                raise RuntimeError("фільтр безпеки fal тричі повернув порожню картинку")


# ---- 5. colour -----------------------------------------------------------------------------------------------
def tones(run, at, note):
    name, want = run.get("klein")["image"], characters.colours(run["character"])
    im = Image.open(run.file(name))
    pale, colour = tone.pale(im, want)
    skin = f" Насиченість шкіри {100 * colour:.0f} % від артів." if colour else ""
    if not pale or not config.TONE:
        return {"image": name, "size": im.size, "usd": 0, "changed": False, "text": f"{'Бліда, але tone mapping вимкнено' if pale else 'Не бліда, залишено без змін'}.{skin}"}
    im, did = tone.apply(im, want, config.TONE)
    dark = round(-100 * sum(did["lightness"]) / len(did["lightness"]), 1) + 0.0  # no "-0"
    return {"image": run.save(im, "final.png"), "size": im.size, "usd": 0, "changed": True,
            "text": re.sub(r"(?<=\d)\.(?=\d)", ",", f"Бліда, виправлено.{skin} Світло: {'темніше' if dark >= 0 else 'світліше'} в середньому на {abs(dark):g} %. Колір шкіри: ×{did['weak_colour_gain']:g}")}


# ---- delivery ------------------------------------------------------------------------------------------------
def done(run, at, note):
    """A picture over a composition that has not passed the check is kept too, but apart and under another name."""
    good, image = chosen(run)["good"], run.get("tone")["image"]
    folder = config.DATA / ("out" if good else "not_accepted")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{run['id']}_{'ok' if good else 'not_accepted'}.png"
    path.write_bytes(run.file(image).read_bytes())
    return {"accepted": good, "image": image, "file": f"{folder.name}/{path.name}"}


DO = {"plan": plan, "comp": comp, "check": check, "klein": klein, "tone": tones, "done": done}
