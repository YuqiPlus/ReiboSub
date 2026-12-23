export function rangeSelection(text, rows) {
  const indices = new Set()
  for (const part of text.trim().split(/[,，、\s]+/)) {
    const match = /^(\d+)(?:[-–](\d+))?$/.exec(part)
    if (!match) throw new Error('请输入序号或范围，例如 1-5, 8, 12-15')
    const first = Number(match[1]), last = Number(match[2] ?? match[1])
    if (first < 1 || first > last || last > rows.length) throw new Error('范围超出列表，请使用 1 到 ' + rows.length + ' 之间的序号')
    for (let n = first; n <= last; n++) indices.add(rows[n - 1].url)
  }
  return [...indices]
}

export function isBatchInput(text) {
  return /[\r\n]/.test(text.trim()) || /^(?:https?:\/\/)?(?:(?:www|m)\.)?(?:youtube\.com\/(?:playlist\?|@|channel\/|user\/|c\/)|space\.bilibili\.com\/|bilibili\.com\/(?:list\/|medialist\/play\/))/i.test(text.trim())
}

export function batchCounts(batch) {
  const counts = { done: 0, warning: 0, skipped: 0, failed: 0, queued: 0, running: 0 }
  for (const item of batch.items) counts[item.status]++
  const finished = counts.done + counts.warning + counts.skipped + counts.failed
  return { ...counts, finished, retry: batch.items.length - counts.done - counts.skipped }
}

const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB']
export function fileSize(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return ''
  const i = Math.max(0, Math.min(units.length - 1, Math.floor(Math.log2(bytes) / 10)))
  return Number((bytes / 1024 ** i).toFixed(i ? 2 : 0)) + ' ' + units[i]
}

function quantity(input) {
  const match = /^([\d.]+)\s*([KMGT]?i?B)$/i.exec(input || '')
  if (!match) return 0
  const power = 'BKMGT'.indexOf(match[2][0].toUpperCase())
  return Number(match[1]) * (match[2].length === 2 ? 1000 : 1024) ** power
}

// yt-dlp emits one series per transfer, not one aggregate percentage per video.
// Only return parsed values and fixed labels; never render paths, URLs or raw errors.
export function transferProgress(job, url) {
  const active = job?.result?.items?.find(item => item.status === 'running')
  if (!url || job?.status !== 'running' || !active || active.url !== url) return null
  const logs = job.logs || []
  let metrics = null
  let stage = '下载中'
  for (let i = logs.length - 1; i >= 0; i--) {
    const line = String(logs[i]).replace(/\x1b\[[0-9;]*m/g, '').trim()
    if (line.startsWith('$ ')) {
      if (!line.includes(url)) return null
      if (!metrics && line.includes('--attachments-only')) return { stage: '补下载附件' }
      break
    }
    if (line.startsWith('download_attempt:')) break
    if (/^\[download\] Destination:/i.test(line)) {
      if (/\.(m4a|mp3|opus|aac|ogg|flac)$/i.test(line)) stage = '音频流'
      else if (/\.(mp4|mkv|mov)$/i.test(line)) stage = '视频流'
      return { stage, ...metrics }
    }
    if (/^\[download\]\s+100(?:\.0+)?%.*\bin\s+\d+:/i.test(line)) {
      if (!metrics) return { stage: '当前流已下载，正在处理' }
      stage = '下一路媒体流'
      break
    }
    if (metrics) continue
    if (line.startsWith('poll_retry:')) return { stage: '正在重新连接' }
    if (/^\[Merger\]/i.test(line)) return { stage: '正在合并音视频' }
    if (/^thumbnail_|^\[EmbedThumbnail\]/i.test(line)) return { stage: '正在处理附件' }
    if (/^download_attempt_failed:|^\[download\].*Retrying/i.test(line)) return { stage: '正在重试' }
    if (!line.startsWith('[download]')) continue
    const percent = /^\[download\]\s+(\d+(?:\.\d+)?)%/.exec(line)
    const value = percent ? Number(percent[1]) : null
    if (value !== null && value > 100) continue
    const total = quantity(/\bof\s+~?\s*([\d.]+\s*[KMGT]?i?B)\b/i.exec(line)?.[1])
    const downloaded = quantity(/^\[download\]\s+([\d.]+\s*[KMGT]?i?B)\b/i.exec(line)?.[1])
    if (value === null && !downloaded) continue
    const speed = quantity(/\bat\s+([\d.]+\s*[KMGT]?i?B)\/s\b/i.exec(line)?.[1])
    const eta = /\bETA\s+((?:\d+:)?\d{1,2}:\d{2})\b/.exec(line)?.[1]
    metrics = {
      percent: value, total: fileSize(total), estimated: /\bof\s+~/.test(line),
      received: fileSize(downloaded || total * value / 100),
      speed: speed ? fileSize(speed) + '/s' : '', eta: eta || '',
    }
  }
  return metrics ? { stage, ...metrics } : { stage: '准备下载' }
}

export function projectSizes(projects) {
  const sizes = new Map()
  for (const project of projects || []) {
    const videos = project.videos || []
    const video = videos.find(item => item.path === project.primary_video) || (videos.length === 1 ? videos[0] : null)
    if (video?.size_bytes) sizes.set(project.path, fileSize(video.size_bytes))
  }
  return sizes
}
