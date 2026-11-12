"""gamecase – DVD-Hüllen-Cover für Steam-, GOG- und itch.io-Spiele.

Beispiele:
  python -m gamecase search hades
  python -m gamecase search --store itch "a short hike"
  python -m gamecase make steam:1145360 gog:1640424747 --discs 2
  python -m gamecase make "steam:Hollow Knight" -f spiele.txt
  python -m gamecase make "itch:A Short Hike" --media cd
  python -m gamecase iso list             # installierte Steam-Spiele + Disc-Bedarf
  python -m gamecase iso plan steam:1145360 --media dvd
  python -m gamecase iso plan --source ~/GOG/Witcher3 --media dvd
  python -m gamecase gui                  # grafische Oberfläche im Browser
  python -m gamecase mcp                  # als MCP-Server (stdio) starten
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from . import core, discplan, stores


def cmd_search(a):
    for st, hits in core.search(" ".join(a.term), a.store, a.lang).items():
        print(f"\n{st.upper()}:")
        for gid, name in hits:
            print(f"  {st}:{gid:<14} {name}" if gid else f"  {name}")
        if not hits:
            print("  (keine Treffer)")


def parse_line(line: str):
    """Zeile aus Spieleliste: '<spec> [discs=N] [title="…"] [cover=pfad]'"""
    line = line.split("#", 1)[0].strip()
    if not line:
        return None
    opts = dict(re.findall(r'(\w+)=("[^"]*"|\S+)', line))
    spec = re.sub(r'\s+\w+=("[^"]*"|\S+)', "", line).strip()
    return spec, {k: v.strip('"') for k, v in opts.items()}


def cmd_make(a):
    jobs = [(s, {}) for s in a.games]
    for f in a.file or []:
        for line in Path(f).read_text().splitlines():
            if (p := parse_line(line)):
                jobs.append(p)
    if not jobs:
        sys.exit("Keine Spiele angegeben. Siehe: python -m gamecase make --help")

    failed = 0
    for spec_str, line_opts in jobs:
        print(f"• {spec_str}")
        single = len(jobs) == 1
        opt = core.Options(
            discs=int(line_opts.get("discs", a.discs)), media=line_opts.get("media", a.media), spine=a.spine, spine_up=a.spine_dir == "up",
            lang=a.lang, banner=not a.no_banner, front_age=not a.no_front_age, disc_labels=not a.no_disc,
            title=line_opts.get("title") or (a.title if single else None),
            cover=line_opts.get("cover") or (a.cover if single else None), out=Path(a.out))
        try:
            res = core.build(spec_str, opt)
        except stores.GameNotFound as e:
            print(f"  ✗ {e}")
            failed += 1
            continue
        g = res.game
        where = res.folder.relative_to(Path.cwd()) if res.folder.is_relative_to(Path.cwd()) else res.folder
        info = f"[Cover: {g.cover_source}, {g.cover.width}×{g.cover.height}px]" if g.cover else ""
        print(f"  ✓ {g.title}  →  {where}  {info}")
        if res.warning:
            print(f"    ⚠ {res.warning}")
    if failed:
        sys.exit(1)


def resolve_source(spec: str | None, source: str | None) -> discplan.Source:
    if source:
        return discplan.folder_source(source)
    if not spec:
        sys.exit("Spiel (steam:ID / steam:Name) oder --source ORDNER angeben.")
    store, _, rest = spec.partition(":")
    rest = rest.strip().strip("\"'")
    if store.lower() != "steam":
        sys.exit(f"Für {store}-Spiele bitte den Ordner mit Installern/Downloads per --source angeben.")
    if not rest.isdigit():                      # Name → unter den installierten Spielen suchen
        inst = discplan.steam_installed()
        if not inst:
            sys.exit("Keine installierten Steam-Spiele gefunden (Bibliothek eingehängt?).")
        hit = stores.best_match(rest, [(i[0], i[1]) for i in inst])
        print(f"  → steam:{hit[0]}  {hit[1]}")
        rest = hit[0]
    return discplan.steam_source(rest)


def cmd_iso_list(a):
    inst = discplan.steam_installed()
    missing = [p for p in discplan.steam_library_paths_all() if not (Path(p) / "steamapps").is_dir()]
    if not inst:
        print("Keine installierten Steam-Spiele gefunden.")
    if a.fits:
        inst = [i for i in inst if discplan.discs_needed(i[2], a.fits) <= a.max_discs]
    print(f"  {'ID':<15} {'Größe':>10}   CD  DVD   DL   Name")
    for appid, name, size, lib in sorted(inst, key=lambda x: x[2]):
        n = {k: discplan.discs_needed(size, k) for k in discplan.MEDIA}
        print(f"  steam:{appid:<9} {discplan.gb(size):>10}  {n['cd']:>3}  {n['dvd']:>3}  {n['dvd-dl']:>3}   {name}")
    if a.fits:
        print(f"\n  {len(inst)} Spiel(e) passen auf ≤ {a.max_discs} {discplan.MEDIA[a.fits].name}.")
    for p in missing:
        print(f"  (nicht eingehängt: {p})")


def cmd_iso_plan(a):
    try:
        src = resolve_source(a.game, a.source)
    except FileNotFoundError as e:
        sys.exit(str(e))
    print(discplan.report(src, detail=a.media))


def main(argv=None):
    p = argparse.ArgumentParser(prog="gamecase", description="DVD-Hüllen-Cover für Steam/GOG/itch.io-Spiele")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lang", choices=["de", "en"], default="de", help="Sprache der Texte (Standard: de)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", parents=[common], help="Spiel suchen und IDs anzeigen")
    s.add_argument("term", nargs="+")
    s.add_argument("--store", choices=["all", *core.STORES], default="all")
    s.set_defaults(func=cmd_search)

    m = sub.add_parser("make", parents=[common], help="Cover erzeugen",
                       description="Spiele angeben als steam:ID, gog:ID, itch:autor/slug, "
                                   "<store>:\"Name\" oder Store-URL.")
    m.add_argument("games", nargs="*")
    m.add_argument("-f", "--file", action="append",
                   help="Textdatei mit einem Spiel pro Zeile (optional: discs=N title=\"…\" cover=pfad)")
    m.add_argument("--discs", type=int, default=1, help="Anzahl Discs pro Spiel (Standard 1)")
    m.add_argument("--media", choices=list(discplan.MEDIA), default="dvd",
                   help="Beschriftung für CD oder DVD (Standard dvd)")
    m.add_argument("--spine", type=float, default=14.0,
                   help="Rückenbreite in mm: 14 = Standard-Amaray, 9/7 = Slim (Standard 14)")
    m.add_argument("--spine-dir", choices=["up", "down"], default="up",
                   help="Leserichtung Rücken: up = von unten nach oben (EU), down = von oben nach unten (US)")
    m.add_argument("--cover", help="Eigenes Frontcover-Bild (nur bei einem Spiel)")
    m.add_argument("--title", help="Titel überschreiben (nur bei einem Spiel)")
    m.add_argument("--no-banner", action="store_true", help="Kein 'PC DVD-ROM'-Balken auf der Front")
    m.add_argument("--no-front-age", action="store_true",
                   help="Altersfreigabe nur hinten, nicht auf der Front (falls sie das Logo verdeckt)")
    m.add_argument("--no-disc", action="store_true", help="Keine Disc-Labels erzeugen")
    m.add_argument("-o", "--out", default=str(core.DEFAULT_OUT), help="Ausgabeordner")
    m.set_defaults(func=cmd_make)

    iso = sub.add_parser("iso", help="Discs planen (ISO-Bau folgt, siehe ISO-KONZEPT.md)")
    isub = iso.add_subparsers(dest="isocmd", required=True)
    il = isub.add_parser("list", help="Installierte Steam-Spiele mit Disc-Bedarf")
    il.add_argument("--fits", choices=list(discplan.MEDIA),
                    help="Nur Spiele zeigen, die auf dieses Medium passen (z.B. --fits cd)")
    il.add_argument("--max-discs", type=int, default=1, help="… auf höchstens so viele Discs (Standard 1)")
    il.set_defaults(func=cmd_iso_list)
    ip = isub.add_parser("plan", help="Größe, Disc-Anzahl und Kosten berechnen (ändert nichts)")
    ip.add_argument("game", nargs="?", help="steam:ID oder steam:Name (installiertes Spiel)")
    ip.add_argument("--source", help="Ordner mit Spieldateien/Installern (GOG, itch.io, beliebig)")
    ip.add_argument("--media", choices=list(discplan.MEDIA), default="dvd",
                    help="Für dieses Medium die Aufteilung je Disc zeigen (Standard dvd)")
    ip.set_defaults(func=cmd_iso_plan)

    gu = sub.add_parser("gui", help="Grafische Oberfläche im Browser starten")
    gu.add_argument("--port", type=int, default=8765)
    gu.add_argument("--no-browser", action="store_true", help="Browser nicht automatisch öffnen")
    gu.set_defaults(func=lambda a: __import__("gamecase.gui", fromlist=["serve"]).serve(a.port, not a.no_browser))

    mc = sub.add_parser("mcp", help="Als MCP-Server über stdio starten (für Claude & Co.)")
    mc.set_defaults(func=lambda a: __import__("gamecase.mcp_server", fromlist=["serve"]).serve())

    a = p.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
