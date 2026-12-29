// Exercise the dashboard bridge without a browser, a live model, or network access.
const test = require('node:test');
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');

const svg = { style: {}, setAttribute() {}, querySelectorAll() { return []; } };
const focus = { replaceChildren() {}, add() {} };
const toggle = { checked: true };
const elements = {
    'dashboard-app-container': {}, 'network-svg': svg,
    'graph-focus': focus, 'show-cooccurrence': toggle,
};
global.document = { getElementById: key => elements[key] };
global.window = {
    location: new URL('http://localhost'), addEventListener() {},
    graphMode: '2d', loadIdentityQuestions: async () => true,
};
global.sessionStorage = { getItem: () => randomUUID() };
global.Option = class {};
require('../app/static/bridge.js');

for (const count of [5, 27]) {
    test('Graph filters preserve the underlying links for ' + count + ' nodes', async () => {
        const nodes = Array.from({ length: count }, (_, i) => ({
            id: randomUUID(), label: randomUUID(), type: i % 2 ? 'person' : 'place', cluster: 0,
        }));
        const edges = nodes.slice(1).map((n, i) => ({
            source: nodes[0].id, target: n.id, claims: [randomUUID()],
            evidence_level: i ? 'co_occurrence' : 'explicit_relation',
        }));
        global.fetch = async () => ({ ok: true, json: async () => ({ nodes, edges }) });
        await window.loadGraph();
        assert.equal(svg.innerHTML.match(/<path /g).length, count - 1);
        assert.equal(svg.innerHTML.match(/<circle /g).length, count);
        assert.match(svg.innerHTML, /#f2b84b/);
        assert.match(svg.innerHTML, /#3b8cff/);
        assert.ok(svg.innerHTML.includes(edges[0].claims[0]));
        toggle.checked = false;
        assert.equal(window.graphLinkVisible(0, 1, 'co_occurrence'), false);
        assert.equal(window.graphLinkVisible(0, 1, 'explicit_relation'), true);
        toggle.checked = true;
        focus.value = nodes[2].id;
        assert.equal(window.graphLinkVisible(0, 1, 'explicit_relation'), false);
        assert.equal(window.graphLinkVisible(0, 2, 'co_occurrence'), true);
        assert.equal(window._currentGraphEdges.length, count - 1);
    });
}
