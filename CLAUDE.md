# Swedish pronunciation trainer

README.md: installation and services. docs/RESEARCH.md: why the score and the tips work as they do.

## Commands

- `ruff check && ruff format --check && pytest` (needs ffmpeg and `playwright install chromium`)
- After changing a model image or its requirements: build it, and compare the analysis of a few recordings with the old
  image. CI does not build these images.

## Conventions

- Code, comments, logs and docs in English; the page and its messages in Dutch (`README.nl.md` is the short Dutch README).
- Dutch on purpose, never rename: keys in stored JSON and in the HTTP API, folders in `data/`, names in `.env`, compose
  services and images, localStorage keys. Existing installations and recordings depend on them.

## Pitfalls

- `app/calibration/` belongs to the exact models (fixed revisions in `download.py`) and to `convert()` in
  `app/common/shared.py`. Changing one of them means calibrating again.
- The server (Intel N6005) has no AVX, 4 cores and little free memory. Keep one analysis at a time and all limits in
  `docker-compose.yml`.
- `app/common/shared.py` is copied into every image that uses it. In an image all files are in one folder.
- `data/` holds voice recordings and the key of the certificate authority: never in git, logs or an image.
- There is no login. The `Origin` check in `server.py` keeps other websites out; do not remove it.
