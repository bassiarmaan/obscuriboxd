import test from 'node:test'
import assert from 'node:assert/strict'
import { normalizeUsername } from '../lib/username.ts'

test('normalizes handles and public Letterboxd profile links', () => {
  for (const input of ['Armbot', ' @ARMBOT ', 'letterboxd.com/armbot', 'https://www.letterboxd.com/armbot/?ref=abc#fragment', 'https://letterboxd.com/armbot/films/']) {
    assert.equal(normalizeUsername(input), 'armbot')
  }
  assert.equal(normalizeUsername('@dan_lee'), 'dan_lee')
})

test('invalid handles, credentials, and other domains never reach the API', () => {
  for (const input of ['@', '', 'user name', 'foo-bar', 'a'.repeat(41), 'https://other.com/armbot/', 'https://letterboxd.com.example.com/armbot/', 'https://user:pass@letterboxd.com/armbot/', 'https://letterboxd.com/film/dune/']) {
    assert.equal(normalizeUsername(input), null)
  }
})
