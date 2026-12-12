# C9 RiftLedger

Zero-dependency League of Legends macro scouting workbench and **Fearless Draft Organizer (Games 1–5)** with Summoner's Rift kill heatmaps, objective control comparison, empirical counter-strategy briefs, and player champion-pool squeeze tracking. Built for **Cloud9 x JetBrains: Sky's The Limit Hackathon 2026** (Category 2 — LoL).

## Interactive Judge Demo (No Install Required)
- **Live Synthetic Demo**: https://marcodipolo.github.io/c9-riftledger/
- Uses 100% fictional teams and synthetic telemetry (zero GRID data redistributed) so judges can test both the Macro Scouting tab (kill map, objective table, Markdown brief download) and the Fearless Draft Organizer (Games 1–5 champion locks, picks/bans, exploratory scenario gauge, pool squeeze alerts) directly in the browser.

## Run Locally on Official GRID Feeds
Requires **Python 3.14+** (uses stdlib `compression.zstd`, zero external runtime packages):
1. Obtain your authorized copy of the official hackathon dataset via https://cloud9.devpost.com/resources. Place `stl-hackathon-2026-grid-starter` beside this repository, or set `STL_DATA_DIR`.
2. Verify repository license hygiene:
   ```bash
   python -B -m riftledger check-compliance
   ```
3. Run synthetic unit tests (no GRID files required):
   ```bash
   python -B -m unittest discover -s tests -v
   ```
4. Launch the local interactive workbench:
   ```bash
   python -B -m riftledger serve --port 8766
   ```
   Open `http://127.0.0.1:8766` and select any locally available series.

## JetBrains Tooling
Inspected and refined with **JetBrains PyCharm 2026.3.0.2** (`.idea/` profile committed; `HtmlFormInputWithoutLabel` reduced from 5 warnings to 0). See [JETBRAINS.md](JETBRAINS.md).

## License & Data Notice
MIT License covers the original source code only. No GRID or tournament data, caches, exports, or credentials are bundled. Do not expose a local GRID-backed server to the public internet. Draft scenario estimates and ban comparisons are exploratory historical heuristics, not causal claims or calibrated predictions.
