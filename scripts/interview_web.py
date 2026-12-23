"""Loopback-only single-trip demo. No external requests, credentials or registry."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer

from interview_eta import DATA, predict

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}"
PAGE = """<!doctype html><html lang="en"><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TripETA · NYC</title>
<style>
*{box-sizing:border-box}body{background:#101b1f;color:#ecf5ee;font:18px/1.55 system-ui;margin:6vh auto;padding:0 5vw;max-width:1100px}header,article{display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap}
header{border-bottom:1px solid #375156;padding-bottom:18px}b,small{color:#ffd164}small,code,pre{font:15px/1.6 monospace}h1{font-size:clamp(36px,6vw,64px);line-height:1.1;letter-spacing:-.05em;margin-bottom:12px}
section{flex:1 1 320px;align-self:stretch;padding:26px;border-radius:20px;background:#1c3035}pre{white-space:pre-wrap;overflow-wrap:anywhere}
button{padding:16px 24px;background:#ffd164;color:#102022;font:bold 18px system-ui;border:0;border-radius:14px;cursor:pointer;width:100%}output{display:block;color:#91e6c2;font-size:clamp(32px,5vw,54px);font-weight:700}p{color:#c5d8d9}details{padding-top:20px}summary{cursor:pointer;color:#91e6c2}strong{font-size:26px}
</style><header><strong>Trip<b>ETA</b></strong><small>NYC YELLOW TAXI · LOCAL INFERENCE</small></header>
<h1>JFK Airport → Times Square</h1><p>Friday, May 3, 2024 · 5:05 PM New York time · Synthetic request</p>
<article><section><small>01 / INPUT</small><pre id="input">INPUT_JSON</pre>
<button id="run">Predict trip duration →</button></section>
<section aria-live="polite"><small>02 / LIGHTGBM</small><output id="eta">Ready</output><div id="info">Run the saved model on this Mac.</div><pre id="features"></pre></section></article>
<details><summary>Show held-out performance and MLflow identity</summary><p id="eval">EVAL_TEXT</p><code>RUN_ID</code></details>
<script>
const el=id=>document.getElementById(id);
el('run').onclick=async()=>{
el('run').disabled=true; el('eta').textContent='Predicting…';el('info').textContent='';el('features').textContent='';
try{const r=await fetch('/demo',{method:'POST'});if(!r.ok)throw Error();
const x=await r.json();el('eta').textContent=x.duration_minutes+' min';
el('info').textContent='Arrival ≈ '+x.arrival+' · '+x.model;
el('features').textContent='Hour '+x.features.pickup_hour+' · Weekday '+x.features.pickup_dow+' · '+x.estimated_miles+' mi estimated';
}catch{el('eta').textContent='Unavailable';el('info').textContent='Check the local terminal.'}
finally{el('run').disabled=false}};
</script></html>"""


class Demo(BaseHTTPRequestHandler):
    def reply(self, content: str, kind: str) -> None:
        body = content.encode()
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.headers.get("Host") != f"{HOST}:{PORT}" or self.path != "/":
            return self.send_error(404)
        result = json.loads((DATA / "result.json").read_text())
        metrics = result["evaluation"]["metrics"]
        text = (
            f"Trained Jan–Mar 2024 · April holdout {result['rows']['holdout']:,} rides · "
            f"MAE {metrics['mae_min']:.4f} min vs fitted baseline {metrics['champion_mae_min']:.4f} min. "
            f"Outer-area MAE {metrics['mae_min.outer']:.4f} min."
        )
        run = next(
            line
            for line in (DATA / "MLmodel").read_text().splitlines()
            if line.startswith("run_id:")
        )
        from html import escape

        self.reply(
            PAGE.replace(
                "INPUT_JSON",
                escape(
                    json.dumps(json.loads((DATA / "input.json").read_text()), indent=2),
                    quote=False,
                ),
            )
            .replace("EVAL_TEXT", text)
            .replace("RUN_ID", escape("MLflow " + run)),
            "text/html",
        )

    def do_POST(self) -> None:
        if (
            self.headers.get("Host") != f"{HOST}:{PORT}"
            or self.path != "/demo"
            or self.headers.get("Origin") != URL
        ):
            return self.send_error(403)
        try:
            self.reply(
                json.dumps(predict((DATA / "input.json").read_text())),
                "application/json",
            )
        except (OSError, ValueError, ImportError, SystemExit):
            self.send_error(500)


if __name__ == "__main__":
    with HTTPServer((HOST, PORT), Demo) as server:
        print(URL, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
