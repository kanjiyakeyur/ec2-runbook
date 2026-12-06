"""
web_app.py - A small web page, on THIS laptop only, to see every product and run it.

Run:
    python web_app.py          -> opens http://127.0.0.1:8765 in your browser

How it works:
    Clicking "Run" starts the SAME script you use in the terminal (python main.py <config>)
    and streams its output into the page live. So the page and the terminal behave the same:
    config check, prod confirmation, stop at the first failure, SSH safety.

Security:
    * It listens on 127.0.0.1 only, so other computers on your Wi-Fi can't open it.
    * Every action needs a secret token that only this page knows (a new one on each start),
      so another website open in your browser can't press "Run" for you.
"""

import queue
import secrets
import signal
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from flask import Flask, Response, abort, jsonify, render_template, request

from config_loader import CONFIG_DIR, ConfigError, load_config

PORT = 8765                         # (5000 is taken by macOS AirPlay)
TOKEN = secrets.token_urlsafe(16)   # new on each start; only our page gets it
PROJECT_DIR = Path(__file__).parent

app = Flask(__name__)
run_lock = threading.Lock()         # only one run at a time
running = {"process": None}         # the main.py process that is running right now


@app.before_request
def only_this_laptop():
    if request.host not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
        abort(403)  # blocks "DNS rebinding" tricks by other websites
    if request.method == "POST" and request.headers.get("X-Token") != TOKEN:
        abort(403)  # only our own page knows the token


@app.get("/")
def index():
    return render_template("index.html", token=TOKEN)


@app.get("/api/products")
def products():
    """Every config in .server_config/, checked. A broken one is returned with its error."""
    result = []
    for name in config_names():
        try:
            config = load_config(name)
        except ConfigError as e:
            result.append({"name": name, "error": str(e)})
            continue
        result.append({
            "name": name,
            "product": config["product"],
            "environment": config["environment"],
            "servers": [
                {"label": s.get("name", s["instance_id"]), "instance_id": s["instance_id"],
                 "commands": s["commands"]}
                for s in config["instances"]
            ],
        })
    return jsonify(result)


@app.post("/api/run")
def run():
    """Start main.py for one config and stream its output live.
    Lines starting with "@@event" are status updates for the page; the last one says the exit code."""
    body = request.get_json(silent=True) or {}
    name = body.get("config")
    if name not in config_names():
        abort(404)  # only real config names: nothing else can be passed to the script
    servers = body.get("servers")  # positions (0, 1, ...) of the servers ticked on the page
    if not isinstance(servers, list) or not servers or not all(type(i) is int for i in servers):
        return "Choose at least one server.", 400
    if not run_lock.acquire(blocking=False):
        return "Another run is still going. Stop it or wait for it to finish.", 409

    try:
        process = subprocess.Popen(
            script_command(name, dry_run=bool(body.get("dry_run")), auto=body.get("mode") == "auto",
                           servers=servers),
            cwd=PROJECT_DIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE,  # a list: no shell involved
            stderr=subprocess.STDOUT, text=True, bufsize=1,
        )
    except OSError:
        run_lock.release()
        raise
    running["process"] = process

    # Read the script's output in the background, so we can also notice silence (see below).
    lines = queue.Queue()

    def read_output():
        for line in process.stdout:
            lines.put(line)
        lines.put(None)  # the script has ended

    threading.Thread(target=read_output, daemon=True).start()

    def stream():
        try:
            while True:
                try:
                    line = lines.get(timeout=5)
                except queue.Empty:
                    # Quiet for 5 s (e.g. waiting for your answer): send a tiny "ping",
                    # so we notice quickly if the browser tab was closed.
                    yield '@@event {"type": "ping"}\n'
                    continue
                if line is None:
                    break
                yield line
            yield f'@@event {{"type": "exit", "code": {process.wait()}}}\n'
        finally:  # ALWAYS runs: when the run ends, and also when the browser tab is closed mid-run
            if process.poll() is None:
                process.send_signal(signal.SIGINT)  # like Ctrl+C: main.py closes SSH cleanly
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
            running["process"] = None
            run_lock.release()

    return Response(stream(), mimetype="text/plain")


@app.post("/api/answer")
def answer():
    """The page's answer to a question the script asked (prod confirmation, "next server?")."""
    process = running["process"]
    text = str((request.get_json(silent=True) or {}).get("text", ""))[:200].replace("\n", " ")
    try:
        process.stdin.write(text + "\n")  # exactly like typing the answer and pressing Enter
        process.stdin.flush()
    except (AttributeError, BrokenPipeError, ValueError):  # nothing running / already finished
        return "Nothing is waiting for an answer.", 409
    return "OK"


@app.post("/api/stop")
def stop():
    """The page's Stop button: same as pressing Ctrl+C in the terminal."""
    process = running["process"]
    if process and process.poll() is None:
        process.send_signal(signal.SIGINT)
        return "Stopping..."
    return "Nothing is running."


def config_names() -> list[str]:
    return sorted(p.stem for p in CONFIG_DIR.glob("*.json"))


def script_command(name: str, dry_run: bool, auto: bool, servers: list[int]) -> list[str]:
    """The terminal command: python -u main.py <config> --events --only 1,3 [--dry-run | --auto]
    (-u = print output right away; --events = status lines for the page; manual is the default)."""
    command = [sys.executable, "-u", "main.py", name, "--events",
               "--only", ",".join(str(i + 1) for i in servers)]  # page counts from 0, --only from 1
    if dry_run:
        command.append("--dry-run")
    elif auto:
        command.append("--auto")
    return command


if __name__ == "__main__":
    url = f"http://127.0.0.1:{PORT}"
    print(f"Server Update UI: {url}   (only reachable from this laptop. Press Ctrl+C here to quit.)")
    threading.Timer(1, webbrowser.open, [url]).start()
    app.run(host="127.0.0.1", port=PORT, debug=False, threaded=True)
