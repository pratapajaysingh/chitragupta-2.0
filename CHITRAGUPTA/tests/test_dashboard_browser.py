"""Set GRAPH_JS to the pinned 3d-force-graph bundle and CHROMIUM to a browser."""
import os
from pathlib import Path

import pytest


def open_dashboard(page, view):
    html = Path("frontend/dashboard.html").read_text()
    page.route("**/*", lambda route: route.fulfill(body="", content_type="text/html"))
    page.goto("http://localhost/dashboard")
    page.set_content(html)
    page.add_style_tag(content=".hidden{display:none!important}")
    page.evaluate("""view => {
        sessionStorage.setItem('chitragupta_token','test');
        sessionStorage.setItem('chitragupta_role','admin');
        sessionStorage.setItem('chitragupta_case_id','CASE-001');
        window.loadIdentityQuestions = async () => true;
        window.loadMediaFindings = () => {};
        window.fetch = async url => {
            const path = new URL(url).pathname;
            if (path === '/cases') return {ok:true,json:async()=>[{case_id:'CASE-001',name:'QA'}]};
            if (path.endsWith('/publication')) return {ok:true,json:async()=>({run_id:'test'})};
            return {ok:false};
        };
        document.querySelector('#v-ev').classList.remove('on');
        document.querySelector('#v-'+view).classList.add('on');
    }""", view)
    page.add_script_tag(path="app/static/bridge.js")
    page.wait_for_function("document.querySelector('#case-switcher').value === 'CASE-001'")


@pytest.mark.skipif(not os.getenv("GRAPH_JS"), reason="requires local dashboard 3D bundle")
def test_dense_pointer_and_captions():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"),
                                     args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1100, "height": 800})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        open_dashboard(page, "gr")
        page.add_script_tag(path=os.environ["GRAPH_JS"])
        for count in (50, 100, 250):
            page.evaluate("""async count => {
                window.graphMode = '2d';
                const nodes = Array.from({length:count}, (_,i) =>
                    ({id:String(i), label:'Witness number '+i, type:'person'}));
                const edges = nodes.flatMap((n,i) => [1,7].map(j => ({
                    source:n.id, target:String((i+j)%count), evidence_level:'explicit_relation'
                })));
                window.fetch = async () => ({ok:true,json:async()=>({nodes,edges})});
                window.started = performance.now();
                await window.loadGraph();
                window.layoutMs = performance.now() - window.started;
                document.querySelector('#gm-3d').click();
            }""", count)
            page.wait_for_function("document.querySelectorAll('.graph-caption:not([hidden])').length > 1", timeout=6000)
            page.locator("canvas").scroll_into_view_if_needed()
            first = page.evaluate("performance.now() - window.started")
            page.wait_for_timeout(1100)
            result = page.evaluate("""() => {
                const box = document.querySelector('canvas').getBoundingClientRect();
                const labels = [...document.querySelectorAll('.graph-caption:not([hidden])')]
                    .map(l=>l.getBoundingClientRect());
                const overlap = labels.some((r,i)=>labels.slice(i+1).some(s=>
                    r.left<s.right && s.left<r.right && r.top<s.bottom && s.top<r.bottom));
                const clip = labels.some(r=>r.left<box.left || r.top<box.top ||
                    r.right>box.right || r.bottom>box.bottom);
                const node = graph3D.graphData().nodes[Math.floor(graph3D.graphData().nodes.length/2)];
                const p = graph3D.graph2ScreenCoords(node.x,node.y,node.z);
                // Proper crossings of straight chords, excluding touching endpoints.
                const points = graph3D.graphData().nodes.map(n=>graph3D.graph2ScreenCoords(n.x,n.y,n.z));
                const links = graph3D.graphData().links.map(l=>[points[l.source.id],points[l.target.id]]);
                const side = (a,b,c)=>(b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x);
                let crossings=0;
                links.forEach(([a,b],i)=>links.slice(i+1).forEach(([c,d])=>{
                    if(side(a,b,c)*side(a,b,d)<0 && side(c,d,a)*side(c,d,b)<0) crossings++;
                }));
                return {crossings,layoutMs:window.layoutMs,x:p.x+box.left,y:p.y+box.top,name:node.name,visible:labels.length,
                    overlap,clip,heap:performance.memory.usedJSHeapSize};
            }""")
            print(count, first, result)
            assert not result['overlap'] and not result['clip']
            if count == 250:
                assert 0 < result['visible'] < count
            page.mouse.move(result['x'], result['y'])
            page.wait_for_timeout(250)
            page.mouse.click(result['x'], result['y'])
            page.wait_for_function("name => document.getElementById('graph-side-panel').textContent.startsWith(name + ' ·')", arg=result["name"], timeout=3000)
            page.wait_for_timeout(1000)
        assert not errors, errors
        browser.close()


@pytest.mark.skipif(not os.getenv("CHROMIUM"), reason="requires a Chromium browser and pdftotext")
def test_print_unicode_report(tmp_path):
    import subprocess
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROMIUM"])
        page = browser.new_page()
        open_dashboard(page, "rp")
        page.evaluate("""() => {
            for (const el of document.querySelectorAll('aside, main > header, #agents-bar, #v-rp > h1'))
                el.prepend('CHROME-');
            window.fetch = async url => ({ok:url.includes('/report?'), json:async()=>({
                timeline:Array.from({length:180},(_,i)=>({
                    claim_id:'CL-'+(1000+i), text:'रीना ने लाल पेटी उठाई।', source_ref:'page '+i
                }))
            })});
        }""")
        page.evaluate("window.loadReport()")
        page.locator("#court-report-preview").wait_for()
        path = tmp_path / "print.pdf"
        page.pdf(path=path, format="A4")
        browser.close()
    text = subprocess.check_output(["pdftotext", str(path), "-"], text=True)
    print("Print pages", text.count("\f"))
    assert "CHROME-" not in text and "रीना" in text
    assert text.count("\f") > 1
    assert all(f"CL-{1000+i}" in text for i in range(180))
