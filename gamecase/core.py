"""Gemeinsame Logik für CLI und MCP-Server: ein Spiel auflösen und alle Dateien erzeugen."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import stores
from .pdfout import write_pdf
from .render import CaseSpec, render_disc, render_inlay

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "output"
STORES = ("steam", "gog", "itch")


@dataclass
class Options:
    discs: int = 1
    media: str = "dvd"              # "cd" | "dvd" | "dvd-dl"
    spine: float = 14.0
    spine_up: bool = True
    lang: str = "de"
    banner: bool = True
    front_age: bool = True
    disc_labels: bool = True
    title: str | None = None
    cover: str | None = None
    out: Path = DEFAULT_OUT


@dataclass
class Result:
    game: stores.Game
    folder: Path
    files: list[Path] = field(default_factory=list)
    warning: str = ""


def slug(s: str) -> str:
    s = re.sub(r"[^\w\s-]", "", s, flags=re.U).strip().lower()
    return re.sub(r"[\s_-]+", "-", s)[:60] or "game"


def search(term: str, store: str = "all", lang: str = "de") -> dict[str, list[tuple[str, str]]]:
    out = {}
    for st in (STORES if store == "all" else (store,)):
        try:
            out[st] = stores.SEARCH[st](term, lang)
        except Exception as e:  # noqa: BLE001 – ein Store-Ausfall soll die anderen nicht blockieren
            out[st] = [("", f"Fehler: {e}")]
    return out


def build(spec: str, opt: Options, log=print) -> Result:
    g = stores.resolve(spec, opt.lang, log=log)
    if opt.cover:
        g.cover, g.cover_source = Image.open(Path(opt.cover).expanduser()), opt.cover
    title = opt.title or g.title

    case = CaseSpec(spine=opt.spine)
    inlay = render_inlay(g, case, discs=opt.discs, lang=opt.lang, banner=opt.banner,
                         spine_up=opt.spine_up, title=title, front_age=opt.front_age,
                         media=opt.media)
    labels = [render_disc(g, i + 1, opt.discs, opt.lang, title, opt.media) for i in range(opt.discs)] if opt.disc_labels else []

    folder = Path(opt.out) / f"{g.store}-{g.id}-{slug(title)}"
    folder.mkdir(parents=True, exist_ok=True)
    res = Result(g, folder)
    inlay.save(folder / "inlay.png", dpi=(300, 300))
    res.files.append(folder / "inlay.png")
    for old in folder.glob("disc*.png"):        # alte Labels bei geänderter Disc-Anzahl entfernen
        old.unlink()
    for i, lab in enumerate(labels, 1):
        lab.save(folder / f"disc{i}.png", dpi=(300, 300))
        res.files.append(folder / f"disc{i}.png")
    write_pdf(folder / "druck.pdf", title, inlay, case, labels)
    res.files.insert(0, folder / "druck.pdf")

    if g.cover is None:
        res.warning = "Kein Cover gefunden – eigenes Bild mit cover/--cover angeben."
    elif max(g.cover.width, g.cover.height) < 700:
        res.warning = (f"Cover nur {g.cover.width}×{g.cover.height}px (Quelle: {g.cover_source}) – wird unscharf; "
                       f"besser eigenes Bild angeben oder STEAMGRIDDB_API_KEY setzen.")
    return res


def preview(res: Result, width: int = 1200) -> Image.Image:
    img = Image.open(res.folder / "inlay.png")
    return img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
