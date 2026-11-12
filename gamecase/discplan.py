"""Disc-Planung: Spieldateien finden und auf CDs/DVDs verteilen (nur lesend – baut noch nichts).

Grundlage für den späteren ISO-Bau (siehe ISO-KONZEPT.md): dieselbe Aufteilung wird dann an xorriso
übergeben.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

SECTOR = 2048
SPLIT_MAX = 4 * 1024**3 - SECTOR          # ISO 9660/Joliet: Dateien < 4 GiB
MIN_SPLIT = 64 * 1024**2                  # kleinere Dateien nicht zerteilen, lieber nächste Disc


@dataclass(frozen=True)
class Medium:
    key: str
    name: str
    capacity: int          # Bytes laut Spezifikation
    price: float           # € pro Rohling (Richtpreis 50er-Spindel, Stand 11/2026)

    @property
    def usable(self) -> int:
        """~2 % Reserve für Dateisystem, Verzeichnisse und den Außenrand."""
        return int(self.capacity * 0.98) // SECTOR * SECTOR


MEDIA = {
    "cd": Medium("cd", "CD-R 700 MB", 737_280_000, 0.25),
    "dvd": Medium("dvd", "DVD±R 4,7 GB", 4_700_372_992, 0.30),
    "dvd-dl": Medium("dvd-dl", "DVD+R DL 8,5 GB", 8_547_991_552, 0.64),
}
# Nebendateien jeder Disc (Manifest, Restore-Skripte, Cover, Icon) – großzügig geschätzt
META_RESERVE = 4 * 1024**2


@dataclass
class Piece:
    path: str              # relativ zur Quelle
    offset: int
    size: int
    part: int = 0          # 0 = ganze Datei, sonst Teilnummer
    parts: int = 0


@dataclass
class Disc:
    pieces: list[Piece] = field(default_factory=list)
    used: int = 0


@dataclass
class Source:
    name: str
    root: Path
    files: list[tuple[str, int]]          # (relativer Pfad, Bytes)
    extra: list[Path] = field(default_factory=list)   # z.B. appmanifest_*.acf
    note: str = ""

    @property
    def size(self) -> int:
        return sum(s for _, s in self.files) + sum(p.stat().st_size for p in self.extra)


# --------------------------------------------------------------------------- Quellen

def scan_dir(root: Path) -> list[tuple[str, int]]:
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for f in sorted(filenames):
            p = Path(dirpath) / f
            if p.is_symlink() or not p.is_file():
                continue
            out.append((str(p.relative_to(root)), p.stat().st_size))
    return out


def _vdf_values(text: str, key: str) -> list[str]:
    return re.findall(rf'"{key}"\s+"([^"]*)"', text)


def steam_libraries() -> list[Path]:
    """Alle Steam-Bibliotheken aus libraryfolders.vdf (nur die, die gerade erreichbar sind)."""
    cands = [Path.home() / ".local/share/Steam", Path.home() / ".steam/steam",
             Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam"]
    libs: list[Path] = []
    for base in cands:
        vdf = base / "steamapps/libraryfolders.vdf"
        if not vdf.exists():
            continue
        for p in [base, *map(Path, _vdf_values(vdf.read_text(errors="replace"), "path"))]:
            p = p.resolve()
            if (p / "steamapps").is_dir() and p not in libs:
                libs.append(p)
    return libs


def steam_library_paths_all() -> list[str]:
    """Auch nicht eingehängte Bibliotheken – für hilfreiche Fehlermeldungen."""
    out = []
    for base in [Path.home() / ".local/share/Steam", Path.home() / ".steam/steam"]:
        vdf = base / "steamapps/libraryfolders.vdf"
        if vdf.exists():
            for p in _vdf_values(vdf.read_text(errors="replace"), "path"):
                if p not in out:
                    out.append(p)
    return out


# Steam-Werkzeuge, keine Spiele
_TOOLS = re.compile(r"^(Proton\b|Steam Linux Runtime|Steamworks Common|Ubisoft Connect Services)", re.I)


def steam_installed(include_tools: bool = False) -> list[tuple[str, str, int, Path]]:
    """(appid, Name, SizeOnDisk, Bibliothek) aller installierten Spiele."""
    out = []
    for lib in steam_libraries():
        for acf in sorted((lib / "steamapps").glob("appmanifest_*.acf")):
            t = acf.read_text(errors="replace")
            appid = (_vdf_values(t, "appid") or [""])[0]
            name = (_vdf_values(t, "name") or [acf.stem])[0]
            size = int((_vdf_values(t, "SizeOnDisk") or ["0"])[0] or 0)
            if size == 0 or (not include_tools and _TOOLS.match(name)):
                continue
            out.append((appid, name, size, lib))
    return out


def steam_source(appid: str) -> Source:
    for lib in steam_libraries():
        acf = lib / "steamapps" / f"appmanifest_{appid}.acf"
        if acf.exists():
            t = acf.read_text(errors="replace")
            installdir = _vdf_values(t, "installdir")[0]
            name = (_vdf_values(t, "name") or [installdir])[0]
            root = lib / "steamapps" / "common" / installdir
            if not root.is_dir():
                raise FileNotFoundError(f"{name}: Manifest vorhanden, aber Ordner fehlt: {root}")
            files = [(f"steamapps/common/{installdir}/{p}", s) for p, s in scan_dir(root)]
            return Source(name, lib, files, [acf],
                          note="Steam-Spiel: Disc dient als Installationsquelle, Steam-Konto bleibt nötig.")
    libs = steam_library_paths_all()
    raise FileNotFoundError(
        f"Steam-App {appid} ist nicht installiert (oder die Bibliothek ist nicht eingehängt).\n"
        f"Bekannte Bibliotheken: {', '.join(libs) or '–'}")


def folder_source(path: str | Path, name: str | None = None) -> Source:
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Ordner nicht gefunden: {root}")
    return Source(name or root.name, root, [(f"{root.name}/{p}", s) for p, s in scan_dir(root)])


# --------------------------------------------------------------------------- Aufteilung

def _cost(size: int) -> int:
    """Platz auf der Disc: auf Sektoren gerundet + Verzeichniseintrag."""
    return -(-size // SECTOR) * SECTOR + 256


def plan(src: Source, medium: Medium) -> list[Disc]:
    """Dateien in Originalreihenfolge verteilen; große Dateien füllen den Restplatz als Teile.
    Die Reihenfolge bleibt erhalten, damit das Restore Disc für Disc linear arbeiten kann."""
    cap = medium.usable - META_RESERVE
    discs = [Disc()]
    items = [(p.name, p.stat().st_size) for p in src.extra] + src.files
    for path, size in items:
        pieces: list[Piece] = []
        offset, remaining = 0, size
        while True:
            disc = discs[-1]
            free = cap - disc.used
            whole = min(remaining, SPLIT_MAX)
            if _cost(whole) <= free:
                take = whole
            elif remaining >= MIN_SPLIT and free - 256 >= MIN_SPLIT // 4:
                take = (free - 256) // SECTOR * SECTOR          # Restplatz mit einem Teil füllen
            else:
                discs.append(Disc())                           # kleine Datei → nächste Disc
                continue
            pieces.append(Piece(path, offset, take))
            disc.pieces.append(pieces[-1])
            disc.used += _cost(take)
            offset += take
            remaining -= take
            if remaining == 0:
                break
        if len(pieces) > 1:
            for i, pc in enumerate(pieces, 1):
                pc.part, pc.parts = i, len(pieces)
    return [d for d in discs if d.pieces]


def de(x: float, digits: int = 2) -> str:
    return f"{x:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def gb(n: int) -> str:
    return de(n / 1e9) + " GB"


def discs_needed(size: int, key: str) -> int:
    """Schnelle Schätzung ohne Dateiliste (für Übersichten)."""
    return max(1, -(-size // (MEDIA[key].usable - META_RESERVE)))


def report(src: Source, media_keys=("cd", "dvd", "dvd-dl"), detail: str | None = None) -> str:
    lines = [f"{src.name}", f"  Quelle: {src.root}", f"  Größe:  {gb(src.size)} in {len(src.files)} Dateien"]
    if src.note:
        lines.append(f"  Hinweis: {src.note}")
    lines.append("")
    results = {}
    for k in media_keys:
        m = MEDIA[k]
        discs = plan(src, m)
        results[k] = discs
        splits = sum(1 for d in discs for p in d.pieces if p.part == 1)
        lines.append(f"  {m.name:<17} {len(discs):>3} Disc(s)  ≈ {de(len(discs) * m.price):>5} €"
                     + (f"   ({splits} Datei(en) geteilt)" if splits else ""))
    best = recommend(results)
    lines += ["", f"  Empfehlung: {MEDIA[best].name} ({len(results[best])} Disc(s))"]

    if detail:
        lines += ["", f"  Aufteilung {MEDIA[detail].name}:"]
        for i, d in enumerate(results.get(detail) or plan(src, MEDIA[detail]), 1):
            fill = d.used / MEDIA[detail].usable * 100
            lines.append(f"    Disc {i}: {gb(d.used):>10}  ({de(fill, 1):>5} %)  {len(d.pieces)} Dateien/Teile")
    return "\n".join(lines)


def recommend(results: dict[str, list[Disc]]) -> str:
    """Billigste Variante, aber mehr als 6 Discs nur, wenn es nicht anders geht."""
    ok = {k: v for k, v in results.items() if len(v) <= 6} or results
    return min(ok, key=lambda k: (len(ok[k]) * MEDIA[k].price, len(ok[k])))
