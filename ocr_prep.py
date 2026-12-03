"""ocr_prep.py - clean a phone photo of a document before the vision read.
Pillow + numpy only. prep(bytes) -> (jpeg bytes, info dict). Never raises: on any problem returns the original bytes."""
import io
import numpy as np
from PIL import Image, ImageOps, ImageFilter

MAX_SIDE = 2000
MIN_SIDE = 1400


def _gray_small(im, w=360):
    g = im.convert("L")
    r = w / g.width
    return g.resize((w, max(1, int(g.height * r))))


def _skew_angle(g):
    """Angle (deg) that makes text rows sharpest: maximise variance of the row-ink profile."""
    a = np.asarray(g, dtype=np.float32)
    thr = np.percentile(a, 35)
    ink = (a < thr).astype(np.float32)
    best, ba = -1.0, 0.0
    im = Image.fromarray((ink * 255).astype("uint8"))
    for ang in np.arange(-12, 12.01, 0.5):
        r = np.asarray(im.rotate(ang, resample=Image.BILINEAR, fillcolor=0), dtype=np.float32)
        s = r.sum(axis=1)
        v = float(np.var(s))
        if v > best:
            best, ba = v, float(ang)
    return ba


def _crop_page(im):
    """Crop to the bright paper region (rows/cols whose mean brightness is high)."""
    g = np.asarray(_gray_small(im, 400), dtype=np.float32)
    h, w = g.shape
    thr = max(np.percentile(g, 60), 150)
    mask = g > thr
    cols = mask.mean(axis=0) > 0.45
    rows = mask.mean(axis=1) > 0.45
    if cols.sum() < w * 0.3 or rows.sum() < h * 0.3:
        return im, False
    xs = np.where(cols)[0]; ys = np.where(rows)[0]
    x0, x1, y0, y1 = xs[0], xs[-1], ys[0], ys[-1]
    if (x1 - x0) < w * 0.4 or (y1 - y0) < h * 0.4:
        return im, False
    sx, sy = im.width / w, im.height / h
    pad = 8
    box = (max(0, int((x0 - pad) * sx)), max(0, int((y0 - pad) * sy)),
           min(im.width, int((x1 + pad) * sx)), min(im.height, int((y1 + pad) * sy)))
    return im.crop(box), True


def prep(data):
    info = {"rotated": 0.0, "cropped": False, "scale": 1.0}
    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im).convert("RGB")
        ang = _skew_angle(_gray_small(im))
        if abs(ang) >= 0.5:
            im = im.rotate(ang, resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255))
            info["rotated"] = ang
        src = im
        im, cropped = _crop_page(im)
        if cropped and im.size[0] * im.size[1] < 0.55 * (src.size[0] * src.size[1]):
            im, cropped, info["crop_skipped"] = src, False, True   # a crop that eats more than the margins: keep the whole photo
        info["cropped"] = cropped
        s = max(im.size)
        if s < MIN_SIDE:
            k = MIN_SIDE / s; im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS); info["scale"] = k
        elif s > MAX_SIDE:
            k = MAX_SIDE / s; im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS); info["scale"] = k
        im = ImageOps.autocontrast(im, cutoff=1)
        im = im.filter(ImageFilter.UnsharpMask(radius=1.2, percent=80, threshold=3))
        out = io.BytesIO(); im.save(out, "JPEG", quality=92)
        return out.getvalue(), info
    except Exception as e:
        info["error"] = type(e).__name__
        return data, info
