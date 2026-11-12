"""Metadaten + Artwork von Steam und GOG holen (mit lokalem Cache)."""
from __future__ import annotations

import difflib
import hashlib
import html
import io
import json
import os
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

import requests
from PIL import Image

CACHE = Path(__file__).resolve().parent.parent / "cache"
UA = {"User-Agent": "gamecase/1.0 (private DVD cover generator)"}
STEAM_CDN = "https://shared.steamstatic.com/store_item_assets/"

class GameNotFound(Exception):
    pass


LANG = {
    "de": dict(steam="german", cc="DE", gog="de-DE"),
    "en": dict(steam="english", cc="US", gog="en-US"),
}


LANG_DE = {
    "English": "Englisch", "German": "Deutsch", "French": "Französisch", "Spanish": "Spanisch",
    "Italian": "Italienisch", "Polish": "Polnisch", "Russian": "Russisch", "Japanese": "Japanisch",
    "Korean": "Koreanisch", "Chinese Simplified": "Chinesisch (vereinfacht)",
    "Chinese Traditional": "Chinesisch (traditionell)", "Portuguese": "Portugiesisch",
    "Portuguese (Brazilian)": "Portugiesisch (Brasilien)", "Latin American Spanish": "Spanisch (Lateinamerika)",
    "Turkish": "Türkisch", "Czech": "Tschechisch", "Hungarian": "Ungarisch", "Dutch": "Niederländisch",
    "Swedish": "Schwedisch", "Danish": "Dänisch", "Finnish": "Finnisch", "Norwegian": "Norwegisch",
    "Ukrainian": "Ukrainisch", "Arabic": "Arabisch", "Thai": "Thailändisch", "Greek": "Griechisch",
    "Romanian": "Rumänisch", "Bulgarian": "Bulgarisch", "Vietnamese": "Vietnamesisch",
}


@dataclass
class Game:
    store: str                      # "steam" | "gog" | "itch"
    id: str
    title: str
    description: str = ""
    developers: list[str] = field(default_factory=list)
    publishers: list[str] = field(default_factory=list)
    release: str = ""
    genres: list[str] = field(default_factory=list)
    features: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    requirements: list[tuple[str, str]] = field(default_factory=list)
    age: int | None = None          # USK-Altersfreigabe, falls bekannt
    age_is_usk: bool = False
    store_url: str = ""
    cover: Image.Image | None = None        # Hochkant-Cover (2:3)
    background: Image.Image | None = None   # Breites Key-Art
    logo: Image.Image | None = None         # Transparentes Logo
    screenshots: list[Image.Image] = field(default_factory=list)
    cover_source: str = ""
    requirements_title: str = ""    # Überschrift der Technik-Box (leer = Systemanforderungen)


# --------------------------------------------------------------------------- HTTP

def _cache_path(url: str, suffix: str) -> Path:
    CACHE.mkdir(exist_ok=True)
    return CACHE / (hashlib.sha1(url.encode()).hexdigest() + suffix)


def _get(url: str) -> requests.Response:
    """GET mit kurzem Backoff bei 429 (itch.io limitiert schnell)."""
    for wait in (0, 2, 5, 10):
        if wait:
            time.sleep(wait)
        r = requests.get(url, headers=UA, timeout=30)
        if r.status_code != 429:
            return r
    return r


def get_json(url: str, cache: bool = True):
    p = _cache_path(url, ".json")
    if cache and p.exists():
        return json.loads(p.read_text())
    r = _get(url)
    r.raise_for_status()
    data = r.json()
    p.write_text(json.dumps(data))
    return data


def get_html(url: str, cache: bool = True) -> str:
    p = _cache_path(url, ".html")
    if cache and p.exists():
        return p.read_text()
    r = _get(url)
    if r.status_code == 404:
        raise GameNotFound(f"Seite nicht gefunden: {url}")
    r.raise_for_status()
    p.write_text(r.text)
    return r.text


def get_image(url: str | None) -> Image.Image | None:
    if not url:
        return None
    if url.startswith("//"):
        url = "https:" + url
    p = _cache_path(url, ".img")
    if not p.exists():
        try:
            r = _get(url)
        except requests.RequestException:
            return None
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image"):
            return None
        p.write_bytes(r.content)
    try:
        img = Image.open(io.BytesIO(p.read_bytes()))
        img.load()
        return img
    except Exception:
        return None


def strip_html(s: str) -> str:
    s = re.sub(r"<br\s*/?>|</p>|</li>|</h\d>", "\n", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def norm_title(s: str) -> str:
    s = s.lower().replace("—", "-").replace("–", "-")
    s = re.sub(r"(game of the year|goty|definitive|deluxe|complete|enhanced|remastered|edition)", "", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def first_sentences(text: str, limit: int = 700) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[: end + 1] if end > limit * 0.4 else cut.rsplit(" ", 1)[0] + " …"


# --------------------------------------------------------------------------- Steam

def steam_search(term: str, lang: str = "de") -> list[tuple[str, str]]:
    L = LANG[lang]
    q = urllib.parse.quote(term)
    d = get_json(f"https://store.steampowered.com/api/storesearch/?term={q}&l={L['steam']}&cc={L['cc']}", cache=False)
    return [(str(i["id"]), i["name"]) for i in d.get("items", []) if i.get("type") == "app"]


def _steam_assets(appid: str, lang: str) -> dict[str, str]:
    L = LANG[lang]
    inp = json.dumps({"ids": [{"appid": int(appid)}],
                      "context": {"language": L["steam"], "country_code": L["cc"]},
                      "data_request": {"include_assets": True}})
    d = get_json("https://api.steampowered.com/IStoreBrowseService/GetItems/v1?input_json="
                 + urllib.parse.quote(inp))
    try:
        a = d["response"]["store_items"][0]["assets"]
    except (KeyError, IndexError):
        return {}
    fmt = a.get("asset_url_format", f"steam/apps/{appid}/${{FILENAME}}")
    return {k: STEAM_CDN + fmt.replace("${FILENAME}", v)
            for k, v in a.items() if isinstance(v, str) and "." in v and k != "asset_url_format"}


def steam_art(appid: str, lang: str = "de") -> tuple[Image.Image | None, Image.Image | None, Image.Image | None]:
    """(Cover, Hintergrund, Logo) für eine Steam-App."""
    a = _steam_assets(appid, lang)
    base = f"{STEAM_CDN}steam/apps/{appid}/"
    cover = (get_image(a.get("library_capsule_2x")) or get_image(a.get("library_capsule"))
             or get_image(base + "library_600x900_2x.jpg") or get_image(base + "library_600x900.jpg"))
    bg = (get_image(a.get("library_hero_2x")) or get_image(a.get("library_hero"))
          or get_image(base + "library_hero.jpg") or get_image(a.get("raw_page_background")))
    logo = get_image(base + "logo_2x.png") or get_image(base + "logo.png")
    return cover, bg, logo


def _steam_requirements(raw) -> list[tuple[str, str]]:
    if not isinstance(raw, dict):
        return []
    out = []
    for li in re.findall(r"<li>(.*?)</li>", raw.get("minimum", ""), flags=re.S):
        txt = strip_html(li).replace("\n", " ")
        if ":" in txt:
            k, v = txt.split(":", 1)
            k = k.replace("*", "").strip()
            if v.strip():
                out.append((k, v.strip()))
    return out


def steam_game(appid: str, lang: str = "de") -> Game:
    L = LANG[lang]
    d = get_json(f"https://store.steampowered.com/api/appdetails?appids={appid}&l={L['steam']}&cc={L['cc']}")
    entry = d.get(str(appid), {})
    if not entry.get("success"):
        raise GameNotFound(f"Steam-App {appid} nicht gefunden.")
    x = entry["data"]

    langs = (x.get("supported_languages") or "").split("<br>")[0]
    langs = [l.strip() for l in strip_html(langs).replace("*", "").split(",") if l.strip()]

    age, is_usk = None, False
    usk = (x.get("ratings") or {}).get("usk") or {}
    if str(usk.get("rating", "")).isdigit():
        age, is_usk = int(usk["rating"]), True
    elif str(x.get("required_age", "0")).isdigit() and int(x.get("required_age", 0)) > 0:
        age = int(x["required_age"])

    g = Game(
        store="steam", id=str(appid), title=x["name"],
        description=first_sentences(strip_html(x.get("short_description", ""))),
        developers=x.get("developers", []), publishers=x.get("publishers", []),
        release=(x.get("release_date") or {}).get("date", ""),
        genres=[i["description"] for i in x.get("genres", [])],
        features=[i["description"] for i in x.get("categories", [])],
        languages=langs, requirements=_steam_requirements(x.get("pc_requirements")),
        age=age, age_is_usk=is_usk,
        store_url=f"https://store.steampowered.com/app/{appid}/",
    )
    g.cover, g.background, g.logo = steam_art(appid, lang)
    g.cover_source = "Steam"
    if (hi := steamgriddb_cover("steam", appid)):
        g.cover, g.cover_source = hi, "SteamGridDB"
    for s in x.get("screenshots", [])[:3]:
        if (img := get_image(s.get("path_full"))):
            g.screenshots.append(img)
    if g.background is None:
        g.background = get_image(x.get("background_raw")) or get_image(x.get("header_image"))
    return g


def find_on_steam(title: str, lang: str = "de") -> str | None:
    """Steam-AppID desselben Spiels (für besseres Artwork), nur bei sehr ähnlichem Titel."""
    try:
        hits = steam_search(re.split(r"\s+[—–-]\s+", title)[0], lang)[:8]
    except requests.RequestException:
        return None
    if not hits:
        return None
    sid, name = best_match(title, hits)
    return sid if difflib.SequenceMatcher(None, norm_title(name), norm_title(title)).ratio() > 0.85 else None


# --------------------------------------------------------------------------- SteamGridDB (optional)

def steamgriddb_cover(platform: str, gid: str) -> Image.Image | None:
    """Hochauflösendes 2:3-Cover (1024x1536) von SteamGridDB, falls STEAMGRIDDB_API_KEY gesetzt ist."""
    key = os.environ.get("STEAMGRIDDB_API_KEY")
    if not key:
        return None
    url = (f"https://www.steamgriddb.com/api/v2/grids/{platform}/{gid}"
           "?dimensions=1024x1536&types=static&nsfw=false&humor=false")
    p = _cache_path(url, ".json")
    try:
        if p.exists():
            data = json.loads(p.read_text())
        else:
            r = requests.get(url, headers={**UA, "Authorization": f"Bearer {key}"}, timeout=30)
            if r.status_code != 200:
                return None
            data = r.json()
            p.write_text(json.dumps(data))
    except (requests.RequestException, ValueError):
        return None
    grids = sorted(data.get("data") or [], key=lambda x: (-x.get("score", 0), -x.get("upvotes", 0)))
    for grid in grids[:3]:
        if (img := get_image(grid.get("url"))):
            return img
    return None


# --------------------------------------------------------------------------- GOG

def gog_search(term: str, lang: str = "de") -> list[tuple[str, str]]:
    q = urllib.parse.quote(f"like:{term}")
    d = get_json(f"https://catalog.gog.com/v1/catalog?query={q}&limit=10&order=desc:score"
                 f"&productType=in:game,pack&locale={LANG[lang]['gog']}", cache=False)
    return [(str(p["id"]), p["title"]) for p in d.get("products", [])][:10]


def gog_game(gid: str, lang: str = "de") -> Game:
    d = get_json(f"https://api.gog.com/v2/games/{gid}?locale={LANG[lang]['gog']}")
    if "_embedded" not in d:
        raise GameNotFound(f"GOG-Produkt {gid} nicht gefunden.")
    e, links = d["_embedded"], d["_links"]
    prod = e.get("product", {})

    reqs: list[tuple[str, str]] = []
    for os_ in e.get("supportedOperatingSystems", []):
        if os_["operatingSystem"]["name"] != "windows":
            continue
        for sr in os_.get("systemRequirements", []):
            if sr.get("type") == "minimum":
                reqs = [(r["name"].rstrip(":"), r["description"]) for r in sr.get("requirements", [])]

    langs = sorted({l["_embedded"]["language"]["name"] for l in e.get("localizations", [])})
    if lang == "de":
        langs = sorted(LANG_DE.get(l, l) for l in langs)
    usk = e.get("uskRating") or {}
    shots = []
    for s in e.get("screenshots", [])[:3]:
        tpl = s["_links"]["self"]["href"]
        shots.append(tpl.replace("{formatter}", "1600"))

    g = Game(
        store="gog", id=str(gid), title=prod.get("title", ""),
        description=first_sentences(strip_html(d.get("description", ""))),
        developers=[x["name"] for x in e.get("developers", [])],
        publishers=[(e.get("publisher") or {}).get("name", "")] if e.get("publisher") else [],
        release=(prod.get("globalReleaseDate") or "")[:10],
        genres=[t["name"] for t in e.get("tags", [])][:4],
        features=[f["name"] for f in e.get("features", [])],
        languages=langs, requirements=reqs,
        age=usk.get("ageRating"), age_is_usk=bool(usk),
        store_url=links.get("store", {}).get("href", "https://www.gog.com"),
    )
    if g.release and re.match(r"\d{4}-\d\d-\d\d", g.release):
        y, m, dd = g.release.split("-")
        g.release = f"{dd}.{m}.{y}" if lang == "de" else g.release

    # GOG liefert Hochkant-Cover nur in 342x482 -> wenn möglich Steam-Artwork nehmen
    steam_match = find_on_steam(g.title, lang)
    if steam_match:
        g.cover, g.background, g.logo = steam_art(steam_match, lang)
        g.cover_source = f"Steam ({steam_match})"
        try:   # Steam-Kurzbeschreibung ist meist besser als GOGs Langtext-Anfang
            sx = get_json(f"https://store.steampowered.com/api/appdetails?appids={steam_match}"
                          f"&l={LANG[lang]['steam']}&cc={LANG[lang]['cc']}")[steam_match]["data"]
            g.description = first_sentences(strip_html(sx.get("short_description", ""))) or g.description
        except (requests.RequestException, KeyError):
            pass
    if g.cover is None:
        g.cover = get_image(links.get("boxArtImage", {}).get("href"))
        g.cover_source = "GOG (niedrige Auflösung!)"
    g.background = g.background or get_image(links.get("galaxyBackgroundImage", {}).get("href")) \
        or get_image(links.get("backgroundImage", {}).get("href"))
    g.logo = g.logo or get_image(links.get("logo", {}).get("href"))
    g.screenshots = [i for u in shots if (i := get_image(u))]
    if (hi := steamgriddb_cover("steam", steam_match) if steam_match else steamgriddb_cover("gog", gid)):
        g.cover, g.cover_source = hi, "SteamGridDB"
    return g


# --------------------------------------------------------------------------- itch.io

ITCH_URL = re.compile(r"https?://([\w-]+)\.itch\.io/([\w-]+)")


def itch_search(term: str, lang: str = "de") -> list[tuple[str, str]]:
    """Treffer als ("autor/slug", Titel) – itch.io hat keine offene Such-API, daher HTML."""
    page = get_html("https://itch.io/search?q=" + urllib.parse.quote_plus(term), cache=False)
    out, seen = [], set()
    # itch.io mischt die Attribut-Reihenfolge – daher erst den Tag, dann href darin suchen
    for tag, title in re.findall(r'<a ([^>]*class="title game_link"[^>]*)>([^<]+)</a>', page):
        if not (m := ITCH_URL.search(tag)):
            continue
        key = f"{m.group(1)}/{m.group(2)}"
        if key not in seen:
            seen.add(key)
            out.append((key, html.unescape(title)))
    return out[:10]


def _itch_info_table(page: str) -> dict[str, str]:
    m = re.search(r'<div class="game_info_panel_widget.*?<table>(.*?)</table>', page, re.S)
    rows = {}
    for k, v in re.findall(r"<tr><td>(.*?)</td><td>(.*?)</td></tr>", m.group(1) if m else "", re.S):
        rows[strip_html(k)] = v
    return rows


def itch_game(path: str, lang: str = "de") -> Game:
    """path = "autor/slug" """
    author, _, slug = path.partition("/")
    url = f"https://{author}.itch.io/{slug}"
    page = get_html(url)
    info = _itch_info_table(page)

    def meta(prop):
        tag = re.search(rf'<meta [^>]*(?:property|name)="{re.escape(prop)}"[^>]*>', page, re.I)
        m = tag and re.search(r'content="([^"]*)"', tag.group(0))
        return html.unescape(m.group(1)) if m else ""

    def links(key):
        return [strip_html(a) for a in re.findall(r"<a[^>]*>(.*?)</a>", info.get(key, ""))]

    title = re.search(r'<h1[^>]*class="game_title"[^>]*>(.*?)</h1>', page, re.S)
    title = strip_html(title.group(1)) if title else re.sub(r"\s+by\s+.*$", "",
                                                            strip_html(re.search(r"<title>(.*?)</title>", page).group(1)))
    gid = re.search(r"games/(\d+)", meta("itch:path")) or re.search(r'data-game_id="(\d+)"', page)

    desc_m = re.search(r'<div class="formatted_description user_formatted">(.*?)</div>', page, re.S)
    desc = strip_html(desc_m.group(1)) if desc_m else ""
    desc = first_sentences(desc.replace("\n", " "), 600) or meta("og:description")

    release = ""
    if (rd := re.search(r'<abbr title="([^"@]+)', info.get("Release date", "") or info.get("Published", ""))):
        release = rd.group(1).strip()

    reqs = []
    for key, label in (("Platforms", "Plattformen" if lang == "de" else "Platforms"),
                       ("Inputs", "Eingabe" if lang == "de" else "Input"),
                       ("Average session", "Spieldauer" if lang == "de" else "Session"),
                       ("Made with", "Engine")):
        if (v := links(key)):
            reqs.append((label, ", ".join(v)))

    langs = links("Languages")
    if lang == "de":
        langs = [LANG_DE.get(l, l) for l in langs]

    g = Game(
        store="itch", id=gid.group(1) if gid else slug, title=title,
        description=desc, developers=links("Author") or links("Authors") or [author],
        publishers=[], release=release,
        genres=links("Genre"), features=links("Tags")[:6] + links("Accessibility"),
        languages=langs, requirements=reqs, store_url=url,
        requirements_title="Technische Daten" if lang == "de" else "Technical details",
    )
    shots = re.search(r'class="screenshot_list"(.*?)</div>', page, re.S)
    urls = re.findall(r'<a [^>]*href="([^"]+)"', shots.group(1)) if shots else []
    g.screenshots = [i for u in urls[:3] if (i := get_image(u))]

    # Verlinkt die Seite auf Steam? Dann gibt es dort hochkantes Artwork in besserer Qualität.
    steam = re.search(r"store\.steampowered\.com/app/(\d+)", info.get("Links", ""))
    steam_id = steam.group(1) if steam else find_on_steam(title, lang)
    if steam_id:
        g.cover, g.background, g.logo = steam_art(steam_id, lang)
        g.cover_source = f"Steam ({steam_id})"
    if g.cover is None:
        g.cover = get_image(meta("og:image"))          # meist 630x500, also quer
        g.cover_source = "itch.io (Querformat)"
    if g.background is None:
        g.background = g.screenshots[0] if g.screenshots else g.cover
    return g


# --------------------------------------------------------------------------- Auflösen

def best_match(term: str, hits: list[tuple[str, str]]) -> tuple[str, str]:
    """Treffer, dessen Titel dem Suchbegriff am ähnlichsten ist (Store-Ranking ist oft unbrauchbar)."""
    t = norm_title(term)

    def score(h):
        n = norm_title(h[1])
        return (n == t, difflib.SequenceMatcher(None, t, n).ratio() + 0.3 * n.startswith(t))
    return max(hits, key=score)


SEARCH = {"steam": steam_search, "gog": gog_search, "itch": itch_search}


def resolve(spec: str, lang: str = "de", log=print) -> Game:
    """Akzeptiert steam:ID, gog:ID, itch:autor/slug, <store>:Name oder Store-URLs."""
    if m := ITCH_URL.search(spec):
        return itch_game(f"{m.group(1)}/{m.group(2)}", lang)
    if m := re.search(r"store\.steampowered\.com/app/(\d+)", spec):
        return steam_game(m.group(1), lang)
    if m := re.search(r"gog\.com/(?:\w\w/)?game/([\w-]+)", spec):
        term = m.group(1).replace("_", " ")
        hits = gog_search(term, lang)
        if not hits:
            raise GameNotFound(f"Nichts gefunden für {spec}")
        return gog_game(best_match(term, hits)[0], lang)
    store, _, rest = spec.partition(":")
    rest = rest.strip().strip("\"'")
    store = store.lower().replace("itch.io", "itch")
    if store not in SEARCH or not rest:
        raise GameNotFound(f"Unbekanntes Format: {spec!r} – erwartet z.B. steam:1145360, gog:\"The Witcher 3\" "
                           f"oder itch:adamgryu/a-short-hike")
    load = {"steam": steam_game, "gog": gog_game, "itch": itch_game}[store]
    if (store != "itch" and rest.isdigit()) or (store == "itch" and re.fullmatch(r"[\w-]+/[\w-]+", rest)):
        return load(rest, lang)
    hits = SEARCH[store](rest, lang)
    if not hits:
        raise GameNotFound(f"Kein {store}-Treffer für {rest!r}")
    gid, name = best_match(rest, hits)
    log(f"  → {store}:{gid}  {name}")
    return load(gid, lang)
