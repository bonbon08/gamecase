# Konzept: ISOs erzeugen & brennen

> **Medien:** DVD als Standard, CD-R für kleine Spiele. Blu-ray wird bewusst nicht unterstützt,
> weil Brenner und Rohlinge zu teuer sind.
>
> **Stand:** `iso list` und `iso plan` sind umgesetzt (CLI + MCP). `build`, `burn` und `verify` folgen.

Ziel: Zum Cover kommt die passende Disc. Ein Befehl plant, baut, brennt und prüft die Discs. Die
Disc-Anzahl wird automatisch ins Cover übernommen.

```bash
gamecase iso list --fits cd                        # ✅ welche installierten Spiele passen auf 1 CD?
gamecase iso plan  steam:1145360 --media dvd       # ✅ Größe, Disc-Anzahl, Kosten – ändert nichts
gamecase iso build steam:1145360 --media dvd       # ISOs + Cover mit korrekter Disc-Anzahl
gamecase iso burn  output/steam-1145360-hades      # brennt Disc für Disc, fordert zum Wechseln auf
gamecase iso verify /dev/sr0                       # Disc gegen Prüfsummen im Manifest prüfen
```

---

## 1. Woher kommen die Spieldateien?

| Store | Quelle | DRM | Bewertung |
|---|---|---|---|
| **GOG** | Offline-Installer (`setup_*.exe` + `*.bin`, Linux `.sh`, Patches, Extras), Download per [`lgogdownloader`](https://github.com/Sude-/lgogdownloader) oder manuell, Ordner angeben | keins | ★★★ Ideal. Die Installer sind schon in Stücke ≤ 4 GB aufgeteilt und laufen ohne Konto. |
| **itch.io** | Download-ZIP/Installer über die itch-API mit eigenem API-Key (`/my-owned-keys` → `/upload/{id}/download`) oder aus dem Download-Ordner der itch-App | meist keins | ★★★ Wie GOG. |
| **Steam** | Das **installierte** Spiel: `steamapps/common/<installdir>` + `steamapps/appmanifest_<id>.acf`. Die Bibliotheken stehen in `libraryfolders.vdf` (typisch `~/.local/share/Steam` plus Bibliotheken auf weiteren Laufwerken). | Steam-DRM bleibt | ★★ Die Disc ist eine **Installationsquelle**, kein Steam-freies Spiel. Wiederherstellen heißt: Dateien zurückkopieren, Manifest ablegen, Steam starten, „Dateien überprüfen“. Steam lädt dann nur Fehlendes nach. |

Steam-Details:
- `libraryfolders.vdf` enthält für jede App die **Größe in Bytes**. `iso plan` kann also sofort und
  ohne Scan rechnen.
- Den `installdir` aus `appmanifest_<id>.acf` lesen und genau diesen Ordner sichern.
  `compatdata/`/`shadercache/` (Proton-Präfixe, Shader) nicht mitnehmen, die erzeugt Steam neu.
- Nicht installierte Spiele: Optional über [DepotDownloader](https://github.com/SteamRE/DepotDownloader)
  (braucht Steam-Login). Bewusst **nicht** Standard, weil Zugangsdaten im Spiel sind. Einfacher:
  installieren, dann sichern.
- Spielstände liegen oft außerhalb (Steam Cloud, `compatdata`). Optional einen `savegames/`-Ordner
  mitnehmen.

## 2. Medium wählen & aufteilen

Nutzbare Kapazität, mit ~2 % Reserve für Dateisystem und Rand:

| Medium | Rohkapazität | nutzbar ≈ | Preis/Stück | ct/GB | Einsatz |
|---|---|---|---|---|---|
| CD-R 80 min | 737.280.000 B | 0,72 GB | 0,25 € | ~35 | kleine Spiele (≤ 700 MB) |
| DVD±R | 4.700.372.992 B | 4,60 GB | 0,30 € | ~6,5 | **Standard** |
| DVD+R DL | 8.547.991.552 B | 8,37 GB | 0,64 € | ~7,6 | weniger Disc-Wechsel bei 5–30 GB |

Beispielwerte (`iso list`):

| Spiel | Größe | CD | DVD | DVD DL |
|---|---|---|---|---|
| Undertale | 0,16 GB | **1 (0,25 €)** | 1 | 1 |
| Stardew Valley | 0,71 GB | **1** | 1 | 1 |
| Terraria | 0,83 GB | 2 | **1 (0,30 €)** | 1 |
| Hollow Knight | 5,23 GB | 8 | **2 (0,60 €)** | 1 (0,64 €) |
| Portal 2 | 12,79 GB | 18 | 3 | 2 |
| Cyberpunk 2077 | 81,43 GB | 114 | 18 (≈ 5,40 €) | 10 (≈ 6,40 €) |

Viele kleinere Indie- und Retro-Spiele passen auf eine einzige CD (`iso list --fits cd`).

→ `iso plan` empfiehlt das Medium automatisch: das billigste unter denen mit höchstens 6 Discs.
Braucht jedes Medium mehr als 6 Discs, gewinnt das billigste (meist DVD). DVD DL halbiert dafür die
Zahl der Disc-Wechsel. Sehr große Spiele (> ~50 GB) sind mit
DVDs unpraktisch. Für die gilt: lieber gar nicht auf Disc, oder nur die GOG-Installer.

**Aufteilung: dateiweise (Standard)**
- Dateien in Original-Reihenfolge auf Discs verteilen. Jede Disc ist für sich lesbar, und eine
  kaputte Disc betrifft nur ihre eigenen Dateien.
- Dateien, die größer als der Restplatz bzw. ≥ 4 GiB sind, werden in `name.part001 …` zerlegt
  (Teile < 4 GiB). Dadurch reicht ISO 9660 + Joliet, und jedes Betriebssystem liest die Disc.
- Kleine Dateien füllen Lücken (First-Fit), damit keine halbleeren Discs entstehen.

**Alternative: Archiv** (`tar | zstd | split`) spart nur 5–20 %, weil Spieldaten meist schon
komprimiert sind. Außerdem braucht man dann jede Disc, und ein Lesefehler kann alles zerstören.
→ nur als Option `--archive`.

## 3. Aufbau jeder Disc

```
/GAMECASE.JSON        Manifest: Spiel, Store, ID, Disc n/N, alle Dateien mit Größe + SHA-256,
                      welche Datei auf welcher Disc liegt, Split-Teile
/LIESMICH.TXT         Kurzanleitung
/restore.sh           Linux: Ziel wählen → Discs nacheinander einlesen → Teile zusammensetzen → prüfen
/restore.ps1 (+ .bat) Windows: dasselbe
/autorun.inf, /icon.ico, /cover.jpg    Explorer zeigt Spiel-Icon und Namen
/data/…               Spieldateien (Steam: data/steamapps/common/<dir> + appmanifest_<id>.acf)
```

Volume-Label: `HADES_1V4` (ISO 9660 max. 32 Zeichen, Joliet 16). Damit kann das Restore-Skript die
eingelegte Disc erkennen und auf die richtige warten („Bitte Disc 3 von 4 einlegen“).

## 4. ISO bauen – ohne Zwischenkopie

`xorriso` gibt es in praktisch jeder Linux-Distribution als Paket. Mit Graft-Points werden die Dateien direkt aus der
Steam-Bibliothek ins ISO geschrieben. Es wird nichts in einen Staging-Ordner kopiert, nur die
Split-Teile und die Metadaten entstehen temporär:

```bash
xorriso -as mkisofs -V HADES_1V4 -iso-level 3 -J -joliet-long -R \
        -graft-points -path-list disc1.list -o disc1.iso
```

- `-J -joliet-long` für Windows (Dateinamen bis 103 Zeichen), `-R` (Rock Ridge) für Linux.
- Pfade, die für Joliet zu lang sind, vorher erkennen und im Plan warnen.
- **Plattenplatz:** Bei Bedarf immer nur eine ISO gleichzeitig erzeugen (`--burn-each`): bauen →
  brennen → prüfen → löschen. So braucht ein 80-GB-Spiel nicht 80 GB zusätzlich, sondern nur ~4,6 GB.
- CDs: gleiche ISO-Erstellung; gebrannt wird mit `xorriso -as cdrecord` (Disc-at-once).

## 5. Brennen & Prüfen

```bash
xorriso -as cdrecord -v dev=/dev/sr0 speed=8 -eject disc1.iso
# oder: growisofs -dvd-compat -speed=8 -Z /dev/sr0=disc1.iso
```

- Langsamer brennen (8x statt 16x) ergibt weniger Lesefehler, besonders bei DL-Rohlingen.
- Nach jedem Brennen `gamecase iso verify`: die Disc einlesen, SHA-256 gegen `GAMECASE.JSON` prüfen,
  bei Fehlern sofort melden („Disc 3 neu brennen“).
- Brennen bleibt bewusst ein **CLI-Schritt mit Bestätigung**, weil Rohlinge physisch gewechselt
  werden müssen.

## 6. Einbau ins Programm

Neue Module:
- ✅ `gamecase/discplan.py`: Steam-Bibliotheken finden (`libraryfolders.vdf`, `appmanifest_*.acf`),
  GOG-/itch-Ordner einlesen, Dateiliste mit Größen.
  Die Aufteilung (Reihenfolge erhalten, große Dateien füllen den Restplatz als Teile < 4 GiB) ist
  ebenfalls schon fertig und getestet.
- `gamecase/iso.py`: Manifest + SHA-256, Restore-Skripte,
  `xorriso`-Aufruf, Brennen, Verify.
- CLI `gamecase iso list|plan|build|burn|verify` mit `--media cd|dvd|dvd-dl`, `--source PFAD`,
  `--burn-each`, `--speed`, `--archive`.
- Nach `build` wird `core.build(..., discs=N)` automatisch aufgerufen. Cover, Rücken („4 DVDs“) und
  Disc-Labels stimmen dann mit den ISOs überein. Die Labels bekommen zusätzlich das Volume-Label.
- **MCP:** `iso_plan` (nur lesen) und `iso_build` (lange Laufzeit, mit Fortschrittsmeldungen).
  Brennen nicht über MCP.

Reihenfolge der Umsetzung:
1. ✅ `iso list` / `iso plan` für Steam und beliebige Ordner
2. `iso build` für GOG-/itch-Ordner (einfachster Fall, keine Wiederherstellungslogik)
3. Steam-Build inkl. `appmanifest` und Restore-Skripte
4. `burn` + `verify`
5. Optional: Downloads über `lgogdownloader` bzw. die itch-API direkt anstoßen

## 7. Rechtliches (kurz)

- Sicherungskopien **eigener** Spiele für den privaten Gebrauch, nicht weitergeben.
- Es wird **kein Kopierschutz umgangen** (§ 95a UrhG): GOG und itch sind DRM-frei, und Steam-Spiele
  laufen nach dem Wiederherstellen weiterhin nur mit dem eigenen Steam-Konto.

## Offene Entscheidungen

- **Steam-Restore:** Reicht „zurückkopieren + Steam prüfen lassen“, oder soll das Skript das Spiel
  auch direkt in einer gewählten Bibliothek registrieren?
- **GOG/itch-Download:** Automatisch über `lgogdownloader`/itch-API oder nur aus einem vorher selbst
  befüllten Ordner?
