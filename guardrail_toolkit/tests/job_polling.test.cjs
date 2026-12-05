// node --test tests/job_polling.test.cjs
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../src/guardrail_toolkit/static/app.js'), 'utf8');
const start = source.indexOf('async function waitForAuditJob(');
const end = source.indexOf("$('check-form').addEventListener('submit'", start);
function harness(replies) {
  const calls = [], title = {};
  const context = vm.createContext({
    AbortController, Date, $: () => title,
    // Advance backoff immediately; individual request timeouts aren't needed here.
    setTimeout: (callback, delay) => delay === 15000 ? 0 : setTimeout(callback, 0),
    clearTimeout,
    apiFetch: async (url, options) => {
      calls.push({url, options});
      const response = replies.shift();
      assert(response, 'unexpected extra poll');
      if (response instanceof Error) throw response;
      const [status, body] = response;
      return {status, ok: status >= 200 && status < 300, json: async () => {
        if (body instanceof Error) throw body;
        return body;
      }};
    },
  });
  context.window = {};
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../src/guardrail_toolkit/static/lang/zh.js'), 'utf8'), context);
  context.t = key => context.window.UI_TEXT.zh[key] || key;
  vm.runInContext(source.slice(start, end), context);
  return {wait: context.waitForAuditJob, calls, title};
}
const completed = {status:'completed', status_code:200, result:{verdict:'safe'}};
test('temporary proxy/network failures resume the same job without resubmitting inference', async () => {
  const h = harness([[503,{message:'该章交互服务尚未启动'}], new TypeError('Failed to fetch'),
    [502,new SyntaxError('HTML gateway error')], [200,{status:'running'}], [200,completed]]);
  assert.equal(await h.wait('audit-123'), completed);
  assert.equal(h.calls.length, 5);
  assert(h.calls.every(c=>c.url==='api/jobs/audit-123' && !c.options.method));
});
test('completed inference errors and partial results are returned without retrying', async () => {
  const failed = {status:'completed', status_code:503, result:{detail:'输入护栏审计失败',partial_result:{release_allowed:false}}};
  const h=harness([[200,failed]]);
  assert.equal(await h.wait('audit'),failed);
  assert.equal(h.calls.length,1);
});
test('lost jobs and permanent HTTP errors stop polling with actionable messages',async()=>{
  for (const [code,body,pattern] of [[404,{},/已过期/],[403,{detail:'禁止访问'},/禁止访问/]]) {
    const h=harness([[code,body]]);
    await assert.rejects(h.wait('audit'),pattern); assert.equal(h.calls.length,1);
  }
});
test('persistent proxy failures have bounded retries and preserve the server message',async()=>{
  const h=harness(Array.from({length:11},()=>[503,{message:'该章交互服务尚未启动'}]));
  await assert.rejects(h.wait('audit'),/该章交互服务尚未启动.*后台任务可能仍在执行/);
  assert.equal(h.calls.length,11);
});
test('a healthy running response resets the consecutive failure budget',async()=>{
  const failures=()=>Array.from({length:10},()=>[503,{}]);
  const h=harness([...failures(),[200,{status:'running'}],...failures(),[200,completed]]);
  assert.equal(await h.wait('audit'),completed);
});
test('invalid job identifiers and states fail instead of polling forever',async()=>{
  const h=harness([]); await assert.rejects(h.wait(undefined),/任务编号/); assert.equal(h.calls.length,0);
  await assert.rejects(harness([[200,{status:'unexpected'}]]).wait('audit'),/无效状态/);
});
