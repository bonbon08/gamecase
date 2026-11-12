"""Lokale Web-GUI: Spiele suchen, Optionen wählen, Cover erzeugen, Ergebnisse ansehen.

Start:  python -m gamecase gui      → öffnet http://127.0.0.1:8765 im Browser
Läuft nur lokal (127.0.0.1), keine Zusatzpakete.
"""
from __future__ import annotations

import base64
import io
import json
import mimetypes
import threading
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import core, discplan, stores

HERE = Path(__file__).resolve().parent
_build_lock = threading.Lock()      # Rendern ist speicherhungrig → eins nach dem anderen


def api_search(q: dict) -> dict:
    term = (q.get("q") or [""])[0].strip()
    if not term:
        return {"results": {}}
    res = core.search(term, (q.get("store") or ["all"])[0], (q.get("lang") or ["de"])[0])
    return {"results": {st: [{"id": gid, "name": name} for gid, name in hits] for st, hits in res.items()}}


def _thumb(img) -> str | None:
    if img is None:
        return None
    t = img.convert("RGB")
    t.thumbnail((360, 540))
    buf = io.BytesIO()
    t.save(buf, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def api_info(q: dict) -> dict:
    spec = q["game"][0]
    lang = (q.get("lang") or ["de"])[0]
    g = stores.resolve(spec, lang, log=lambda *a: None)
    out = {
        "spec": f"{g.store}:{g.id}" if g.store != "itch" else spec,
        "store": g.store, "id": g.id, "title": g.title, "url": g.store_url,
        "description": g.description, "developers": g.developers, "release": g.release,
        "genres": g.genres, "age": g.age, "cover_source": g.cover_source,
        "cover_size": list(g.cover.size) if g.cover else None, "installed": None,
        "thumb": _thumb(g.cover),
    }
    if g.store == "steam":
        for appid, name, size, _ in discplan.steam_installed():
            if appid == g.id:
                need = {k: discplan.discs_needed(size, k) for k in discplan.MEDIA}
                best = discplan.recommend({k: [None] * n for k, n in need.items()})
                out["installed"] = {"size": discplan.gb(size), "discs": need, "recommend": best}
                break
    return out


def api_make(body: dict) -> dict:
    opt = core.Options(
        discs=max(1, int(body.get("discs", 1))), media=body.get("media", "dvd"),
        spine=float(body.get("spine", 14)), spine_up=body.get("spine_dir", "up") == "up",
        lang=body.get("lang", "de"), banner=bool(body.get("banner", True)),
        front_age=bool(body.get("front_age", True)), disc_labels=bool(body.get("disc_labels", True)),
        title=(body.get("title") or "").strip() or None)
    with _build_lock:
        res = core.build(body["game"], opt, log=lambda *a: None)
    return {"folder": res.folder.name, "title": res.game.title,
            "files": [p.name for p in res.files], "warning": res.warning}


def api_covers(_q: dict) -> dict:
    root = core.DEFAULT_OUT
    items = []
    if root.exists():
        for d in sorted((p for p in root.iterdir() if (p / "inlay.png").exists()),
                        key=lambda p: (p / "inlay.png").stat().st_mtime, reverse=True):
            items.append({"folder": d.name, "files": sorted(f.name for f in d.iterdir() if f.is_file()),
                          "mtime": int((d / "inlay.png").stat().st_mtime)})
    return {"covers": items}


class Handler(BaseHTTPRequestHandler):
    server_version = "gamecase"

    def log_message(self, fmt, *args):     # Konsole ruhig halten
        pass

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code: int = 200):
        self._send(code, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _guard(self, fn, *args):
        try:
            self._json(fn(*args))
        except (stores.GameNotFound, FileNotFoundError) as e:
            self._json({"error": str(e)}, 404)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            self._send(200, (HERE / "gui.html").read_bytes(), "text/html; charset=utf-8")
        elif u.path == "/api/search":
            self._guard(api_search, q)
        elif u.path == "/api/info":
            self._guard(api_info, q)
        elif u.path == "/api/covers":
            self._guard(api_covers, q)
        elif u.path.startswith("/files/"):
            self._file(urllib.parse.unquote(u.path[len("/files/"):]), "download" in q)
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if u.path != "/api/make":
            return self._send(404, b"not found", "text/plain")
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "ungültiges JSON"}, 400)
        self._guard(api_make, body)

    def _file(self, rel: str, download: bool):
        root = core.DEFAULT_OUT.resolve()
        p = (root / rel).resolve()
        if not p.is_relative_to(root) or not p.is_file():      # kein Ausbruch aus output/
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        extra = {"Content-Disposition": f'attachment; filename="{p.parent.name}-{p.name}"'} if download else {}
        self._send(200, p.read_bytes(), ctype, extra)


def serve(port: int = 8765, open_browser: bool = True):
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as e:
        raise SystemExit(f"Port {port} ist belegt ({e.strerror}). Läuft die GUI schon? "
                         f"Sonst anderen Port wählen: --port {port + 1}")
    url = f"http://127.0.0.1:{port}/"
    print(f"gamecase GUI läuft auf {url}  (Beenden mit Strg+C)")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbeendet.")
    finally:
        httpd.server_close()
