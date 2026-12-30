// Exercise the dashboard bridge without a browser, a live model, or network access.
const test = require('node:test');
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');

const svg = { style: {}, setAttribute() {}, replaceChildren() {}, querySelectorAll() { return []; } };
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

for (const count of [5, 27, 50, 100, 250]) {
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
        toggle.onchange();
        assert.equal(window._currentGraphEdges.length, 1);
        assert.equal(svg.innerHTML.match(/<path /g).length, 1);
        toggle.checked = true;
        toggle.onchange();
        assert.equal(window._currentGraphEdges.length, count - 1);
    });
}

test('Disputed claims remain visible without co-occurrences', async () => {
    const nodes = [{id: 'P', label: 'A < B', type: 'person'}];
    const disputes = {
        nodes: ['A','B'].map(id => ({id, label: id, type: 'claim'})),
        edges: [{source:'A', target:'B', conflict:true, relation:'contradicts', evidence_level:'conflict'},
                {source:'P', target:'A', directed:true, relation:'stated', evidence_level:'explicit_relation'}]
    };
    global.fetch = async () => ({ok:true, json:async () => ({nodes, edges:[], disputes})});
    toggle.checked = false;
    await window.loadGraph();
    assert.match(svg.innerHTML, /contradicts/);
    assert.match(svg.innerHTML, /stroke-dasharray/);
    assert.match(svg.innerHTML, /marker-end/);
    assert.match(svg.innerHTML, /A &lt; B/);
    assert.equal(window._currentGraphNodes.length, 3);
});

test('Filters compact dense views and restore the full network', async () => {
    const claims = elements['show-claims'] = {checked:true};
    const nodes = Array.from({length:20}, (_,i) => ({id:String(i),label:'Node '+i,type:i===19?'claim':'person'}));
    const edges = nodes.slice(1).map((n,i)=>({source:String(i),target:n.id,relation:'observed',evidence_level:'explicit_relation'}));
    global.fetch = async () => ({ok:true,json:async()=>({nodes,edges})});
    focus.value = '';
    await window.loadGraph();
    assert.doesNotMatch(svg.innerHTML,/>observed<\/text>/);
    claims.checked = false;
    claims.onchange();
    assert.equal(window._currentGraphNodes.length,19);
    focus.value = '3';
    focus.onchange();
    assert.deepEqual(window._currentGraphNodes.map(n=>n.id),['2','3','4']);
    assert.equal(window._currentGraphEdges.length,2);
    focus.value = '';
    claims.checked = true;
    claims.onchange();
    assert.equal(window._currentGraphNodes.length,20);
});

test('Visible groups and zoom follow the evidence filters without losing nodes', async () => {
    const group = elements['graph-group'] = {value:'',replaceChildren(){},add(){}};
    const scale = elements['graph-scale'] = {value:'1'};
    const nodes = ['a','b','c','d'].map(id=>({id,label:id,type:'person'}));
    const edges = [
        {source:'a',target:'b',evidence_level:'explicit_relation'},
        {source:'b',target:'c',evidence_level:'co_occurrence'}
    ];
    focus.value = '';
    toggle.checked = false;
    global.fetch = async () => ({ok:true,json:async()=>({nodes,edges})});
    await window.loadGraph();
    group.value = 'a';
    group.onchange();
    assert.deepEqual(window._currentGraphNodes.map(n=>n.id),['a','b']);
    toggle.checked = true;
    toggle.onchange();
    assert.deepEqual(window._currentGraphNodes.map(n=>n.id),['a','b','c']);
    scale.value = '1.6';
    scale.onchange();
    assert.equal(svg.style.width,'160%');
    group.value = '@isolated';
    group.onchange();
    assert.deepEqual(window._currentGraphNodes.map(n=>n.id),['d']);
    group.value = '';
    group.onchange();
    assert.equal(window._currentGraphNodes.length,4);
});

test('Saving a flag review refreshes the persisted case projections', async () => {
    elements['comment-0'] = {value: 'Checked the source'};
    window._currentFlags = [{flag_id: 'FLAG-0001'}];
    const routes = [];
    global.fetch = async (url) => {
        const path = new URL(url).pathname;
        routes.push(path.split('/').slice(3).join('/'));
        return {ok:true, json:async()=> path.endsWith('/graph') ? {nodes:[],edges:[]} : {}};
    };
    await window.resolveFlag(0, 'Confirmed');
    assert.ok(routes.includes('flags/FLAG-0001/review'));
    for (const view of ['flags','audit','timeline','graph']) {
        assert.ok(routes.includes(view), view + ' should refresh');
    }
});

test('unavailable publication detaches controls for the previous graph', async () => {
    global.fetch = async () => ({ok:true, json:async()=>({nodes:[{id:'n',label:'N'}],edges:[]})});
    await window.loadGraph();
    assert.equal(typeof toggle.onchange, 'function');
    global.fetch = async () => ({ok:false,status:503,json:async()=>({detail:'Unavailable'})});
    await window.loadGraph();
    assert.equal(window._currentGraphNodes.length, 0);
    assert.equal(toggle.onchange,null);
    assert.equal(focus.onchange,null);
    assert.equal(elements['graph-scale'].onchange,null);
});
