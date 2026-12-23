import test from 'node:test'
import assert from 'node:assert/strict'
import { translationDefaults, sessionTargetLanguage, targetLanguages, targetSubtitleLabel } from './translationLanguages.js'

test('Bilibili defaults to auto-detected audio and Simplified subtitles, YouTube keeps the configured source', () => {
  for (const link of ['BV1GJ411x7h7', 'https://www.bilibili.com/video/BV1GJ411x7h7?p=2', 'https://b23.tv/example']) {
    assert.deepEqual(translationDefaults(link, 'japanese'), { source: 'auto', target: 'zh' })
  }
  assert.deepEqual(translationDefaults('https://youtu.be/abcdefghijk', 'japanese'), { source: 'japanese', target: 'zh' })
  assert.equal(translationDefaults('https://bilibili.com.evil.test/video/id', 'japanese').source, 'japanese')
})

test('Simplified and Traditional have different target IDs', () => {
  const choices = Object.fromEntries(targetLanguages.map(({ id, label }) => [id, label]))
  assert.equal(choices.zh, '简体中文')
  assert.equal(choices['zh-hant'], '繁體中文')
  assert.equal(targetSubtitleLabel('zh-hant'), '繁體中文字幕')
})

test('saved tasks keep their language rather than inheriting new platform defaults', () => {
  assert.equal(sessionTargetLanguage({ payload: { url: 'https://b23.tv/old' } }), 'zh')
  assert.equal(sessionTargetLanguage({ payload: { target_language: 'en' } }), 'en')
  assert.equal(targetSubtitleLabel('en'), '英文字幕')
})
