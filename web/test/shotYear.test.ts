// Подпись «когда снято»: точный год, промежуток, десятилетие; оценка программы — всегда со знаком ≈.
import {expect, it} from 'vitest'
import {shotYear, type Taken} from '../src/app/shotYear'

const WORDS: Record<string, string> = {ph_until: 'до {0}', ph_after: 'после {0}', gal_decade: '{0}-е'}
const t = (key: string, ...a: (string | number)[]) => WORDS[key].replace('{0}', String(a[0]))

it.each<[Taken, string]>([
  [{year: 1976}, '1976'],
  [{year: 1965, approx: true}, '≈ 1965'],
  [{year: 1978, from: 1976, to: 1980, approx: true, guess: true}, '≈ 1976–1980'],
  [{year: 1978, from: 1976, to: 1980, approx: true}, '1976–1980'],
  [{year: 1934, from: 1930, to: 1939, approx: true}, '1930-е'],
  [{year: 1934, from: 1930, to: 1939, approx: true, guess: true}, '≈ 1930-е'],
  [{year: 1939, from: 1930, to: 1949, approx: true}, '1930-е–1940-е'],
  [{year: 1965, from: 1960, to: 1970, approx: true}, '≈ 1965'],
  [{year: 1965, from: 1960, to: 1970, approx: true, guess: true}, '≈ 1960–1970'],
  [{year: 1965, to: 1965, approx: true}, 'до 1965'],
  [{year: 1965, from: 1965, approx: true}, 'после 1965'],
])('%o → %s', (x, want) => expect(shotYear(x, t)).toBe(want))
