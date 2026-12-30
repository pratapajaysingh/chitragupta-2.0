const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('node:fs').readFileSync('app/static/bridge.js', 'utf8');

test('switching cases replaces the page and restores only the selected case on reload', async () => {
    const storage = new Map([['chitragupta_token', 'token']]);
    const cases = [{case_id:'CASE-002', name:'New'}, {case_id:'CASE-001', name:'Old'}];
    const dialog = {showModal() { this.open = true; }};
    const form = {reset() {}};
    const name = {};
    const create = {};
    let reloads = 0;
    async function open() {
        const requests = [];
        const picker = {replaceChildren() {}};
        const elements = {'dashboard-app-container': {}, 'case-switcher': picker,
            'new-case': create, 'case-dialog': dialog, 'case-form': form,
            'case-name': name, 'case-error': {}, 'case-submit': {}, 'case-cancel': {}};
        let boot;
        const window = {
            location: {protocol:'http:', origin:'http://localhost', reload() { reloads++; }},
            addEventListener(event, fn) { if (event === 'load') boot = fn; },
            loadIdentityQuestions: async () => false, loadMediaFindings() {},
        };
        vm.runInNewContext(source, {
            window, FormData, setInterval() {}, Option: class {},
            document: {getElementById: id => elements[id], querySelector: () => null,
                       querySelectorAll: () => []},
            sessionStorage: {getItem: k => storage.get(k), setItem: (k,v) => storage.set(k,v)},
            fetch: async (url, options) => {
                const path = new URL(url).pathname;
                if (path === '/cases' && options.method === 'POST') {
                    const created = {case_id:'CASE-003', ...JSON.parse(options.body)};
                    cases.push(created);
                    return {ok:true, json: async () => created};
                }
                if (path === '/cases') return {ok:true, json: async () => cases};
                if (path.startsWith('/cases/')) requests.push(path);
                return {ok:false};
            },
        });
        await boot();
        assert.ok(requests.includes('/cases/' + picker.value + '/evidence'));
        assert.ok(requests.every(p => p.startsWith('/cases/' + picker.value + '/')));
        return picker;
    }
    const picker = await open();
    assert.equal(picker.value, 'CASE-002');
    picker.value = 'CASE-001';
    picker.onchange();
    assert.equal(reloads, 1);
    assert.equal((await open()).value, 'CASE-001');
    create.onclick();
    assert.ok(dialog.open);
    name.value = '   ';
    await form.onsubmit({preventDefault() {}});
    assert.equal(cases.length, 2);
    name.value = '  Warehouse  ';
    await form.onsubmit({preventDefault() {}});
    assert.equal(cases[2].name, 'Warehouse');
    assert.equal(reloads, 2);
    assert.equal((await open()).value, 'CASE-003');
});

test('first publication replaces the empty pin across the dashboard', async () => {
    let boot, watch, published = null, failed = false;
    const routes = [];
    const elements = Object.fromEntries(['dashboard-app-container', 'new-case', 'case-dialog',
        'case-form', 'case-name', 'case-error', 'case-submit', 'case-cancel'].map(k => [k, {}]));
    elements['case-switcher'] = {replaceChildren() {}};
    const window = {
        location:new URL('http://localhost'), loadMediaFindings() {},
        addEventListener(name, fn) { if (name === 'load') boot = fn; },
        loadIdentityQuestions: async () => true,
    };
    vm.runInNewContext(source, {
        window, FormData, Option:class {}, clearInterval() {},
        setInterval(fn, ms) { if (ms === 5000) watch = fn; },
        document:{getElementById:k => elements[k], querySelector:()=>null, querySelectorAll:()=>[]},
        sessionStorage:{getItem:k=>k === 'chitragupta_role' ? 'admin' : 'test', setItem() {}},
        fetch: async url => {
            const {pathname, searchParams} = new URL(url);
            if (pathname === '/cases') return {ok:true, json:async()=>[{case_id:'CASE-001'}]};
            if (pathname.endsWith('/publication') && failed) return {ok:false,status:503};
            if (pathname.endsWith('/publication')) return {ok:true,json:async()=>({run_id:published})};
            if (/\/(timeline|graph|flags|report)$/.test(pathname)) {
                routes.push([pathname.split('/').pop(), searchParams.get('run_id')]);
                published = 'run/1';
            }
            return {ok:false};
        },
    });
    await boot();
    failed = true;
    await watch();
    failed = false;
    await watch();
    for (const name of ['timeline','graph','flags','report']) {
        assert.deepEqual(routes.filter(([key])=>key === name).map(([,pin])=>pin), ['unpublished','unavailable','run/1']);
    }
});
