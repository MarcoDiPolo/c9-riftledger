"""Zero-dependency local HTTP workbench for C9 RiftLedger."""

from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .catalog import LoLCatalog
from .draft import evaluate_fearless_draft
from .engine import analyze_lol_series, build_how_to_win_brief

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _send_json(handler: BaseHTTPRequestHandler, payload: Any, status: int = 200) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def make_handler(catalog: LoLCatalog) -> type[BaseHTTPRequestHandler]:
    series_cache: dict[str, dict[str, Any]] = {}

    class RiftLedgerHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path in ("/", "/index.html"):
                html = (STATIC_DIR / "index.html").read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return

            if path == "/api/summary":
                _send_json(self, catalog.summary())
                return

            if path == "/api/series":
                local_only = qs.get("local", ["0"])[0] in ("1", "true", "yes")
                c9_only = qs.get("cloud9", ["0"])[0] in ("1", "true", "yes")
                _send_json(self, {"series": catalog.list_series(local_only=local_only, cloud9_only=c9_only)[:80]})
                return

            if path == "/api/teams":
                _send_json(self, {"teams": catalog.list_teams(min_games=5)})
                return

            if path == "/api/champions":
                champs = sorted(
                    (
                        {
                            "champion": c,
                            "games": st["games"],
                            "wins": st["wins"],
                            "win_rate": round(st["wins"] / st["games"], 4) if st["games"] else 0.0,
                        }
                        for c, st in catalog.champion_stats.items()
                    ),
                    key=lambda x: (-x["games"], x["champion"]),
                )
                _send_json(self, {"champions": champs})
                return

            if path.startswith("/api/series/"):
                parts = path.strip("/").split("/")
                if len(parts) >= 3:
                    sid = parts[2]
                    try:
                        if sid not in series_cache:
                            series_cache[sid] = analyze_lol_series(sid, catalog)
                        analysis = series_cache[sid]
                        if len(parts) == 4 and parts[3] == "brief":
                            brief = build_how_to_win_brief(analysis).encode("utf-8")
                            self.send_response(HTTPStatus.OK)
                            self.send_header("Content-Type", "text/markdown; charset=utf-8")
                            self.send_header("Content-Length", str(len(brief)))
                            self.end_headers()
                            self.wfile.write(brief)
                            return
                        _send_json(self, analysis)
                        return
                    except (ValueError, FileNotFoundError) as exc:
                        _send_json(self, {"error": str(exc)}, status=404)
                        return

            _send_json(self, {"error": "Not found"}, status=404)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/draft/evaluate":
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8"))
                    res = evaluate_fearless_draft(
                        catalog=catalog,
                        blue_team_id=str(payload.get("blue_team_id", "")),
                        red_team_id=str(payload.get("red_team_id", "")),
                        game_number=int(payload.get("game_number", 1)),
                        fearless_locked=payload.get("fearless_locked") or [],
                        blue_picks=payload.get("blue_picks") or [],
                        red_picks=payload.get("red_picks") or [],
                        bans=payload.get("bans") or [],
                    )
                    _send_json(self, res)
                except Exception as exc:
                    _send_json(self, {"error": str(exc)}, status=400)
                return

            _send_json(self, {"error": "Not found"}, status=404)

    return RiftLedgerHandler


def run_server(catalog: LoLCatalog, host: str = "127.0.0.1", port: int = 8766) -> None:
    server = ThreadingHTTPServer((host, port), make_handler(catalog))
    print(f"C9 RiftLedger running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
