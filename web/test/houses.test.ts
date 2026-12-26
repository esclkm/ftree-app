// @vitest-environment happy-dom
// Годы, когда в доме жили наши: надпись на странице дома и в списке домов — на всех языках сайта.
import {expect, inject, it} from 'vitest'
import type {Lang} from '../src/data'
import {span} from '../src/app/Houses'

const ui = inject('sampleUi')
const t = (lang: Lang) => (k: string) => ui.i18n[lang][k]

it('конец открыт — «с 1957», а не «1957–» и не «1957»', () =>
  expect((['ru', 'pl', 'es', 'en'] as const).map(l => span({from: 1957}, t(l)))).toEqual(['с 1957', 'od 1957', 'desde 1957', 'since 1957']))
it('начало неизвестно — «после 1944»', () => {
  expect((['ru', 'pl', 'es', 'en'] as const).map(l => span({from: 1944, from_after: true}, t(l))))
    .toEqual(['после 1944', 'po 1944', 'después de 1944', 'after 1944'])
  expect(span({from: 1944, from_after: true, to: 1960}, t('ru'))).toBe('после 1944 – 1960')
})
it('закрытые годы, один год, только конец, ничего', () =>
  expect([{from: 1957, to: 1965}, {from: 1985, to: 1985}, {to: 1943}, undefined].map(h => span(h, t('ru')))).toEqual(['1957–1965', '1985', 'до 1943', '']))
