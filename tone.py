"""Tone mapping: a pale picture gets the light and colour of the character's own arts; any other stays untouched.

A pale picture has highlights near pure white, weak skin colour, while its hair is already right. So this
is no plain saturation slider. In OKLab, where lightness and colour are separate:
1. one smooth rising curve for lightness pulls the picture's percentiles part of the way to those of the arts, but never
   makes the skin darker than it is there (a bright background must not give her a tan);
2. weak colours (skin, background) are strengthened until the skin is as rich as in the arts; strong ones (hair) and
   near-whites (a white dress) hardly change;
3. the hue never changes, and a colour the screen cannot show is made weaker instead of being clipped.
The targets are measured from the folder of arts, so a new character needs no tuning."""
import numpy as np
from PIL import Image
from scipy.interpolate import PchipInterpolator

KNOTS = [2, 25, 50, 75, 98]
MAX_DARKER, MAX_LIGHTER = 0.08, 0.0   # a limit on how far the curve may move any tone
MAX_GAIN = 1.35                       # of the skin's colour
PALE_COLOUR, PALE_LIGHT = 0.93, 0.03  # pale: the skin has less than 93 % of the arts' colour, or is this much lighter
STRONG = 0.17                         # chroma at which a colour counts as strong already (hair is 0.16)

_M1 = np.array([[.4122214708, .5363325363, .0514459929], [.2119034982, .6806995451, .1073969566], [.0883024619, .2817188376, .6299787005]], np.float32)
_M2 = np.array([[.2104542553, .7936177850, -.0040720468], [1.9779984951, -2.4285922050, .4505937099], [.0259040371, .7827717662, -.8086757660]], np.float32)
_I1, _I2 = np.linalg.inv(_M1).astype(np.float32), np.linalg.inv(_M2).astype(np.float32)


def _to_lab(rgb8):
    a = rgb8.astype(np.float32) / 255
    a = np.where(a <= .04045, a / 12.92, ((a + .055) / 1.055) ** 2.4)
    return np.cbrt(a @ _M1.T) @ _M2.T


def _to_linear(L, a, b):
    return ((np.stack([L, a, b], -1) @ _I2.T) ** 3) @ _I1.T


def measure(image, side=700):
    """Lightness percentiles and the colour strength of the skin, from a small copy."""
    im = image.convert("RGB")
    im.thumbnail((side, side), Image.LANCZOS)
    o = _to_lab(np.asarray(im))
    L, C, h = o[..., 0], np.hypot(o[..., 1], o[..., 2]), np.degrees(np.arctan2(o[..., 2], o[..., 1])) % 360
    skin = (h > 25) & (h < 85) & (L > .68) & (C > .03) & (C < .12)
    return {"L": [float(x) for x in np.percentile(L, KNOTS)], "skin": [float(L[skin].mean()), float(C[skin].mean())] if skin.mean() > .02 else None}


def target(files):
    """The average of the arts."""
    m = [measure(Image.open(p)) for p in files]
    skin = [x["skin"] for x in m if x["skin"]]
    return {"L": np.mean([x["L"] for x in m], 0).round(4).tolist(), "skin": np.mean(skin, 0).round(4).tolist() if skin else None}


def pale(image, want):
    """A quick look at a small copy: (is it pale, the skin's colour compared with the arts). No skin in view: not pale."""
    have = measure(image)["skin"]
    if not have or not want["skin"]:
        return False, None
    colour = have[1] / want["skin"][1]
    return bool(colour < PALE_COLOUR or have[0] - want["skin"][0] > PALE_LIGHT), round(float(colour), 2)


def _curve(have, want, strength, darker):
    move = np.clip((np.array(want) - np.array(have)) * strength, -darker, MAX_LIGHTER)
    move[-1] = np.clip((want[-1] - have[-1]) * strength, -MAX_DARKER, MAX_LIGHTER)  # blown highlights are no skin
    move[0] = 0.0  # the dark outlines stay as they are
    x, y = [0.0], [0.0]
    for a, d in zip(have, move):
        if a > x[-1] + .02:
            x.append(a), y.append(max(a + d, y[-1] + .3 * (a - x[-2])))  # never flatter than 0.3: no details are lost
    if x[-1] < .995:
        x.append(1.0), y.append(max(1.0 + move[-1], y[-1] + .3 * (1 - x[-2])))
    return PchipInterpolator(x, np.minimum(y, 1.0), extrapolate=True)


def apply(image, want, strength=0.6, rows=512):
    """Returns (picture, what was done). strength: 0 = untouched, 1 = as close to the arts as the limits allow."""
    im = image.convert("RGB")
    have = measure(im)
    k, darker = 0.0, MAX_DARKER
    if have["skin"] and want["skin"]:
        darker = float(np.clip(have["skin"][0] - want["skin"][0], 0.01, MAX_DARKER))
        gain = 1 + (np.clip(want["skin"][1] / have["skin"][1], 1, MAX_GAIN) - 1) * min(1.0, strength / 0.6)
        k = (gain - 1) / (1 - have["skin"][1] / STRONG)
    curve = _curve(have["L"], want["L"], strength, darker)
    src, out = np.asarray(im), np.empty((im.height, im.width, 3), np.uint8)
    noise = np.random.default_rng(0)
    for y in range(0, im.height, rows):  # in strips: a 4K picture in floats does not need to fit in memory at once
        o = _to_lab(src[y:y + rows])
        L, a, b = curve(o[..., 0]).astype(np.float32), o[..., 1], o[..., 2]
        C = np.hypot(a, b)
        g = 1 + k * np.clip(1 - C / STRONG, 0, 1) * np.clip((C - .008) / .03, 0, 1)
        a, b = a * g, b * g
        rgb = _to_linear(L, a, b)
        bad = ((rgb < -1e-4) | (rgb > 1.0001)).any(-1)
        if bad.any():
            l, p, q = L[bad], a[bad], b[bad]
            lo, hi = np.zeros_like(l), np.ones_like(l)
            for _ in range(10):
                mid = (lo + hi) / 2
                c = _to_linear(l, p * mid, q * mid)
                good = ((c >= -1e-4) & (c <= 1.0001)).all(-1)
                lo, hi = np.where(good, mid, lo), np.where(good, hi, mid)
            rgb[bad] = _to_linear(l, p * lo, q * lo)
        rgb = np.clip(rgb, 0, 1)
        rgb = np.where(rgb <= .0031308, rgb * 12.92, 1.055 * rgb ** (1 / 2.4) - .055)
        rgb = rgb * 255 + noise.random(rgb.shape, np.float32) - .5  # a grain below one step hides bands in smooth skies
        out[y:y + rows] = np.clip(np.rint(rgb), 0, 255)
    done = {"lightness": [round(float(curve(x)) - x, 3) for x in have["L"]], "weak_colour_gain": round(1 + k, 2)}
    return Image.fromarray(out), done
