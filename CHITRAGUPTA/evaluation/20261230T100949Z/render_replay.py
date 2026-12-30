"""Render captured local API outputs in the dashboard using Brave's DevTools."""
import argparse
import asyncio
import base64
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from urllib.request import urlopen

import websockets


def replay_html(cases):
    html = Path("frontend/dashboard.html").read_text()
    html = re.sub(r'<script src="[^"]+"></script>|<link href="https://[^"]+"[^>]+>', "", html)
    html = html.replace("</head>", "<style>.hidden{display:none!important}</style></head>")
    state = json.dumps(cases, ensure_ascii=False).replace("<", "\\u003c")
    script = """
const fixtures = STATE;
const report = fixtures.report;
sessionStorage.setItem('chitragupta_token', 'local-replay');
sessionStorage.setItem('chitragupta_role', 'admin');
sessionStorage.setItem('chitragupta_case_id', report.case_id);
window.loadIdentityQuestions = async () => true;
window.loadMediaFindings = () => {};
window.fetch = async url => {
    const path = new URL(url, location.href).pathname;
    const result = path === '/cases' ? [{case_id: report.case_id, name: report.case_name}] :
        path.endsWith('/publication') ? {run_id: report.global_case_state.run_id} :
        fixtures[path.split('/').at(-1)];
    return {ok: result != null, status: result == null ? 404 : 200,
        json: async () => result};
};
""".replace("STATE", state)
    bridge = Path("app/static/bridge.js").read_text()
    return html.replace("</body>", f"<script>{script}</script><script>{bridge}</script></body>")


async def capture(profile, browser, server, artifact):
    endpoint_file = profile / "DevToolsActivePort"
    started = perf_counter()
    while not endpoint_file.exists():
        if browser.poll() is not None or perf_counter() - started > 12:
            raise RuntimeError("Brave DevTools did not start")
        await asyncio.sleep(0.1)
    port = endpoint_file.read_text().splitlines()[0]
    with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3) as response:
        target = next(item for item in json.load(response) if item["type"] == "page")
    async with websockets.connect(target["webSocketDebuggerUrl"], max_size=16_000_000) as connection:
        number = 0

        async def cdp(method, **params):
            nonlocal number
            number += 1
            await connection.send(json.dumps(dict(id=number, method=method, params=params)))
            while True:
                reply = json.loads(await connection.recv())
                if reply.get("id") == number:
                    if "error" in reply:
                        raise RuntimeError(reply["error"])
                    return reply["result"]

        async def evaluate(expression):
            result = await cdp("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
            if "exceptionDetails" in result:
                raise RuntimeError(result["exceptionDetails"])
            return result["result"].get("value")

        await cdp("Emulation.setDeviceMetricsOverride", width=1400, height=1000,
                  deviceScaleFactor=1, mobile=False)
        await cdp("Page.navigate", url=f"http://127.0.0.1:{server.server_port}/index.html")
        for _ in range(60):
            if await evaluate("Boolean(window._activeCaseId && document.querySelector('#case-switcher').value)"):
                break
            await asyncio.sleep(0.1)
        else:
            raise RuntimeError(f"Dashboard did not initialize: {await evaluate('[location.href, document.title, document.readyState]')}")
        graph = await evaluate("""(async () => {
            window.graphMode = '2d';
            window.switchNavTab('gr');
            const start = performance.now();
            await window.loadGraph();
            const node = [...document.querySelectorAll('#network-svg .node')].find(el => el.textContent.includes('CL-'))
                || document.querySelector('#network-svg .node');
            if (!node) throw Error('Graph contained no rendered nodes');
            node.focus();
            node.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles:true}));
            const details = document.querySelector('#graph-side-panel').textContent.trim();
            if (!details.includes('CL-')) throw Error('Selection did not expose a claim reference');
            document.querySelector('#v-gr').scrollIntoView();
            return {nodes: document.querySelectorAll('#network-svg .node').length,
                details: details.slice(0, 4000), layout_ms: performance.now() - start};
        })()""")
        for name in ("graph", "report"):
            if name == "report":
                report = await evaluate("""(async () => {
                    window.switchNavTab('rp');
                    await window.loadReport();
                    const el = document.querySelector('#court-report-preview');
                    if (!el || !el.textContent.includes('Local provenance replay'))
                        throw Error('Report preview missing');
                    const coverage = fixtures.report.case_summary.comparison_coverage;
                    const rows = [...el.querySelectorAll('#comparison-coverage li')].map(node => node.innerText);
                    if (coverage) {
                        const expected = [
                            ['Written pairs', coverage.written],
                            ['Written-to-media pairs', coverage.written_media],
                        ].map(([label, counts]) => label + ' · ' + counts.evaluated + ' assessed · ' +
                            counts.screened + ' screened out · ' + counts.unevaluated + ' unevaluated');
                        if (JSON.stringify(rows) !== JSON.stringify(expected))
                            throw Error('Comparison coverage does not match the published report');
                    }
                    el.scrollIntoView();
                    return {rendered: true, characters: el.innerText.length, coverage: rows};
                })()""")
            shot = await cdp("Page.captureScreenshot", format="png", captureBeyondViewport=False)
            (artifact / f"{name}.png").write_bytes(base64.b64decode(shot["data"]))
        (artifact / "browser-checks.json").write_text(json.dumps(dict(graph=graph, report=report), indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--browser", required=True)
    args = parser.parse_args()
    fixtures = {name: json.loads((args.artifact / f"{name}.json").read_text())
                for name in ("graph", "report", "timeline")}
    with TemporaryDirectory() as work, TemporaryDirectory() as profile:
        Path(work, "index.html").write_text(replay_html(fixtures), encoding="utf-8")
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=work)) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                with (args.artifact / "browser.log").open("w") as log:
                    browser = subprocess.Popen([
                        args.browser, "--headless", "--disable-background-networking", "--disable-gpu",
                        "--no-proxy-server", "--no-first-run", "--no-default-browser-check", "--remote-debugging-port=0",
                        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                        f"--user-data-dir={profile}", "about:blank",
                    ], stdout=log, stderr=log)
                    try:
                        asyncio.run(asyncio.wait_for(capture(Path(profile), browser, server, args.artifact), timeout=30))
                    finally:
                        browser.terminate()
                        browser.wait(timeout=8)
            finally:
                server.shutdown()


if __name__ == "__main__":
    main()
