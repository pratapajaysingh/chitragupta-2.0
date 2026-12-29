const test = require('node:test');
const assert = require('node:assert/strict');

test('partial status stops polling and enables resume even when identity review is pending', async t => {
    const label = {};
    const button = {querySelector: () => label};
    const badge = {style:{}};
    const elements = {'dashboard-app-container': {}, 'analysis-live-badge': badge,
                      'btn-run-analysis': button, 'partial-report': {}};
    global.document = {getElementById: id => elements[id], querySelector: () => null};
    global.window = {location: new URL('http://localhost'), addEventListener() {},
        loadMediaFindings() {}, loadIdentityQuestions: async () => false};
    global.sessionStorage = {getItem: () => 'test'};
    let tick;
    t.mock.method(global, 'setInterval', fn => { tick = fn; return 123; });
    const cleared = t.mock.method(global, 'clearInterval', () => {});
    let starts = 0;
    global.fetch = async url => {
        if (url.endsWith('/analyze')) {
            starts++;
            return {ok:true, json: async () => ({run_id:'123'})};
        }
        if (url.includes('/analysis/status')) return {ok:true, json: async () => ({
            status:'partial', error_detail:'Partial analysis: Comparison timeout after retry'})};
        return {ok:false};
    };
    require('../app/static/bridge.js');
    await Promise.all([window.triggerAnalysis(), window.triggerAnalysis()]);
    assert.equal(starts, 1);
    assert.equal(button.disabled, true);
    await tick();
    assert.equal(cleared.mock.callCount(), 1);
    assert.equal(button.disabled, false);
    assert.match(label.textContent, /Resume/);
    assert.match(badge.textContent, /unverified/i);
});
