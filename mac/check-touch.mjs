// node mac/check-touch.mjs: what the game gets from several fingers (fingers in stream.html)
import assert from 'node:assert'
import { readFileSync } from 'node:fs'
const code = readFileSync(new URL('stream.html', import.meta.url), 'utf8').match(/^function fingers[\s\S]*?^}/m)[0], fingers = new Function(code + '; return fingers')()
const run = (...steps) => { const out = [], h = fingers((what, x) => out.push(what + ':' + x)); for (const [what, id, x, now, cancelled] of steps) h[what](id, x, 0, now, cancelled); return [out.join(' '), h.down] }
assert.deepEqual(run([0, 1, .1, 0], [1, 1, .2, 5], [2, 1, .2, 60]), ['0:0.1 1:0.2 2:0.2', false]) // one finger, as ever
assert.deepEqual(run([0, 1, .1, 0], [0, 2, .5, 5], [2, 1, .1, 60], [2, 2, .5, 62]), ['0:0.1 3:0.5 2:0.5', false]) // two at once
assert.deepEqual(run([0, 1, .1, 0], [0, 2, .5, 5], [2, 2, .5, 60], [2, 1, .1, 62]), ['0:0.1 3:0.5 2:0.5', false]) // the second lifts first: both still act
assert.deepEqual(run([0, 1, .1, 0], [0, 2, .5, 5], [0, 3, .9, 9], [2, 2, .5, 60], [2, 1, .1, 62], [2, 3, .9, 64]), ['0:0.1 3:0.5 2:0.5 0:0.9 2:0.9', false]) // three
assert.deepEqual(run([0, 1, .1, 0], [1, 1, .4, 9], [0, 2, .5, 20], [2, 2, .5, 60], [2, 1, .4, 90]), ['0:0.1 1:0.4 2:0.4', false]) // a tap does not end a swipe
assert.deepEqual(run([0, 1, .1, 0], [0, 2, .5, 900], [2, 2, .5, 950]), ['0:0.1', true]) // nor a held finger
assert.deepEqual(run([0, 1, .1, 0], [0, 2, .5, 5], [2, 2, .5, 60, true]), ['0:0.1', true]) // the phone took the finger away
console.log('ok')
