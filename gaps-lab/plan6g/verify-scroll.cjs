// Check raw Playwright / CDP observations, without using the report as the test oracle.
const assert = require('node:assert/strict')
const path = require('node:path')
const { read, records } = require('./verify-grid.cjs')

const views = ['films', 'tmdb', 'tvdb', 'missing', 'audio', 'shows', 'episodes', 'bundles', 'nested']

function movement({ name, frames, origin, end, hits, repeated, limit, api }, headerOnly = false) {
  assert(frames.length > 1, name)
  // Jumping to document Y=0 may show only the expanded collection header.
  // The separate solo run targets the first actual child and must show cards.
  const header = headerOnly && name === '6x-0-up' && frames.every(row => !row[1] && !row[2])
  assert(header || frames.some(row => row[2] > 0), name + ' never displayed a card')
  assert(frames.every(row => row[3] === 0), name + ' has an empty card')
  assert.equal(repeated, 0, name + ' re-requested a poster')
  assert(api.every(url => /^\/api\/audio-analysis\/[\da-f]+$/.test(url)), name + ' requested results')
  const last = frames.at(-1)
  if (limit) assert(Math.abs(last[1] - (name.endsWith('up') ? 0 : limit)) < 2)
  assert.equal(last[4], 0, name + ' left an image unfinished')
  const visible = frames.find(row => row[2] > 0)
  const ready = frames.find(row => row[2] > 0 && !row[4] && row[5] > 0)
  const deltas = frames.slice(1).map((row, i) => row[0] - frames[i][0])
  return {
    name, frames: frames.length, duration: Math.round(end - origin), hits, repeated,
    first: visible ? Math.round(visible[0] - origin) : null, ready: ready ? Math.round(ready[0] - origin) : null,
    maxFrame: Math.round(Math.max(...deltas)), pending: frames.filter(row => row[4]).length,
  }
}

function verify(root) {
  const dir = path.join(root, 'scroll')
  const revision = read(path.join(root, 'final-id.txt'))
  const pixels = JSON.parse(read(path.join(dir, 'pixels.json')))
  return views.map(view => {
    function run(test, key, count) {
      const name = test + '-' + view + (test === 'wheel' ? '+mobile' : '')
      const file = path.join(dir, name + '.log')
      const status = read(path.join(dir, test + '.txt')).split(/\r?\n/).filter(v => v.startsWith(name + ' '))
      assert.equal(status.at(-1), name + ' 0')
      assert.deepEqual(records(file, 'VERIFIED'), [revision])
      const rows = records(file, key).map(row => JSON.parse(row))
      assert.equal(rows.length, count, name)
      return rows
    }

    const [cold] = run('bench', 'COLD', 1)
    assert.equal(cold.frames.at(-1)[4], 0)
    assert(cold.frames.at(-1)[5] > 0)
    const page = Math.round(cold.position - cold.init)
    const posters = Math.round(cold.frames.at(-1)[0] - cold.position)
    const warm = run('bench', 'TEST', 12).map(t => movement(t, view === 'nested'))
    const wheel = run('wheel', 'TEST', 4).map(t => movement(t))
    const solo = run('solo', 'TEST', 12).map(t => movement(t))
    assert.equal(solo.filter(x => x.name.endsWith('up')).length, 6)
    assert.equal(solo.filter(x => x.name.endsWith('down')).length, 6)
    const [expired] = run('expire', 'EXPIRED', 1)
    assert(expired.verified, view + ' missing expiry control')
    assert.equal(expired.identical, 300)
    assert.equal(expired.loaded, 300)
    assert.equal(expired.hits, 0)
    assert.equal(expired.results.length, 6)
    assert(expired.results.every(([, first, last]) => !first[3] && !last[3] && !last[4]))
    const captured = run('camera', 'CAST', 4)
    for (const [direction, frames] of captured) {
      assert(frames.length > 0, view + ' ' + direction)
      frames.forEach((frame, i) => {
        const name = ['camera', view, direction, i].join('-')
        assert(pixels[name][0] > 0, name + ' contains no readable light pixels')
      })
    }
    let turn = null
    if (['films', 'audio', 'bundles', 'missing'].includes(view)) {
      turn = run(view === 'films' ? 'target' : 'flip', 'REVERSAL', 1)[0]
      assert.equal(turn.repeated, 0)
      assert.equal(turn.errors.length, 0)
    }
    return { view, page, posters, images: cold.frames.at(-1)[5], warm, wheel, solo, expired, captured, turn }
  })
}

if (require.main === module) console.log(JSON.stringify(verify(process.argv[2]), null, 2))
module.exports = { verify }
