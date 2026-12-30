// Read evidence from the isolated Compose lab without writing into the application tree.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

function read(file) {
  const b = fs.readFileSync(file)
  return b.toString(b[0] === 255 ? 'utf16le' : 'utf8').replace(/^\uFEFF/, '').trim()
}

function records(file, prefix) {
  return read(file).split(/\r?\n/).filter(line => line.startsWith(prefix + ' '))
    .map(line => line.slice(prefix.length + 1))
}

function grid(directory, size, revision) {
  const file = path.join(directory, 'memory-' + size + '.log')
  assert.deepEqual(records(file, 'VERIFIED'), [revision])
  assert.equal(records(file, 'ORDER')[0].split(' ').slice(0, 2).join(' '), size + ' ' + size)
  assert.equal(Number(records(file, 'BACK TOP')[0].split(' ')[0]), size)
  const live = records(file, 'LIVE').map(row => row.split(' ').map(Number))
  const rss = records(file, 'RSS').map(row => row.split(' ').map(Number))
  const samples = records(file, 'CARDS').map((line, i) => {
    const n = Number(line.split(' ')[0])
    const heap = JSON.parse(line.slice(line.indexOf('{')))
    assert.deepEqual(live[i], [n, n], 'Every loaded card must still have an action')
    assert.equal(rss[i][0], n)
    assert(rss[i][1] > 0 && heap.usedSize > 0 && heap.embedderHeapUsedSize > 0)
    return { n, rss: rss[i][1], js: heap.usedSize, embedder: heap.embedderHeapUsedSize }
  })
  assert.equal(samples.length, live.length)
  assert.equal(samples.length, rss.length)
  assert.equal(samples[0].n, 60)
  assert.equal(samples.at(-2).n, size)
  assert.equal(samples.at(-1).n, 60, 'Search followed by clear must restore the initial batch')
  const duration = records(file, 'AT').at(-1).split(' ').map(Number)
  assert.equal(duration[0], size)
  return { size, seconds: duration[1], samples }
}

function verify(directory) {
  const revision = read(path.join(directory, 'revision.txt'))
  assert.match(revision, /^[a-f0-9]{40}$/)
  const codes = read(path.join(directory, 'memory.txt')).split(/\r?\n/)
  return [2400, 10000, 20000].map(size => {
    assert(codes.includes('memory-' + size + ' 0'), 'Incomplete run for ' + size)
    return grid(directory, size, revision)
  })
}

if (require.main === module) console.log(JSON.stringify(verify(process.argv[2]), null, 2))
module.exports = { read, records, verify }
