# Swedish pronunciation trainer

[Nederlands](README.nl.md)

Read Swedish texts aloud and get feedback on your pronunciation, on your own server and without external services: a
verdict in words, a few tips for Dutch speakers, and "Luister en vergelijk", where you hear yourself and a Swedish
example voice word by word. The page is in Dutch. The texts come from
[Svenska övningar](https://github.com/bvweerd/svenska_ovningar) (A1–A2) and
[Svenska övningar B](https://github.com/bvweerd/svenska_ovningar_b) (B1–B2).

## How it works

| Service | Task | Limits |
|---|---|---|
| `caddy` | HTTPS with its own certificate; browsers need that for the microphone | 128 MB |
| `web` | page, storage per user, queue: one analysis at a time | 1 core, 512 MB |
| `whisper-api` | what do you say? KB-Whisper small | `ANALYSE_KERNEN`, 1.5 GB |
| `klanken-api` | how do you say it? two wav2vec2 phone recognisers | `ANALYSE_KERNEN`, 3 GB |
| `mfa-api` | where is each word, and which variant of words like *sju*? Montreal Forced Aligner | `ANALYSE_KERNEN`, 2 GB |
| `voorbeeld` | example voice (MMS-TTS) for all pieces, in the background | 1 core, low priority, 1.5 GB |
| `importeer`, `woordenboek` | update the texts and the pronunciation of names | only on request |

The score runs from a Dutch accent (0) to a native speaker (100). [docs/RESEARCH.md](docs/RESEARCH.md) explains the
models, the score and what did not work.

## Install

You need Linux with Docker and its compose plugin, about 20 GB of disk space, and a fixed address for the server.

```bash
git clone https://github.com/bvweerd/svenska_sprak_igenkanning.git
cd svenska_sprak_igenkanning/app
cp .env.example .env          # users, address of the server, port
mkdir -p data/caddy data/caddy-config && sudo chown -R 1000:1000 data   # everything runs as uid 1000
docker compose build          # once, 20–40 minutes: downloads the models
docker compose up -d
```

The certificate is only valid for the addresses in `SITE_ADRESSEN`. If you use an IP address, put it in `DEFAULT_SNI`
too, or the browser reports an SSL protocol error.

Then on every device:
1. Open `https://<server>:8443/certificaat`, continue past the warning once, download the certificate and follow the
   steps for that device.
2. Open `https://<server>:8443` and choose who you are.

> **Only for your home network.** There is no login: everyone who can reach the page sees and hears all recordings.
> Do not open a port in the router. Keep `data/caddy` private: whoever has its key can imitate any website on devices
> that trust the certificate.

## Update

New code: `git pull && docker compose build && docker compose up -d`. Did you install from the branch `dev`? Run
`git switch main` first.

New texts: run the import on a computer that has the two text repositories (`BRON_A` and `BRON_B` in `.env`), and commit
the result. On the server `git pull` is enough; only new and changed pieces get a new example.

```bash
docker compose --profile bijwerken run --rm importeer      # → teksten/teksten.json
docker compose --profile bijwerken run --rm woordenboek    # → teksten/woordenboek_extra.dict
```

## Speed

Designed for a small server with an Intel N6005 (4 cores, no AVX, no GPU). Measured on a laptop: 6–21 seconds per
analysis, 12–18 seconds per example. Estimated for the N6005, not measured: 1–2 minutes per analysis, and about two days
for all examples, once. You can go on with the next piece while an analysis waits. Until an example is ready, the
browser's own voice is used.

Too slow? Set `ANALYSE_KERNEN=4`, or make the pieces shorter (`PIECE_MAX` in `app/importer/import_texts.py`).

## Data

Everything is in `app/data/`, which is not in git. **There is no backup.**

| Folder | Content |
|---|---|
| `opnames/<user>/` | per recording: original, `-16k.wav`, `.meta.json` (text, microphone), `.json` (analysis); `index.json` |
| `voorbeeld/` | example voice and its word times |
| `caddy/` | certificates |

## Limits

- The example voice mispronounces some loanwords, abbreviations and names, and a question sounds like a statement.
- Not tested on a real iPhone or iPad.
- The example voice (CC BY-NC 4.0) and the texts (CC BY-NC-SA 4.0) are for non-commercial use only.

## Development

```bash
pip install -r test/requirements.txt ruff && playwright install chromium    # ffmpeg is needed too
ruff check && ruff format --check && pytest
```

The tests use the real web server and page with a simulated microphone, and stand-ins for the three models. CI does not
build the model images: do that yourself after changing them.
