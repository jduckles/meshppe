"""Placeholder map tiles so the demo works offline. Contours and hill shading from a made-up surface.
These are NOT NZ Topo50; they only stand in until a LINZ key is set."""
import io
import math
import numpy as np
from PIL import Image, ImageDraw

_cache = {}


def tile_png(z, x, y):
    k = (z, x, y)
    if k in _cache:
        return _cache[k]
    n = 2 ** z
    px = (x + np.arange(256) / 256.0) / n          # world coordinates 0..1, same at every zoom
    py = (y + np.arange(256) / 256.0) / n
    U, V = np.meshgrid(px * 2 * math.pi * 900, py * 2 * math.pi * 900)
    h = np.sin(U * 1.0 + np.sin(V * 0.7)) + np.sin(V * 1.3 + 1.7) + 0.6 * np.sin(U * 2.3 - V * 1.9) + 0.35 * np.sin(U * 5.1 + V * 4.3)
    gy, gx = np.gradient(h)
    shade = np.clip(0.5 + 0.35 * (gx - gy) * 6, 0, 1)
    base = np.array([233, 238, 215], float)
    hi = np.array([205, 190, 150], float)
    t = np.clip((h + 2.5) / 5.0, 0, 1)[..., None]
    img = base * (1 - t) + hi * t
    img *= (0.88 + 0.2 * shade)[..., None]
    contour = np.abs(((h * 3) % 1.0) - 0.5) > 0.47
    img[contour] = img[contour] * 0.72
    im = Image.fromarray(np.clip(img, 0, 255).astype("uint8"))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 255, 255], outline=(190, 180, 165))
    d.text((6, 4), "placeholder %d/%d/%d" % (z, x, y), fill=(110, 100, 90))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    if len(_cache) > 400:
        _cache.clear()
    _cache[k] = buf.getvalue()
    return _cache[k]
