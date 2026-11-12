"""Minimaler MCP-Server (JSON-RPC 2.0 über stdio, ohne Zusatzpakete).

Start:  python -m gamecase mcp
Claude Code:  liegt als .mcp.json im Projekt – oder global:
    claude mcp add gamecase -- python3 -m gamecase mcp   (mit PYTHONPATH auf diesen Ordner)
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import sys
import traceback
from pathlib import Path

from . import core, discplan, stores

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
GAME_DESC = ("Spiel als steam:ID, gog:ID, itch:autor/slug, <store>:Name (z.B. 'gog:Baldur's Gate 3') "
             "oder Store-URL (Steam/GOG/itch.io)")

TOOLS = [
    {
        "name": "search_games",
        "description": "Sucht Spiele auf Steam, GOG und/oder itch.io und liefert IDs für make_cover.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Suchbegriff, z.B. 'hollow knight'"},
                "store": {"type": "string", "enum": ["all", *core.STORES], "default": "all"},
                "lang": {"type": "string", "enum": ["de", "en"], "default": "de"},
            },
            "required": ["query"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "game_info",
        "description": "Zeigt die Metadaten, die auf dem Cover landen würden (Titel, Beschreibung, "
                       "Entwickler, USK, Systemanforderungen, Cover-Quelle und -Auflösung).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "game": {"type": "string", "description": GAME_DESC},
                "lang": {"type": "string", "enum": ["de", "en"], "default": "de"},
            },
            "required": ["game"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "make_cover",
        "description": "Erzeugt das DVD-Hüllen-Inlay (273×183 mm, druckfertige PDF mit Schnittmarken) "
                       "und Disc-Labels für ein Spiel. Gibt Dateipfade und eine Vorschau zurück.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "game": {"type": "string", "description": GAME_DESC},
                "discs": {"type": "integer", "minimum": 1, "maximum": 50, "default": 1,
                          "description": "Anzahl Discs (steht auf Rücken und Labels)"},
                "media": {"type": "string", "enum": list(discplan.MEDIA), "default": "dvd",
                          "description": "Beschriftung CD-ROM oder DVD-ROM"},
                "spine_mm": {"type": "number", "default": 14,
                             "description": "Rückenbreite: 14 = Standard, 9 oder 7 = Slim-Hülle"},
                "spine_direction": {"type": "string", "enum": ["up", "down"], "default": "up",
                                    "description": "up = von unten nach oben lesen (EU), down = US"},
                "lang": {"type": "string", "enum": ["de", "en"], "default": "de"},
                "title": {"type": "string", "description": "Titel überschreiben"},
                "cover_image": {"type": "string", "description": "Pfad zu eigenem Frontcover-Bild"},
                "banner": {"type": "boolean", "default": True, "description": "'PC DVD-ROM'-Balken"},
                "front_age_rating": {"type": "boolean", "default": True},
                "disc_labels": {"type": "boolean", "default": True},
                "preview": {"type": "boolean", "default": True, "description": "Vorschaubild mitsenden"},
            },
            "required": ["game"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True},
    },
    {
        "name": "iso_list",
        "description": "Listet installierte Steam-Spiele mit Größe und benötigter Anzahl CDs/DVDs/DVD-DL. "
                       "Mit 'fits' nur Spiele, die auf max_discs Discs dieses Typs passen.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "fits": {"type": "string", "enum": list(discplan.MEDIA)},
                "max_discs": {"type": "integer", "minimum": 1, "default": 1},
                "name_filter": {"type": "string", "description": "Nur Spiele, deren Name dies enthält"},
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "iso_plan",
        "description": "Berechnet für ein installiertes Steam-Spiel oder einen Ordner (GOG/itch-Installer) "
                       "Größe, Disc-Anzahl je Medium, Kosten, Empfehlung und Aufteilung. Ändert nichts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "game": {"type": "string", "description": "steam:ID oder steam:Name (installiert)"},
                "source": {"type": "string", "description": "Alternativ: Ordnerpfad mit Spieldateien"},
                "media": {"type": "string", "enum": list(discplan.MEDIA), "default": "dvd",
                          "description": "Für dieses Medium die Aufteilung je Disc zeigen"},
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "list_covers",
        "description": "Listet bereits erzeugte Cover im Ausgabeordner.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    },
]


def _log(*a):
    print(*a, file=sys.stderr, flush=True)


def _text(s: str) -> dict:
    return {"type": "text", "text": s}


def _jpeg(img) -> dict:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=80, optimize=True)
    return {"type": "image", "data": base64.b64encode(buf.getvalue()).decode(), "mimeType": "image/jpeg"}


def tool_search_games(query: str, store: str = "all", lang: str = "de"):
    res = core.search(query, store, lang)
    lines = []
    for st, hits in res.items():
        lines.append(f"{st.upper()}:")
        lines += [f"  {st}:{gid}  {name}" if gid else f"  {name}" for gid, name in hits] or ["  (keine Treffer)"]
    return [_text("\n".join(lines))]


def tool_game_info(game: str, lang: str = "de"):
    g = stores.resolve(game, lang, log=_log)
    info = {
        "store": g.store, "id": g.id, "title": g.title, "store_url": g.store_url,
        "description": g.description, "developers": g.developers, "publishers": g.publishers,
        "release": g.release, "genres": g.genres, "features": g.features, "languages": g.languages,
        "age_rating": g.age, "age_rating_is_usk": g.age_is_usk,
        "requirements": dict(g.requirements),
        "cover_source": g.cover_source,
        "cover_size": list(g.cover.size) if g.cover else None,
        "screenshots": len(g.screenshots), "has_logo": g.logo is not None,
    }
    return [_text(json.dumps(info, ensure_ascii=False, indent=2))]


def tool_iso_list(fits: str | None = None, max_discs: int = 1, name_filter: str | None = None):
    inst = discplan.steam_installed()
    if fits:
        inst = [i for i in inst if discplan.discs_needed(i[2], fits) <= max_discs]
    if name_filter:
        inst = [i for i in inst if name_filter.lower() in i[1].lower()]
    rows = [f"{'ID':<15} {'Größe':>10}   CD  DVD   DL   Name"]
    for appid, name, size, _ in sorted(inst, key=lambda x: x[2]):
        n = {k: discplan.discs_needed(size, k) for k in discplan.MEDIA}
        rows.append(f"steam:{appid:<9} {discplan.gb(size):>10}  {n['cd']:>3}  {n['dvd']:>3}  {n['dvd-dl']:>3}   {name}")
    rows.append(f"{len(inst)} Spiel(e)")
    missing = [p for p in discplan.steam_library_paths_all() if not (Path(p) / "steamapps").is_dir()]
    rows += [f"(nicht eingehängt: {p})" for p in missing]
    return [_text("\n".join(rows))]


def tool_iso_plan(game: str | None = None, source: str | None = None, media: str = "dvd"):
    if source:
        src = discplan.folder_source(source)
    elif game and game.lower().startswith("steam:"):
        rest = game.split(":", 1)[1].strip().strip("\"'")
        if not rest.isdigit():
            inst = discplan.steam_installed()
            rest = stores.best_match(rest, [(i[0], i[1]) for i in inst])[0] if inst else rest
        src = discplan.steam_source(rest)
    else:
        return [_text("Bitte 'game' als steam:ID/steam:Name oder 'source' (Ordner) angeben. "
                      "GOG/itch-Spiele: Ordner mit den Installern als 'source'.")]
    return [_text(discplan.report(src, detail=media))]


def tool_make_cover(game: str, discs: int = 1, media: str = "dvd", spine_mm: float = 14, spine_direction: str = "up",
                    lang: str = "de", title: str | None = None, cover_image: str | None = None,
                    banner: bool = True, front_age_rating: bool = True, disc_labels: bool = True,
                    preview: bool = True):
    opt = core.Options(discs=discs, media=media, spine=spine_mm, spine_up=spine_direction == "up", lang=lang,
                       banner=banner, front_age=front_age_rating, disc_labels=disc_labels,
                       title=title, cover=cover_image)
    res = core.build(game, opt, log=_log)
    g = res.game
    msg = [f"✓ {g.title} ({g.store}:{g.id})",
           f"Ordner: {res.folder}",
           *[f"  {p.name}" for p in res.files],
           f"Cover-Quelle: {g.cover_source}" + (f", {g.cover.width}×{g.cover.height}px" if g.cover else ""),
           "Drucken: druck.pdf mit 'Tatsächliche Größe / 100 %', an den Schnittmarken schneiden."]
    if res.warning:
        msg.append(f"⚠ {res.warning}")
    out = [_text("\n".join(msg))]
    if preview:
        out.append(_jpeg(core.preview(res, 1000)))
    return out


def tool_list_covers():
    root = core.DEFAULT_OUT
    dirs = sorted(p for p in root.iterdir() if p.is_dir()) if root.exists() else []
    if not dirs:
        return [_text(f"Noch keine Cover in {root}.")]
    lines = [f"{root}:"] + [f"  {d.name}  ({len(list(d.glob('disc*.png')))} Disc-Labels)" for d in dirs]
    return [_text("\n".join(lines))]


HANDLERS = {
    "search_games": tool_search_games,
    "game_info": tool_game_info,
    "make_cover": tool_make_cover,
    "list_covers": tool_list_covers,
    "iso_list": tool_iso_list,
    "iso_plan": tool_iso_plan,
}


def handle(msg: dict) -> dict | None:
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:                     # Notification (z.B. notifications/initialized)
        return None
    try:
        if method == "initialize":
            want = msg.get("params", {}).get("protocolVersion")
            result = {
                "protocolVersion": want if want in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "gamecase", "version": "1.1.0"},
                "instructions": "Erzeugt druckfertige DVD-Hüllen-Cover für Steam-, GOG- und itch.io-Spiele. "
                                "Erst search_games für die ID, dann make_cover.",
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            p = msg.get("params", {})
            fn = HANDLERS.get(p.get("name"))
            if fn is None:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Unbekanntes Tool {p.get('name')}"}}
            try:
                with contextlib.redirect_stdout(sys.stderr):    # stdout gehört allein dem Protokoll
                    content = fn(**(p.get("arguments") or {}))
                result = {"content": content, "isError": False}
            except (stores.GameNotFound, FileNotFoundError) as e:
                result = {"content": [_text(f"Nicht gefunden: {e}")], "isError": True}
            except Exception as e:  # noqa: BLE001
                _log(traceback.format_exc())
                result = {"content": [_text(f"Fehler: {type(e).__name__}: {e}")], "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Methode {method} unbekannt"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    except Exception as e:  # noqa: BLE001
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}


def serve():
    out = sys.stdout
    _log(f"gamecase MCP-Server bereit (Ausgabe: {core.DEFAULT_OUT})")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out.write(json.dumps({"jsonrpc": "2.0", "id": None,
                                  "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            out.flush()
            continue
        batch = msg if isinstance(msg, list) else [msg]
        replies = [r for m in batch if (r := handle(m)) is not None]
        if isinstance(msg, list) and replies:
            out.write(json.dumps(replies, ensure_ascii=False) + "\n")
        for r in ([] if isinstance(msg, list) else replies):
            out.write(json.dumps(r, ensure_ascii=False) + "\n")
        out.flush()


if __name__ == "__main__":
    serve()
