// Compare the retained application and lab evidence without a network connection.
const assert = require('node:assert/strict')
const path = require('node:path')
const { read, records } = require('./verify-grid.cjs')
const median = values => values.slice().sort((a, b) => a - b)[Math.floor(values.length / 2)]

function verify(root) {
  const file = name => path.join(root, name)
  const log = name => file(name + '.log')
  const rows = (name, prefix) => records(log(name), prefix).map(row => JSON.parse(row))
  const v = 'verified/'
  const revision = read(file('final-id.txt'))
  assert.match(revision, /^[a-f0-9]{40}$/)
  assert.equal(read(file('verified.txt')), 'Final ' + revision + ', files 334, differences 0')
  const status = read(file(v + 'summary.txt')).split(/\r?\n/)
  assert(status.every(line => line.endsWith(' 0')))
  assert(status.includes('contracts-verified 119 0'))
  assert.equal(read(file(v + 'api-before.json')), read(file(v + 'api-after.json')))
  assert.match(read(log(v + 'scans-verified')), /32 scénarios de scan exécutés\. Écarts \[\]/)
  assert.match(read(log(v + 'ng')), /TOTAL: 452 SUCCESS/)
  assert.match(read(log(v + 'backend')), /Ran 518 tests [\s\S]*OK$/)
  assert.match(read(log('ng-control')), /TOTAL: 1 FAILED, 452 SUCCESS/)

  assert.match(read(log('ng-control')), /keeps loaded posters and actions mounted .* FAILED/)

  const browsers = ['chromium', 'firefox', 'webkit'].map(engine => {
    const suite = read(log('stable-review-' + engine))
    assert(suite.includes('75 parcours exécutés sans erreur technique sur 75 écarts []'))
    const controls = read(file('controlled-' + engine + '.txt')).split(/\r?\n/)
    assert.equal(controls.length, 13)
    assert(controls.every(value => value.endsWith(' ' + engine + ' 0')))
    const comparison = read(log('diff-' + engine))
    const hover = engine === 'webkit' ? 2 : 0
    assert(comparison.startsWith(engine + ' f89d602 253 ' + hover + ' 0 ['))
    if (hover) {
      for (const width of [320, 390]) assert(comparison.includes('Tableau Rétablir la saison / ' + width + 'px'))
      assert(read(file('row-title.txt')).includes('Rows 24 24 diff []'))
    }
    const large = records(log(v + 'large' + (engine === 'chromium' ? '' : '-' + engine)), 'PASS')
    assert.deepEqual(large, Array.from({ length: 6 }, (_, i) => i + ' 300 distinct table + cards, same order True'))
    return { engine, hover, large: large.length, controls: controls.length }
  })
  const nav = read(log(v + 'nav'))
  assert.equal(nav.match(/^.* done .*/gm).length, 21)
  assert(nav.includes('errors []'))

  const transitions = []
  for (const test of ['extra', 'after', 'control']) {
    const steps = rows(v + test, 'STEP')
    assert.equal(steps.length, test === 'extra' ? 13 : 12)
    for (const [label, frames] of steps) {
      assert(frames.length > 2)
      const middle = frames.slice(1, -1)
      const empty = middle.filter(r => !r[2] && !r[4] && !r[5] && !r[6]).length
      const premature = middle.filter(r => r[5] && r[3]).length
      transitions.push({ test, label, empty, premature, samples: frames.length })
    }
  }

  for (const step of transitions) {
    assert.equal(step.empty, 0, step.test + ' ' + step.label)
    assert.equal(step.premature, 0, step.test + ' ' + step.label)
  }

  const pages = []
  for (const kind of ['2b', '2c', 'movie-2d', 'tmdb', 'tvdb', 'episodes-2f']) {
    assert(status.includes('sql-' + kind + ' 0'))
    for (const n of [10000, 100000]) {
      const key = 'page-' + kind + '-' + n
      assert(status.includes(key + ' 0'))
      const before = rows('../6F/' + key, 'MEASURE')
      const after = rows(v + key, 'MEASURE')
      assert.equal(before.length, 3)
      assert.equal(after.length, 3)
      for (const field of ['first', 'second', 'found']) {
        for (const row of before.concat(after)) assert.equal(row[field], before[0][field], key + ' ' + field)
      }
      const med = field => median(after.map(row => row[field]))
      pages.push({ kind, n, load: med('loadms'), page: med('page2ms'), search: med('searchms'),
        decoded: median(after.map(t => t.opening.decoded)), encoded: median(after.map(t => t.opening.encoded)) })
    }
  }
  const scans = ['audio', 'movie', 'episodes'].map(kind => {
    const digests = []
    for (const dir of ['../6D/', v]) {
      for (let i = 1; i <= 3; i++) {
        const last = read(log(dir + 'scan-' + kind + '-' + i)).split(/\r?\n/).at(-1)
        const digest = JSON.parse(last).sha256
        assert.match(digest, /^[a-f0-9]{64}$/)
        digests.push(digest)
      }
    }
    assert.equal(new Set(digests).size, 1)
    return { kind, digest: digests[0] }
  })

  const cycles = rows('long', 'PASS')
  const rest = rows('long', 'REST')
  assert.equal(cycles.length, 10)
  assert.equal(rest.length, 10)
  cycles.forEach((c, i) => {
    assert.deepEqual([c.cycle, rest[i].cycle, c.n, c.active, c.queued], [i + 1, i + 1, 100000, 7, 1])
    assert.equal(+c.events.oom, 0)
    assert.equal(+c.events.oom_kill, 0)
    assert.equal(c.history, (i + 1) * 5)
    assert.equal(c.scheduled, (i + 1) * 3)
  })
  const restarts = ['KILL', 'TERM'].map(signal => {
    const data = read(log('resume-' + signal))
    assert(data.includes('INTERRUPT ' + signal))
    assert(data.includes('EXIT restart 0') && data.endsWith('RECOVERY_OK'))
    const checks = +data.match(/REOPEN .* quick_check (\d+)/)[1]
    assert(checks > 0)
    return { signal, checks }
  })
  return { revision, browsers, transitions, pages, scans, cycles, rest, restarts }
}

if (require.main === module) console.log(JSON.stringify(verify(process.argv[2]), null, 2))
module.exports = { verify }