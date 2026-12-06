# ChronoGit

**Turn any Git repository into an interactive 2.5D living city and time-travel through its architectural evolution.**

ChronoGit is a **zero-dependency** Python + HTML5 Canvas studio that transforms commit history, file churn, co-change coupling, and contributor activity into a navigable isometric metropolis. Every folder becomes a city district, every file rises as a 3D tower scaled by lines of code and commit touches, and every commit fires energy beams from an orbiting contributor constellation onto the buildings it shapes.

---

## Key Features

- **2.5D Isometric Code City** — Hierarchical squarified treemap layout groups directories into glowing districts and places files on deterministic plots with smooth height interpolation, free rotation (`Q` / `E` / `Shift+Drag`), pan, zoom, and accurate front-to-back building picking.
- **Time-Travel Commit Playback** — Scrub across repository history from Genesis to `HEAD`, play/pause (`Space`) at `1x`–`10x`, and watch towers rise, pulse, refactor, or demolish commit by commit.
- **Four Analytical Lenses**
  - **Stack**: Neon language palette (`.py`, `.java`, `.ts`, `.go`, `.rs`, etc.)
  - **Hotspots**: Thermal churn intensity (`churn × ln(1 + touches)`) to spot volatile modules
  - **Authors**: Color-coded by primary/latest contributor
  - **Recency**: Highlights actively evolving towers vs. dormant code
- **Co-Change Skybridges** — Click any building to reveal glowing skybridges linking files that frequently change together in the same commits.
- **Engineering Telemetry HUD** — Computes Architecture Health score, Bus Factor, Commit Rhythm (24h UTC histogram), Language skyline, and top Hotspots leaderboard.
- **Portable Single-File HTML Export** — Export any analyzed repository into a standalone `.html` snapshot with zero external dependencies—ready to share or host on GitHub Pages.
- **Zero External Dependencies** — Built purely on Python 3.11+ standard library + vanilla HTML/CSS/Canvas.

---

## Quick Start

Requires **Python 3.11+** and **Git** in your `PATH`.

```bash
# Clone the repository
git clone https://github.com/SudhanshuSharma1506/chronogit.git
cd chronogit

# Launch the interactive Studio UI on the current repo (or pass any local repo path)
python -m chronogit .
python -m chronogit /path/to/any/git-repo
```

Optional editable install for the `chronogit` CLI command:

```bash
pip install -e .
chronogit /path/to/any/git-repo
```

---

## CLI Commands

```bash
# 1. Start the interactive web studio (default command)
python -m chronogit serve /path/to/repo --port 8765

# 2. Print terminal telemetry & top hotspots (or JSON for pipelines)
python -m chronogit analyze /path/to/repo
python -m chronogit analyze /path/to/repo --json

# 3. Export a self-contained interactive HTML snapshot
python -m chronogit export /path/to/repo -o city-snapshot.html
```

---

## Architecture

```text
chronogit/
├── git_parser.py   # Chronological git log + numstat + rename normalization + repo discovery
├── layout.py       # Hierarchical squarified treemap for non-overlapping districts & plots
├── analyzer.py     # Timeline events, hotspot scoring, co-change couplings, bus factor & health
├── exporter.py     # Bundles UI + JSON snapshot into a portable standalone HTML file
├── server.py       # Threaded HTTP server exposing /api/analyze, /api/export, and static assets
├── cli.py          # Subcommands: serve, analyze, export
└── web/
    ├── index.html  # Studio HUD, telemetry drawer & time-travel dock
    ├── styles.css  # Dark glassmorphic cockpit styling
    └── app.js      # 2.5D isometric projection, painter's sort, beams, skybridges & picking
```

---

## Studio Controls

| Action | Input |
| :--- | :--- |
| Pan city | Left-drag |
| Orbit / Rotate camera | `Shift + Drag` or `Q` / `E` |
| Zoom | Mouse wheel |
| Inspect building & skybridges | Click any tower |
| Play / Pause time-travel | `Space` |
| Step commit back / forward | `←` / `→` |
| Reset camera | `R` |

---

## Running Tests

```bash
python -m unittest discover -s tests -v
```

---

## License

MIT License — see [LICENSE](LICENSE).
