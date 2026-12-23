import test from 'node:test'
import assert from 'node:assert/strict'
import { batchCounts, isBatchInput, projectSizes, rangeSelection, transferProgress } from './downloadBatches.js'

test('paste routing does not turn an individual watch link or Bili part into a playlist', () => {
  assert.equal(isBatchInput('https://www.youtube.com/watch?v=exampleID01&list=PL123'), false)
  assert.equal(isBatchInput('https://www.bilibili.com/video/BV1Example01?p=2'), false)
  for (const text of ['https://www.youtube.com/playlist?list=PL123', 'https://youtube.com/@Demo_Channel',
    'https://space.bilibili.com/12/lists/34?type=season', 'first\nsecond']) {
    assert.equal(isBatchInput(text), true)
  }
})

test('selection uses inclusive visible numbering, supports mixed Chinese separators and rejects invalid ranges', () => {
  const rows = ['a','b','c','d','e'].map(url => ({ url }))
  assert.deepEqual(rangeSelection('1-2，2、4 5', rows), ['a','b','d','e'])
  for (const range of ['0', '4-2', '1-6', 'abc', '']) assert.throws(() => rangeSelection(range, rows))
})

test('retry counts exclude existing or completed items', () => {
  const items = ['done','failed','skipped','warning','queued','running'].map(status => ({ status }))
  assert.equal(batchCounts({ items }).finished, 4)
  assert.equal(batchCounts({ items }).retry, 4)
})

function transfer(...logs) {
  return transferProgress({ status: 'running', logs, result: { items: [
    { url: 'before', status: 'done' }, { url: 'current', status: 'running' },
  ] } }, 'current')
}

test('live yt-dlp progress parses size, rate and ETA even after the command rolls out of the log', () => {
  const sample = transfer('[download]  40.1% of    1.81GiB at    1.11MiB/s ETA 16:37')
  assert.deepEqual(sample, { stage: '下载中', percent: 40.1, total: '1.81 GiB', estimated: false,
    received: '743.23 MiB', speed: '1.11 MiB/s', eta: '16:37' })
  const approx = transfer('[download]  50.0% of ~  800.00MiB at  620.30KiB/s ETA 01:02:03 (frag 2/4)')
  assert.equal(approx.estimated, true)
  assert.equal(approx.received, '400 MiB')
  assert.equal(approx.speed, '620.3 KiB/s')
  assert.equal(approx.eta, '01:02:03')
})

test('new items, retries, merge and attachments must not show a previous stream’s progress', () => {
  const line = '[download] 45% of 200MiB at 20MiB/s ETA 00:06'
  assert.equal(transfer(line, '$ python -m worker current').percent, undefined)
  assert.equal(transfer(line, 'download_attempt: best').percent, undefined)
  assert.equal(transfer(line, '[download] Retrying (1/10)').stage, '正在重试')
  assert.equal(transfer(line, '[Merger] Merging formats into /tmp/path').stage, '正在合并音视频')
  assert.equal(transfer(line, '$ python -m worker current --attachments-only').stage, '补下载附件')
  assert.equal(transfer(line, 'poll_retry: ...').speed, undefined)
  const finished = '[download] 100% of 200MiB in 00:00:10 at 20MiB/s'
  assert.equal(transfer(line, finished).percent, undefined)
  const audio = transfer(line, finished, '[download] Destination: /tmp/movie.f140.m4a', '[download] 5% of 20MiB')
  assert.equal(audio.stage, '音频流')
  assert.equal(audio.percent, 5)
  assert.equal(audio.received, '1 MiB')
  assert.equal(audio.eta, '')
})

test('unavailable data stays unknown; no raw logs or other videos leak into the UI', () => {
  const line = '[download] 0.00B at Unknown B/s (00:00:00)'
  assert.equal(transfer(line).percent, undefined)
  const unknown = transfer('[download] 3.23MiB at 110KiB/s (00:00:01)')
  assert.equal(unknown.percent, null)
  assert.equal(unknown.received, '3.23 MiB')
  assert.equal(unknown.total, '')
  const raw = '[download] 7.5% of 2GiB at /private/sensitive-file ETA unknown'
  assert.doesNotMatch(JSON.stringify(transfer(raw)), /private|sensitive/)
  assert.equal(transfer('[download] 103%').percent, undefined)
  assert.equal(transfer('$ python -m worker before', raw), null)
  assert.equal(transferProgress({ status: 'running', logs: [raw], result: { items: [{ url: 'next', status: 'running' }] } }, 'current'), null)
})

test('finished file sizes come from the matching project primary video, not the last audio stream', () => {
  const sizes = projectSizes([{ path: '/project', primary_video: '/project/main',
    videos: [{ path: '/project/clip', size_bytes: 12345 }, { path: '/project/main', size_bytes: 2 * 1024 ** 3 }] },
    { path: '/missing', videos: [] }])
  assert.equal(sizes.get('/project'), '2 GiB')
  assert.equal(sizes.has('/missing'), false)
})
