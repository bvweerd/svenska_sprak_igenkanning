# Uitspraaktrainer Zweeds

[English](README.md) (daar staat alles; dit is de korte versie)

Zweedse teksten voorlezen en feedback krijgen op je uitspraak, op je eigen server en zonder externe diensten: een oordeel
in woorden, een paar tips voor Nederlandstaligen, en „Luister en vergelijk”, waar je per woord jezelf en een Zweedse
voorbeeldstem hoort.

## Installeren

Nodig: Linux met Docker en de compose-plugin, ongeveer 20 GB schijfruimte en een vast adres voor de server.

```bash
git clone https://github.com/bvweerd/svenska_sprak_igenkanning.git
cd svenska_sprak_igenkanning/app
cp .env.example .env          # gebruikers, adres van de server, poort
mkdir -p data/caddy data/caddy-config && sudo chown -R 1000:1000 data   # alles draait als uid 1000
docker compose build          # eenmalig 20–40 minuten: downloadt de modellen
docker compose up -d
```

Het certificaat geldt alleen voor de adressen in `SITE_ADRESSEN`. Gebruik je een IP-adres, zet dat dan ook in
`DEFAULT_SNI`; anders meldt de browser een SSL-protocolfout.

Daarna op elk apparaat:
1. Open `https://<server>:8443/certificaat`, ga eenmalig voorbij de waarschuwing, download het certificaat en volg de
   stappen voor dat apparaat.
2. Open `https://<server>:8443` en kies wie je bent.

> **Alleen voor je thuisnetwerk.** Er is geen login: wie de pagina kan openen, ziet en hoort alle opnames. Zet geen
> poort open in de router en houd `data/caddy` privé.

## Bijwerken

`git pull && docker compose build && docker compose up -d`. Heb je de branch `dev` geïnstalleerd? Voer dan eerst
`git switch main` uit. Je opnames blijven staan (`app/data/`); er is geen back-up.
