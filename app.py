"""
MWMProductions - Bulk Photo Watermarking Web App
Flask + Jinja2 + Bootstrap 5 + Pillow

Run:
    pip install -r requirements.txt
    python app.py
Then open http://127.0.0.1:5000
"""
from functools import wraps
import io
import json
import os
import uuid
import zipfile
import time
import shutil

from pathlib import Path

import numpy as np
from flask import (
    Flask, render_template, request, redirect, url_for,
    session, send_from_directory, send_file, jsonify, abort
)
from PIL import Image
from werkzeug.utils import secure_filename

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_ROOT = BASE_DIR / "uploads"
UPLOAD_ROOT.mkdir(exist_ok=True)

ALLOWED_PHOTO_EXT = {"jpg", "jpeg", "png", "bmp", "tiff", "webp"}
ALLOWED_WATERMARK_EXT = {"png", "jpg", "jpeg", "webp"}

# Fields that make up a watermark/effect setting, shared by the global
# default and any per-photo override.
SETTINGS_FIELDS = ("x", "y", "size", "opacity", "vignette")

DEFAULT_SETTINGS = {
    "x": 50,        # percent, horizontal center of watermark relative to photo width
    "y": 90,        # percent, vertical center of watermark relative to photo height
    "size": 20,     # percent, watermark width relative to photo width
    "opacity": 100, # percent
    "vignette": 0,  # percent, 0 = off, 100 = strong edge darkening
}

MAX_CONTENT_LENGTH = 1024 * 1024 * 1024  # 1 GB total upload budget

# Map file extensions to the PIL format we will always save as. Using the
# extension (rather than trusting PIL's content-sniffed .format, which can be
# None or an unexpected value like "MPO" for some camera/Adobe JPEGs) keeps
# output format predictable and matches what the user uploaded.
EXT_FORMAT_MAP = {
    "jpg": "JPEG", "jpeg": "JPEG",
    "png": "PNG",
    "bmp": "BMP",
    "tiff": "TIFF", "tif": "TIFF",
    "webp": "WEBP",
}

# Formats that cannot store an alpha channel and must be flattened first.
NO_ALPHA_FORMATS = {"JPEG", "BMP"}

app = Flask(__name__)
app.secret_key = os.environ.get("MWM_SECRET_KEY", "dev-secret-key-change-me")
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH


# --------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------

# Change this to whatever password you want. Edit this line directly.
APP_PASSWORD = "malintanumba1"

# Log the user out after this many seconds of inactivity (default: 1 hour).
SESSION_TIMEOUT_SECONDS = 3600  # 1hr
# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
from datetime import timedelta
app.permanent_session_lifetime = timedelta(seconds=SESSION_TIMEOUT_SECONDS)

import threading

def _periodic_sweep():
    """Run _sweep_stale_uploads() every 10 minutes in the background."""
    while True:
        time.sleep(600)
        try:
            _sweep_stale_uploads()
        except Exception:
            pass  # never let the sweeper die

def start_sweeper():
    t = threading.Thread(target=_periodic_sweep, daemon=True)
    t.start()


# On startup, remove any session folders older than the timeout window.
def _sweep_stale_uploads():
    cutoff = time.time() - SESSION_TIMEOUT_SECONDS
    for d in UPLOAD_ROOT.iterdir():
        if not d.is_dir():
            continue
        try:
            if d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass

_sweep_stale_uploads()

def allowed_file(filename, allowed_ext):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_ext


def get_session_id(create=False):
    sid = session.get("session_id")
    if not sid and create:
        sid = uuid.uuid4().hex
        session["session_id"] = sid
    return sid


def session_dir(sid):
    return UPLOAD_ROOT / sid


def photos_dir(sid):
    return session_dir(sid) / "photos"


def settings_path(sid):
    return session_dir(sid) / "settings.json"


def watermark_path(sid):
    """Return the actual watermark file path stored for this session, or None."""
    d = session_dir(sid)
    for f in d.glob("watermark.*"):
        return f
    return None


def load_settings(sid):
    p = settings_path(sid)
    if not p.exists():
        return {"global": DEFAULT_SETTINGS.copy(), "photos": {}}
    with open(p, "r") as f:
        return json.load(f)


def save_settings(sid, data):
    with open(settings_path(sid), "w") as f:
        json.dump(data, f, indent=2)


def get_effective_settings(settings_data, filename):
    """Merge global defaults with any per-photo override."""
    eff = settings_data["global"].copy()
    override = settings_data.get("photos", {}).get(filename)
    if override:
        eff.update(override)
    return eff


def require_session():
    sid = get_session_id()
    if not sid or not session_dir(sid).exists():
        abort(400, "No active session. Please upload photos first.")
    return sid


def list_photos(sid):
    pdir = photos_dir(sid)
    if not pdir.exists():
        return []
    return sorted([f.name for f in pdir.iterdir() if f.is_file()])

def delete_session_dir(sid):
    """Recursively remove a session's upload folder. Safe to call if it doesn't exist."""
    if not sid:
        return
    d = session_dir(sid)
    # Guard against path traversal: only delete things that live under UPLOAD_ROOT.
    try:
        d_resolved = d.resolve()
        root_resolved = UPLOAD_ROOT.resolve()
        if root_resolved not in d_resolved.parents:
            return
    except OSError:
        return
    shutil.rmtree(d, ignore_errors=True)

# --------------------------------------------------------------------------
# Watermarking core (lossless on the base photo)
# --------------------------------------------------------------------------

def apply_vignette(img_rgba: Image.Image, amount: float) -> Image.Image:
    """
    Darken the edges of an RGBA image with a smooth radial falloff.
    Only the RGB channels are affected; alpha (transparency) is untouched.
    amount: 0-100 (0 = no effect, 100 = strong darkening at the corners).
    This runs on the base photo only, before the watermark is pasted on top,
    so the watermark itself is never darkened.
    """
    strength = max(0.0, min(100.0, amount)) / 100.0
    if strength <= 0:
        return img_rgba

    w, h = img_rgba.size
    arr = np.asarray(img_rgba).astype(np.float32)

    xs = np.linspace(-1.0, 1.0, w, dtype=np.float32)
    ys = np.linspace(-1.0, 1.0, h, dtype=np.float32)
    xx, yy = np.meshgrid(xs, ys)
    dist = np.sqrt(xx ** 2 + yy ** 2) / np.sqrt(2.0)   # 0 at center, 1 at corners
    dist = np.clip(dist, 0.0, 1.0)

    mask = 1.0 - strength * (dist ** 2)  # smooth quadratic falloff
    mask = np.clip(mask, 0.0, 1.0)

    arr[..., 0] *= mask
    arr[..., 1] *= mask
    arr[..., 2] *= mask
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def apply_watermark(photo_path: Path, wm_path: Path, settings: dict) -> Image.Image:
    """
    Composite the watermark onto the photo according to settings (all percentages).
    Returns a PIL Image in a mode appropriate for saving; original photo pixels
    outside the watermark region are left completely untouched (no recompression
    of the base image occurs until final save).
    """
    base = Image.open(photo_path)
    # Determine the format we will save as from the file extension first
    # (reliable and matches what the user uploaded); fall back to PIL's
    # content-sniffed format, then to JPEG.
    ext = photo_path.suffix.lower().lstrip(".")
    base_format = EXT_FORMAT_MAP.get(ext) or base.format or "JPEG"

    # Preserve EXIF / ICC if present
    exif = base.info.get("exif")
    icc = base.info.get("icc_profile")

    # Work in RGBA so watermark alpha blends cleanly; convert back on save.
    has_alpha = base.mode in ("RGBA", "LA") or "transparency" in base.info
    work = base.convert("RGBA")

    vignette_amt = float(settings.get("vignette", DEFAULT_SETTINGS["vignette"]))
    if vignette_amt > 0:
        work = apply_vignette(work, vignette_amt)

    wm = Image.open(wm_path).convert("RGBA")

    bw, bh = work.size
    scale_pct = max(1, min(200, float(settings.get("size", DEFAULT_SETTINGS["size"]))))
    target_w = max(1, int(bw * (scale_pct / 100.0)))
    wm_ratio = wm.height / wm.width
    target_h = max(1, int(target_w * wm_ratio))

    if (target_w, target_h) != wm.size:
        wm = wm.resize((target_w, target_h), Image.LANCZOS)

    opacity_pct = max(0, min(100, float(settings.get("opacity", DEFAULT_SETTINGS["opacity"]))))
    if opacity_pct < 100:
        alpha = wm.split()[3].point(lambda p: int(p * (opacity_pct / 100.0)))
        wm.putalpha(alpha)

    x_pct = max(0, min(100, float(settings.get("x", DEFAULT_SETTINGS["x"]))))
    y_pct = max(0, min(100, float(settings.get("y", DEFAULT_SETTINGS["y"]))))
    cx = bw * (x_pct / 100.0)
    cy = bh * (y_pct / 100.0)
    paste_x = int(cx - target_w / 2)
    paste_y = int(cy - target_h / 2)

    composited = work.copy()
    composited.alpha_composite(wm, dest=(paste_x, paste_y))

    # Formats without alpha-channel support must be flattened onto an opaque
    # background before saving. Done unconditionally (not just when the
    # source had no alpha) so this is bulletproof regardless of how the
    # source image's transparency was detected.
    if base_format in NO_ALPHA_FORMATS:
        flattened = Image.new("RGB", composited.size, (255, 255, 255))
        flattened.paste(composited, mask=composited.split()[3])
        composited = flattened

    composited.format = base_format
    if exif:
        composited.info["exif"] = exif
    if icc:
        composited.info["icc_profile"] = icc

    return composited


def save_lossless(img: Image.Image, out_path: Path, fmt: str):
    fmt = (fmt or "JPEG").upper()
    if fmt == "JPG":
        fmt = "JPEG"
    save_kwargs = {}
    if "exif" in img.info:
        save_kwargs["exif"] = img.info["exif"]
    if "icc_profile" in img.info:
        save_kwargs["icc_profile"] = img.info["icc_profile"]

    if fmt == "JPEG":
        # Belt-and-braces: guarantee a JPEG-safe mode no matter what came in.
        if img.mode in ("RGBA", "LA"):
            flattened = Image.new("RGB", img.size, (255, 255, 255))
            alpha_index = 3 if img.mode == "RGBA" else 1
            flattened.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[alpha_index])
            img = flattened
        elif img.mode == "P":
            img = img.convert("RGB")
        elif img.mode not in ("RGB", "L", "CMYK"):
            img = img.convert("RGB")
        save_kwargs.update(quality=100, subsampling=0, optimize=True)
        img.save(out_path, format="JPEG", **save_kwargs)
    elif fmt == "PNG":
        save_kwargs.update(compress_level=1)  # lossless regardless of level
        img.save(out_path, format="PNG", **save_kwargs)
    elif fmt == "WEBP":
        save_kwargs.update(quality=100, lossless=True)
        img.save(out_path, format="WEBP", **save_kwargs)
    elif fmt in ("TIFF", "TIF"):
        save_kwargs.update(compression="tiff_lzw")
        img.save(out_path, format="TIFF", **save_kwargs)
    elif fmt == "BMP":
        if img.mode in ("RGBA", "LA"):
            flattened = Image.new("RGB", img.size, (255, 255, 255))
            alpha_index = 3 if img.mode == "RGBA" else 1
            flattened.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[alpha_index])
            img = flattened
        elif img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.save(out_path, format="BMP")
    else:
        img.save(out_path, format=fmt, **save_kwargs)


# --------------------------------------------------------------------------
# Auth helpers
# --------------------------------------------------------------------------

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("logged_in"):
            return redirect(url_for("login", next=request.path))

        now = time.time()
        last = session.get("last_active", now)

        if now - last > SESSION_TIMEOUT_SECONDS:
            # Timed out — wipe auth and delete any uploaded files.
            delete_session_dir(session.get("session_id"))
            session.clear()
            return redirect(url_for("login", timed_out=1, next=request.path))

        # Refresh the activity timestamp on every authenticated request.
        session["last_active"] = now
        session.permanent = True
        return view(*args, **kwargs)
    return wrapped

# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
@login_required
def index():
    # Landing on the index page means the previous batch is done.
    delete_session_dir(session.get("session_id"))
    session.pop("session_id", None)
    return render_template("index.html")


@app.route("/upload", methods=["POST"])
@login_required
def upload():

    photos = request.files.getlist("photos")
    watermark = request.files.get("watermark")

    if not photos or all(f.filename == "" for f in photos):
        return render_template("index.html", error="Please choose at least one photo to upload.")
    if not watermark or watermark.filename == "":
        return render_template("index.html", error="Please choose a watermark image.")
    if not allowed_file(watermark.filename, ALLOWED_WATERMARK_EXT):
        return render_template("index.html", error="Watermark must be PNG, JPG, or WEBP (PNG with transparency recommended).")

    # Remove the previous session's uploads (if any) before starting fresh.
    delete_session_dir(session.get("session_id"))

    sid = uuid.uuid4().hex
    logged_in = session.get("logged_in", False)
    session.clear()
    session["logged_in"] = logged_in
    session["session_id"] = sid

    pdir = photos_dir(sid)
    pdir.mkdir(parents=True, exist_ok=True)

    saved_any = False
    for f in photos:
        if f and f.filename and allowed_file(f.filename, ALLOWED_PHOTO_EXT):
            fname = secure_filename(f.filename)
            # avoid collisions
            target = pdir / fname
            stem, ext = os.path.splitext(fname)
            i = 1
            while target.exists():
                target = pdir / f"{stem}_{i}{ext}"
                i += 1
            f.save(target)
            saved_any = True

    if not saved_any:
        return render_template("index.html", error="No valid photo files were uploaded (allowed: jpg, jpeg, png, bmp, tiff, webp).")

    wm_ext = watermark.filename.rsplit(".", 1)[1].lower()
    watermark.save(session_dir(sid) / f"watermark.{wm_ext}")

    save_settings(sid, {"global": DEFAULT_SETTINGS.copy(), "photos": {}})

    return redirect(url_for("editor"))


@app.route("/editor")
@login_required
def editor():
    sid = require_session()
    photos = list_photos(sid)
    if not photos:
        return redirect(url_for("index"))
    settings_data = load_settings(sid)
    wm = watermark_path(sid)
    return render_template(
        "editor.html",
        photos=photos,
        settings_json=json.dumps(settings_data),
        watermark_url=url_for("serve_watermark"),
        default_settings=DEFAULT_SETTINGS,
    )


@app.route("/uploads/photo/<path:filename>")
@login_required
def serve_photo(filename):
    sid = require_session()
    return send_from_directory(photos_dir(sid), filename)


@app.route("/uploads/watermark")
@login_required
def serve_watermark():
    sid = require_session()
    wm = watermark_path(sid)
    if not wm:
        abort(404)
    return send_from_directory(session_dir(sid), wm.name)


@app.route("/api/settings", methods=["GET"])
@login_required
def api_get_settings():
    sid = require_session()
    return jsonify(load_settings(sid))


@app.route("/api/settings/global", methods=["POST"])
@login_required
def api_update_global():
    sid = require_session()
    data = request.get_json(force=True)
    settings_data = load_settings(sid)
    for k in SETTINGS_FIELDS:
        if k in data:
            settings_data["global"][k] = data[k]
    apply_to_all = bool(data.get("apply_to_all", False))
    if apply_to_all:
        settings_data["photos"] = {}
    save_settings(sid, settings_data)
    return jsonify({"ok": True, "settings": settings_data})


@app.route("/api/settings/photo/<path:filename>", methods=["POST"])
@login_required
def api_update_photo(filename):
    sid = require_session()
    if filename not in list_photos(sid):
        abort(404)
    data = request.get_json(force=True)
    settings_data = load_settings(sid)

    if data.get("reset"):
        settings_data.get("photos", {}).pop(filename, None)
    else:
        override = settings_data.setdefault("photos", {}).setdefault(filename, {})
        for k in SETTINGS_FIELDS:
            if k in data:
                override[k] = data[k]

    save_settings(sid, settings_data)
    return jsonify({"ok": True, "effective": get_effective_settings(settings_data, filename)})


@app.route("/export", methods=["POST"])
@login_required
def export():
    sid = require_session()
    wm = watermark_path(sid)
    if not wm:
        abort(400, "Missing watermark file.")
    settings_data = load_settings(sid)
    photos = list_photos(sid)
    if not photos:
        abort(400, "No photos to export.")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname in photos:
            photo_path = photos_dir(sid) / fname
            eff = get_effective_settings(settings_data, fname)
            result_img = apply_watermark(photo_path, wm, eff)

            out_io = io.BytesIO()
            fmt = result_img.format or "JPEG"
            save_lossless(result_img, out_io, fmt)
            out_io.seek(0)

            stem, ext = os.path.splitext(fname)
            zf.writestr(f"watermarked_{stem}{ext}", out_io.read())

    buf.seek(0)
    return send_file(
        buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name="MWMProductions_export.zip",
    )


@app.route("/preview-export/<path:filename>")
@login_required
def preview_export(filename):
    """Download a single watermarked photo at full quality (used for quick single-photo check)."""
    sid = require_session()
    wm = watermark_path(sid)
    if filename not in list_photos(sid) or not wm:
        abort(404)
    settings_data = load_settings(sid)
    eff = get_effective_settings(settings_data, filename)
    photo_path = photos_dir(sid) / filename
    result_img = apply_watermark(photo_path, wm, eff)

    out_io = io.BytesIO()
    fmt = result_img.format or "JPEG"
    save_lossless(result_img, out_io, fmt)
    out_io.seek(0)
    stem, ext = os.path.splitext(filename)
    return send_file(out_io, mimetype=f"image/{fmt.lower()}", as_attachment=True,
                      download_name=f"watermarked_{stem}{ext}")


@app.route("/reset")
@login_required
def reset():
    delete_session_dir(session.get("session_id"))
    logged_in = session.get("logged_in", False)
    session.clear()
    session["logged_in"] = logged_in
    return redirect(url_for("index"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("logged_in"):
        return redirect(url_for("index"))

    error = None
    if request.method == "POST":
        password = request.form.get("password", "")
        if password == APP_PASSWORD:
            session.clear()
            session["logged_in"] = True
            session["last_active"] = time.time()
            session.permanent = True
            next_url = request.args.get("next") or request.form.get("next") or url_for("index")
            # Safety: only allow relative redirects
            if not next_url.startswith("/"):
                next_url = url_for("index")
            return redirect(next_url)
        error = "Incorrect password."

    return render_template(
        "login.html",
        error=error,
        next=request.args.get("next", ""),
        timed_out=request.args.get("timed_out") == "1",
    )


@app.route("/logout")
def logout():
    sid = session.get("session_id")
    delete_session_dir(sid)
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
