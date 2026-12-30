# gamecase – DVD-Cover für Steam-, GOG- & itch.io-Spiele

Erzeugt druckfertige Inlays für **Standard-DVD-Hüllen (Amaray, 273 × 183 mm, 14 mm Rücken)**
plus **Disc-Labels (Ø 120 mm)**, komplett automatisch aus den Store-Daten:

- **Front:** Hochkant-Cover des Spiels, „PC DVD-ROM“-Balken, Store, USK-Siegel
- **Rücken:** Spieltitel (EU-Leserichtung), PC-Logo, Anzahl DVDs, Store
- **Rückseite:** Spiel-Logo, Beschreibung, 3 Screenshots, Features, Systemanforderungen (Minimum),
  Entwickler/Publisher/Release/Sprachen, USK, QR-Code zur Store-Seite
- **Disc-Label:** Key-Art, Logo, „Disc 1 von 3“, Mittelloch ausgespart

![Beispiel: Front, Rücken und Disc-Label für Jumper Chicken von itch.io](docs/img/beispiel.png)

## Installation

Python ≥ 3.10.

```bash
git clone https://github.com/bonbon08/gamecase.git
cd gamecase
pip install -r requirements.txt     # Pillow, requests, reportlab
```

## Grafische Oberfläche

```bash
python -m gamecase gui
```

Öffnet `http://127.0.0.1:8765` im Browser. Dort kannst du:
- auf Steam, GOG und itch.io suchen
- ein Spiel auswählen (Cover, Beschreibung, Cover-Auflösung)
- Medium, Disc-Anzahl, Hülle und Sprache einstellen
- **Cover erstellen** und Vorschau, Disc-Labels, Druck-PDF und Downloads ansehen

Unten zeigt eine Galerie alle bisher erstellten Cover. Bei installierten Steam-Spielen wird die
nötige Disc-Anzahl automatisch vorgeschlagen.
Direktlinks: `?q=hollow knight` oder `?game=steam:367520`. Die GUI läuft nur lokal und braucht keine
Zusatzpakete. Optionen: `--port`, `--no-browser`.

## Kommandozeile

```bash
# Spiel suchen (zeigt IDs) – Steam, GOG und itch.io
python -m gamecase search hollow knight
python -m gamecase search --store gog witcher 3
python -m gamecase search --store itch a short hike

# Cover bauen – per ID, Name oder Store-URL
python -m gamecase make steam:1145360
python -m gamecase make "gog:Baldur's Gate 3" --discs 3
python -m gamecase make itch:adamgryu/a-short-hike
python -m gamecase make https://store.steampowered.com/app/367520/Hollow_Knight/
python -m gamecase make https://teamsalvato.itch.io/ddlc

# Viele auf einmal aus einer Liste (siehe spiele.txt)
python -m gamecase make -f spiele.txt
```

Ausgabe pro Spiel in `output/<store>-<id>-<name>/`:

| Datei | Inhalt |
|---|---|
| `druck.pdf` | Seite 1: Inlay in Originalgröße auf A4 quer mit Schnitt- und Falzmarken. Danach: Disc-Labels (2 pro A4-Seite) |
| `inlay.png` | Inlay mit 3 mm Beschnitt, 300 dpi (für Copyshop/eigene Bearbeitung) |
| `discN.png` | Disc-Label, 300 dpi, transparent außen/innen |

**Drucken:** PDF mit „Tatsächliche Größe / 100 %“ (nicht „An Seite anpassen“) drucken, an den
Schnittmarken ausschneiden, in die Klarsichtfolie der Hülle schieben. 120–160 g/m² Papier, matt oder
seidenmatt, sieht am besten aus.

### Optionen

| Option | Wirkung |
|---|---|
| `--discs N` | Anzahl Discs (Rücken + Labels „Disc x von N“) |
| `--media cd` | Beschriftung „CD-ROM“ / „2 CDs“ statt DVD (`dvd`, `dvd-dl`) |
| `--spine 9` / `--spine 7` | Für Slim-Hüllen |
| `--spine-dir down` | Rückentitel von oben nach unten (US-Stil) |
| `--cover bild.jpg` | Eigenes Frontcover verwenden |
| `--title "…"` | Titel überschreiben |
| `--no-banner` | Ohne „PC DVD-ROM“-Balken |
| `--no-front-age` | USK nur hinten |
| `--no-disc` | Keine Disc-Labels |
| `--lang en` | Englische Texte/Store-Daten |
| `-o ordner` | Anderer Ausgabeordner statt `output/` |

In der Listendatei kann man pro Zeile `discs=N`, `media=cd`, `title="…"` und `cover=pfad` setzen.

### Disc-Bedarf planen (ISO-Vorstufe)

```bash
python -m gamecase iso list                      # alle installierten Steam-Spiele: Größe, #CD/#DVD/#DL
python -m gamecase iso list --fits cd            # nur Spiele, die auf eine CD passen
python -m gamecase iso list --fits cd --max-discs 3   # … oder auf höchstens drei CDs
python -m gamecase iso plan "steam:Hollow Knight"   # Kosten, Empfehlung, Aufteilung je Disc
python -m gamecase iso plan --source ~/Downloads/GOG/witcher3 --media dvd-dl
```

Liest nur, ändert nichts. Steam-Bibliotheken werden automatisch gefunden, auch auf weiteren
Laufwerken, wenn sie eingehängt sind. Das Bauen und Brennen der ISOs ist in
[`ISO-KONZEPT.md`](ISO-KONZEPT.md) geplant.

### itch.io

itch.io hat keine offene Such-API, daher werden die Store-Seiten ausgelesen (Titel, Beschreibung,
Screenshots, Genre, Tags, Plattformen, Sprachen). Gibt es das Spiel auch auf Steam (über den Link auf
der itch-Seite oder einen passenden Titel), wird das bessere Steam-Artwork verwendet. Sonst bekommt
die Front ein eigenes Layout für Querformat-Cover: Cover als Bild im Bild mit dem Titel darunter.
Pixel-Art wird dabei scharf vergrößert. Statt Systemanforderungen zeigt die Rückseite „Technische
Daten“ (Plattformen, Eingabe, Engine).

### Bessere Cover-Auflösung (optional)

Steam liefert die Hochkant-Cover meist nur in 600 × 900 px (≈ 115 dpi bei Druckgröße – okay, aber
leicht weich). GOG sogar nur 342 × 482 px; deshalb nimmt das Tool bei GOG-Spielen automatisch das
Steam-Artwork, wenn es das Spiel dort auch gibt.

Schärfer wird's mit einem kostenlosen [SteamGridDB](https://www.steamgriddb.com/profile/preferences/api)-API-Key –
dann werden 1024 × 1536-Cover geladen:

```bash
export STEAMGRIDDB_API_KEY=dein_key
```

Heruntergeladene Daten landen in `cache/` (kann jederzeit gelöscht werden).

## Bedienung per MCP (Claude & Co.)

`python -m gamecase mcp` startet einen MCP-Server über stdio, ohne zusätzliche Pakete.
Tools:

| Tool | Funktion |
|---|---|
| `search_games` | Suche auf Steam/GOG/itch.io → IDs |
| `game_info` | Zeigt die Metadaten, die aufs Cover kämen (inkl. Cover-Quelle/-Auflösung) |
| `make_cover` | Erzeugt PDF/PNGs (alle Optionen wie in der CLI) und liefert eine Vorschau |
| `list_covers` | Listet die erzeugten Cover |
| `iso_list` | Installierte Steam-Spiele mit Disc-Bedarf (Filter: passt auf N CDs/DVDs, Name) |
| `iso_plan` | Disc-Plan für ein Spiel oder einen Ordner |

**Claude Code:** Die `.mcp.json` im Repo wird automatisch erkannt, wenn Claude Code in diesem Ordner
gestartet wird (einmal bestätigen). Global, also von überall nutzbar:

```bash
claude mcp add --scope user gamecase --env PYTHONPATH=/pfad/zu/gamecase \
    -- python3 -m gamecase mcp
```

**Claude Desktop / andere Clients:** `command: python3`, `args: ["-m", "gamecase", "mcp"]`,
`env: {"PYTHONPATH": "/pfad/zu/gamecase"}`.

Dann z. B.: *„Mach mir ein DVD-Cover für Hollow Knight von GOG, 2 Discs.“*

## Weitere Dateien

- [`ISO-KONZEPT.md`](ISO-KONZEPT.md): Plan für den nächsten Schritt, ISOs bauen, brennen und prüfen

## Hinweise

- Gedacht für **private Sicherungskopien eigener Spiele**. Cover-Artwork, Logos und Screenshots
  gehören den jeweiligen Rechteinhabern und werden zur Laufzeit von den Stores geladen. Sie sind
  nicht Teil dieses Repos. Die erzeugten Cover bitte nicht verkaufen oder weiterverbreiten.
- Es wird kein Kopierschutz umgangen (siehe [`ISO-KONZEPT.md`](ISO-KONZEPT.md)).
- Steam, GOG und itch.io sind Marken ihrer jeweiligen Inhaber. Dieses Projekt steht in keiner
  Verbindung zu ihnen.

## Lizenz

[MIT](LICENSE)
