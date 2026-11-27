// Verify the bundled answer trace against its exact, known navigation statements.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const ts = require('typescript');
const sample = require('../src/features/learning/exercises/navigationCase.json');

for (const version of sample.versions) {
  const reader = version.reader.split('\n').find(line => line.trim().startsWith('const id = location.hash.match('));
  assert(reader);
  const code = ts.transpileModule(`
    function render() { ${version.code}
      return {navigate, screen, saved_hash: typeof reviewHash === 'undefined' ? null : reviewHash.current};
    }
    function readId() { ${reader} return id ?? null; }
    exports.render = render; exports.readId = readId;
  `, {compilerOptions: {module: ts.ModuleKind.CommonJS}}).outputText;
  const location = {pathname: '/', search: '', hash: sample.initial_hash};
  const hooks = [];
  let cursor = 0;
  const context = {exports: {}, location,
    window: {history: {replaceState(_state, _title, url) { location.hash = new URL(url, 'http://local').hash; }}},
    useState(initial) {
      const index = cursor++;
      if (!(index in hooks)) hooks[index] = initial;
      return [hooks[index], value => { hooks[index] = typeof value === 'function' ? value(hooks[index]) : value; }];
    },
    useRef(initial) {
      const index = cursor++;
      if (!(index in hooks)) hooks[index] = {current: initial};
      return hooks[index];
    },
  };
  vm.runInNewContext(code, context, {timeout: 1000});
  const trace = [];
  let rendered;
  function record(operation) {
    cursor = 0;
    rendered = context.exports.render();
    trace.push({operation, screen: rendered.screen, hash: location.hash, saved_hash: rendered.saved_hash});
  }
  record('initial render');
  rendered.navigate('learning'); record('navigate(learning)');
  rendered.navigate('review'); record('navigate(review)');
  hooks.length = 0;
  record('fresh render after reload');
  trace.at(-1).restored_id = context.exports.readId();
  assert.deepEqual(trace, version.trace, version.id);
}
console.log('Verified both bundled navigation traces against their source statements.');
