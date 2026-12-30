# gamecase: DVD covers for Steam, GOG and itch.io games

[Deutsch](README.md) | **English**

Creates print-ready inserts for **standard DVD cases (Amaray, 273 × 183 mm, 14 mm spine)**
and **disc labels (Ø 120 mm)**, fully automatically from store data:

- **Front:** portrait cover of the game, "PC DVD-ROM" banner, store, USK age rating
- **Spine:** game title (EU reading direction), PC logo, number of DVDs, store
- **Back:** game logo, description, 3 screenshots, features, minimum system requirements,
  developer/publisher/release/languages, USK rating, QR code to the store page
- **Disc label:** key art, logo, "Disc 1 of 3", centre hole left clear

![Example: front, spine and disc label for Jumper Chicken from itch.io](docs/img/beispiel.png)

## Installation

Python ≥ 3.10.

```bash
git clone https://github.com/bonbon08/gamecase.git
cd gamecase
pip install -r requirements.txt     # Pillow, requests, reportlab
```

## Graphical interface

```bash
python -m gamecase gui
```

This opens `http://127.0.0.1:8765` in the browser. There you can:

- search Steam, GOG and itch.io
- select a game (cover, description, cover resolution)
- set the medium, number of discs, case and language
- create the cover and view the preview, disc labels, print PDF and downloads

A gallery at the bottom shows all covers created so far. For installed Steam games the required
number of discs is suggested automatically.
Direct links: `?q=hollow knight` or `?game=steam:367520`. The GUI only runs locally and needs no
extra packages. Options: `--port`, `--no-browser`.

## Command line

```bash
# Search for a game (shows IDs) on Steam, GOG and itch.io
python -m gamecase search hollow knight
python -m gamecase search --store gog witcher 3
python -m gamecase search --store itch a short hike

# Build a cover by ID, name or store URL
python -m gamecase make steam:1145360 --lang en
python -m gamecase make "gog:Baldur's Gate 3" --discs 3
python -m gamecase make itch:adamgryu/a-short-hike
python -m gamecase make https://store.steampowered.com/app/367520/Hollow_Knight/

# Many at once from a list (see spiele.txt)
python -m gamecase make -f spiele.txt
```

Use `--lang en` for English texts and store data. Output for each game goes to
`output/<store>-<id>-<name>/`:

| File | Contents |
|---|---|
| `druck.pdf` | Page 1: insert at original size on A4 landscape with crop and fold marks. After that: disc labels (2 per A4 page) |
| `inlay.png` | insert with 3 mm bleed, 300 dpi (for a copy shop or your own editing) |
| `discN.png` | disc label, 300 dpi, transparent outside and in the centre |

**Printing:** print the PDF at "Actual size / 100 %" (not "Fit to page"), cut along the crop marks
and slide it into the clear sleeve of the case. 120–160 g/m² paper, matt or satin, looks best.

### Options

| Option | Effect |
|---|---|
| `--discs N` | number of discs (spine and "Disc x of N" labels) |
| `--media cd` | "CD-ROM" / "2 CDs" instead of DVD (`dvd`, `dvd-dl`) |
| `--spine 9` / `--spine 7` | for slim cases |
| `--spine-dir down` | spine title from top to bottom (US style) |
| `--cover image.jpg` | use your own front cover |
| `--title "…"` | override the title |
| `--no-banner` | without the "PC DVD-ROM" banner |
| `--no-front-age` | USK rating on the back only |
| `--no-disc` | no disc labels |
| `--lang en` | English texts and store data |
| `-o folder` | output folder other than `output/` |

In the list file you can set `discs=N`, `media=cd`, `title="…"` and `cover=path` on each line.

### Planning how many discs you need

```bash
python -m gamecase iso list                      # all installed Steam games: size, #CD/#DVD/#DL
python -m gamecase iso list --fits cd            # only games that fit on one CD
python -m gamecase iso list --fits cd --max-discs 3   # … or on at most three CDs
python -m gamecase iso plan "steam:Hollow Knight"   # cost, recommendation, split per disc
python -m gamecase iso plan --source ~/Downloads/GOG/witcher3 --media dvd-dl
```

This only reads and changes nothing. Steam libraries are found automatically, including on other
drives if they are mounted. Building and burning the ISOs is planned in
[`ISO-KONZEPT.md`](ISO-KONZEPT.md) (German).

### itch.io

itch.io has no open search API, so the store pages are read instead (title, description, screenshots,
genre, tags, platforms, languages). If the game is also on Steam (via the link on the itch page or a
matching title), the better Steam artwork is used. Otherwise the front gets its own layout for
landscape covers, with the cover as a picture and the title below it. Pixel art is enlarged with sharp
edges. Instead of system requirements, the back shows technical details (platforms, input, engine).

### Better cover resolution (optional)

Steam usually only provides portrait covers at 600 × 900 px (about 115 dpi at print size: acceptable but
slightly soft). GOG provides only 342 × 482 px, so for GOG games the tool automatically uses the Steam
artwork if the game exists there too.

For sharper results, use a free [SteamGridDB](https://www.steamgriddb.com/profile/preferences/api) API key.
The tool then loads 1024 × 1536 covers:

```bash
export STEAMGRIDDB_API_KEY=your_key
```

Downloaded data is stored in `cache/` (safe to delete at any time).

## Use via MCP (Claude and others)

`python -m gamecase mcp` starts an MCP server over stdio, without extra packages.

| Tool | Function |
|---|---|
| `search_games` | search Steam/GOG/itch.io → IDs |
| `game_info` | show the metadata that would go on the cover (including cover source and resolution) |
| `make_cover` | create PDF/PNGs (all options as in the CLI) and return a preview |
| `list_covers` | list the covers created |
| `iso_list` | installed Steam games with disc requirements (filters: fits on N CDs/DVDs, name) |
| `iso_plan` | disc plan for a game or folder |

**Claude Code:** the `.mcp.json` in the repository is detected automatically when Claude Code is started
in this folder (confirm once). To make it available everywhere:

```bash
claude mcp add --scope user gamecase --env PYTHONPATH=/path/to/gamecase \
    -- python3 -m gamecase mcp
```

**Claude Desktop / other clients:** `command: python3`, `args: ["-m", "gamecase", "mcp"]`,
`env: {"PYTHONPATH": "/path/to/gamecase"}`.

Then ask, for example: *"Make me a DVD cover for Hollow Knight from GOG, 2 discs."*

## Notes

- Intended for **private backup copies of games you own**. Cover artwork, logos and screenshots belong to
  their respective rights holders and are loaded from the stores at run time. They are not part of this
  repository. Please do not sell or redistribute the covers you create.
- No copy protection is circumvented.
- Steam, GOG and itch.io are trademarks of their respective owners. This project is not affiliated with them.

## License

[MIT](LICENSE)
