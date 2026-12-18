# MWMProductions — Bulk Photo Watermark Automation

A Flask + Jinja2 + Bootstrap 5 web app for watermarking photos in bulk, with a
drag-to-position / drag-to-resize live editor and lossless export.

## Features

- **Bulk photo upload** — select any number of photos at once (JPG, PNG, BMP, TIFF, WEBP).
- **Watermark upload** — upload a logo/watermark image (PNG with transparency recommended).
- **Automatic default placement** — new photos start with the watermark at bottom-center.
- **Global adjustment** — drag/resize/slide the watermark on any photo, then click
  "Apply to all photos" to push that size/position/opacity to every photo at once.
- **Per-photo adjustment** — select any individual photo and drag/resize its watermark
  independently; a "Custom" badge marks photos with an override, and they can be
  reset back to the global default at any time.
- **Bulk export** — one click zips up every photo with the watermark composited in,
  at the **original resolution and quality** (JPEG saved at quality=100/no chroma
  subsampling, PNG saved lossless, WEBP saved lossless, TIFF via LZW). The base
  photo pixels are never resampled — only the watermark overlay is resized.
- **Vignette adjustment** — an optional edge-darkening effect (0–100%) with a
  smooth radial falloff, adjustable globally or per photo just like the watermark
  itself. It's applied to the base photo only — the watermark is always pasted on
  top afterward, so it's never darkened by the vignette.

## Setup

```bash
cd mwm_productions
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Then open **http://127.0.0.1:5000** in your browser.

## How it works

1. On the home page, upload your bulk photos and one watermark image. This creates
   a private session (stored under `uploads/<session_id>/`) with sensible defaults
   (watermark centered horizontally, near the bottom, at 20% of photo width).
2. In the editor:
   - The left panel lists every uploaded photo as a thumbnail — click one to load it
     into the preview.
   - The center preview shows the actual photo with the watermark overlaid. Drag the
     watermark to move it; drag the small corner handle to resize it. The sliders on
     the right mirror the same values (size, X position, Y position, opacity) and can
     be used instead of dragging.
   - Every change autosaves for the currently selected photo.
   - **"Apply to all photos"** takes whatever is currently shown and makes it the new
     default for every photo that doesn't already have its own custom adjustment
     (and clears existing per-photo overrides).
   - **"Reset this photo to default"** removes a photo's custom override so it falls
     back to the shared/global setting.
3. Click **"Export all as ZIP"** to download every photo, watermarked, at full
   original quality.

## Notes on image quality

- The original uploaded file is opened and only the watermark region is touched via
  alpha compositing — nothing about the base photo is resampled or recompressed
  until the final save.
- JPEG exports use `quality=100` with `subsampling=0` (4:4:4, no chroma loss).
- PNG exports use PIL's lossless PNG encoder (compression level only affects file
  size, not quality).
- WEBP exports are written with `lossless=True`.
- EXIF and ICC color profile data are preserved through to the export when present
  in the source file.

## Project structure

```
mwm_productions/
├── app.py                 # Flask app: routes, watermark compositing, export
├── requirements.txt
├── templates/
│   ├── base.html
│   ├── index.html          # upload page
│   └── editor.html         # main editor
├── static/
│   ├── css/style.css
│   └── js/editor.js         # drag/resize + autosave + apply-to-all logic
└── uploads/                # created at runtime, one folder per session
```
