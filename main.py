import csv
import io
import json
import mimetypes
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from config import HOST, PORT
from simulator import Simulator

try:
    from flask import Flask, jsonify, request, send_file, send_from_directory
except ModuleNotFoundError:
    Flask = None

ROOT = Path(__file__).parent
sim = Simulator()


def csv_data():
    data = sim.export_data()
    rows = data["completed_runs"] + [data["current_run"]]
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def change(path, data):
    if path == "/api/add":
        ok = sim.add_plane(data.get("condition", "Normal Aircraft"))
        return {"ok": ok, "state": sim.state(), "error": sim.last_error if not ok else ""}
    if path == "/api/depart":
        ok = sim.depart_plane()
        return {"ok": ok, "state": sim.state(), "error": sim.last_error if not ok else ""}
    if path == "/api/speed":
        return {"ok": sim.set_speed(data.get("speed")), "state": sim.state()}
    if path == "/api/automation" and isinstance(data.get("enabled"), bool):
        ok = sim.set_automation(data["enabled"])
        return {"ok": ok, "state": sim.state()}
    if path == "/api/pause" and isinstance(data.get("paused"), bool):
        sim.set_paused(data["paused"])
        return {"ok": True, "state": sim.state()}
    if path == "/api/reset":
        if data.get("confirmed") is not True:
            return {"ok": False, "state": sim.state(), "error": "Reset confirmation required."}
        sim.reset()
        return {"ok": True, "state": sim.state()}
    if path == "/api/modify":
        ok = sim.modify(data.get("action"), data)
        return {"ok": ok, "state": sim.state(), "error": sim.last_error if not ok else ""}
    if path == "/api/manual":
        ok = sim.manual_action(data)
        return {"ok": ok, "state": sim.state(), "error": sim.last_error if not ok else ""}
    if path == "/api/advice":
        ok = sim.ask_ai(data.get("id"))
        return {"ok": ok, "state": sim.state(), "error": sim.last_error if not ok else ""}
    if path == "/api/advice/accept":
        ok = sim.accept_advice()
        return {"ok": ok, "state": sim.state(), "error": sim.last_error if not ok else ""}
    if path == "/api/advice/reject":
        ok = sim.reject_advice()
        return {"ok": ok, "state": sim.state(), "error": sim.last_error if not ok else ""}
    if path == "/api/replay":
        if data.get("confirmed") is not True:
            return {"ok": False, "state": sim.state(), "error": "Replay confirmation required."}
        ok = sim.replay(data.get("scenario"), data.get("mode"))
        return {"ok": ok, "state": sim.state(), "error": sim.last_error if not ok else ""}
    return {"ok": False}


if Flask:
    app = Flask(__name__, static_folder="dashboard", static_url_path="/dashboard")

    @app.get("/")
    def index():
        return send_from_directory(ROOT / "dashboard", "index.html")

    @app.get("/api/state")
    def state():
        return jsonify(sim.state())

    @app.post("/api/<path:name>")
    def change_route(name):
        return jsonify(change("/api/" + name, request.get_json(silent=True) or {}))

    @app.get("/api/results.csv")
    def results():
        return app.response_class(csv_data(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=aeroguard_results.csv"})

    @app.get("/api/results.json")
    def json_results():
        return app.response_class(json.dumps(sim.export_data(), indent=2), mimetype="application/json", headers={"Content-Disposition": "attachment; filename=aeroguard_results.json"})

    @app.get("/research/paper")
    def paper():
        p = ROOT / "research" / "research_paper.pdf"
        if not p.is_file():
            return jsonify({"error": "Research paper not found"}), 404
        return send_file(p, as_attachment=True, download_name="AeroGuard_AI_Research_Paper.pdf")


class LocalHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def send_data(self, data, kind="application/json", status=200, download=""):
        body = data.encode("utf-8") if isinstance(data, str) else data
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        if download:
            self.send_header("Content-Disposition", "attachment; filename=" + download)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if self.path == "/api/state":
            return self.send_data(json.dumps(sim.state()))
        if self.path == "/api/results.csv":
            return self.send_data(csv_data(), "text/csv", download="aeroguard_results.csv")
        if self.path == "/api/results.json":
            return self.send_data(json.dumps(sim.export_data(), indent=2), download="aeroguard_results.json")
        if self.path == "/research/paper":
            p = ROOT / "research" / "research_paper.pdf"
            return self.send_data(p.read_bytes(), "application/pdf") if p.is_file() else self.send_data('{}', status=404)
        files = {"/": "index.html", "/dashboard/index.html": "index.html", "/dashboard/style.css": "style.css", "/dashboard/script.js": "script.js"}
        if self.path in files:
            p = ROOT / "dashboard" / files[self.path]
            return self.send_data(p.read_bytes(), mimetypes.guess_type(p)[0] or "text/plain")
        self.send_data('{}', status=404)

    def do_POST(self):
        try:
            n = min(int(self.headers.get("Content-Length", 0)), 1000000)
            data = json.loads(self.rfile.read(n)) if n else {}
            if not isinstance(data, dict):
                data = {}
        except (ValueError, json.JSONDecodeError):
            data = {}
        result = change(self.path, data)
        self.send_data(json.dumps(result), status=200 if result["ok"] else 400)


if __name__ == "__main__":
    url = f"http://{HOST}:{PORT}"
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    if Flask:
        app.run(host=HOST, port=PORT, debug=False, threaded=True)
    else:
        ThreadingHTTPServer((HOST, PORT), LocalHandler).serve_forever()
