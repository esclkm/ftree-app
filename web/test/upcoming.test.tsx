// «Ближайшие даты»: кто семья, какие дни и в каком порядке, слова на четырёх языках. Семья и даты вымышленные.
import {configureStore} from '@reduxjs/toolkit'
import {renderToStaticMarkup} from 'react-dom/server'
import {Provider} from 'react-redux'
import {MemoryRouter} from 'react-router'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import type {Sex} from '../src/data'
import type {DatesFile, Lang} from '../src/data/schema.gen'
import {familyOf, localToday, upcoming} from '../src/app/upcoming'
import {Kinship, type Person} from '../src/kin/graph'

const people: Person[] = []
const P = (id: string, g: Sex, p: string[] = [], s: string[] = []) =>
  people.push({id, g, p, s, x: {slug: id, url: `people/${id}.html`, ru: id, en: id, pl: id}})
P('g5', 'M'); P('g4', 'M', ['g5']); P('g4bro', 'M', ['g5'])              // прапрадед, его отец и брат
P('ggf', 'M', ['g4'], ['ggm']); P('ggm', 'F', [], ['ggf'])
P('gf', 'M', ['ggf', 'ggm'], ['gm']); P('gm', 'F', [], ['gf'])
P('stefan', 'M', ['ggf', 'ggm']); P('fcousin', 'M', ['stefan'])          // брат деда, двоюродный дядя
P('cousin2', 'M', ['fcousin'], ['cousin2W']); P('cousin2W', 'F', ['cousin2WF'], ['cousin2']); P('cousin2WF', 'M')
P('cousin2Son', 'M', ['cousin2', 'cousin2W'])                            // сын троюродного — уже нет
P('g4broGrandson', 'M', ['g4broSon']); P('g4broSon', 'M', ['g4bro'])
P('father', 'M', ['gf', 'gm'], ['mother', 'fatherEx']); P('mother', 'F', [], ['father']); P('fatherEx', 'F', [], ['father'])
P('me', 'M', ['father', 'mother'], ['wife', 'ex']); P('ex', 'F', [], ['me'])
P('wife', 'F', ['wf', 'wm'], ['me']); P('wf', 'M', ['wgf'], ['wm']); P('wm', 'F', [], ['wf']); P('wgf', 'M', ['wggf']); P('wggf', 'M')
P('wbro', 'M', ['wf', 'wm'], ['wbroW']); P('wbroW', 'F', [], ['wbro']); P('wuncle', 'M', ['wgf'])
P('son', 'M', ['me', 'wife']); P('grandson', 'M', ['son']); P('greatgrandson', 'M', ['grandson']); P('gg3', 'M', ['greatgrandson'])
P('stranger', 'F')
const kin = new Kinship(people, {'ex|me': '2010', 'father|fatherEx': ''})

describe('кто семья', () => {
  const family = familyOf(kin, 'me')
  it.each(['me', 'g5', 'g4', 'ggf', 'gm', 'father', 'stefan', 'fcousin', 'cousin2', 'cousin2W', 'wife', 'wf', 'wm', 'wgf', 'wbro', 'son', 'gg3'])(
    '%s — да', id => expect(family.has(id)).toBe(true))
  it.each(['g4bro', 'g4broGrandson', 'cousin2Son', 'cousin2WF', 'fatherEx', 'ex', 'wggf', 'wuncle', 'wbroW', 'stranger'])(
    '%s — нет', id => expect(family.has(id)).toBe(false))
  it('прямые предки отмечены, остальные — нет', () =>
    expect([...family].filter(([, direct]) => direct).map(([id]) => id).sort()).toEqual(['father', 'g4', 'g5', 'gf', 'ggf', 'ggm', 'gm', 'mother']))
  it('родство под сомнением — ни его, ни жены; я сам остаюсь', () => {
    const f = familyOf(kin, 'me', id => id === 'cousin2' || id === 'me')
    expect([f.has('cousin2'), f.has('cousin2W'), f.has('me')]).toEqual([false, false, true])
  })
  it('жена под сомнением — её родни тоже нет', () => expect(familyOf(kin, 'me', id => id === 'wife').has('wf')).toBe(false))
  it('номера нет в дереве — пусто', () => expect(familyOf(kin, 'nobody').size).toBe(0))
})

type Someone = DatesFile['people'][number]
const all = new Map([['me', false], ['father', true], ['uncle', false], ['wife', false]])
const list = (today: string, folk: Someone[], weddings: DatesFile['weddings'] = [], family = all) =>
  upcoming({people: folk, weddings}, family, today).map(d => [d.kind, d.ids.join('+'), d.on, d.days, d.years])

describe('какие дни', () => {
  it('порядок через Новый год: декабрь раньше января, вчерашнее — почти через год', () =>
    expect(list('2026-12-24', [{id: 'me', born: '1980-01-05', living: true}, {id: 'uncle', born: '1950-12-30', living: true},
      {id: 'wife', born: '1981-12-23', living: true}])).toEqual([
      ['turns', 'uncle', '2026-12-30', 6, 76], ['turns', 'me', '2027-01-05', 12, 47], ['turns', 'wife', '2027-12-23', 364, 46]]))
  it('сегодня — 0 дней, а не через год', () =>
    expect(list('2026-12-24', [{id: 'me', born: '1980-12-24', living: true}])).toEqual([['turns', 'me', '2026-12-24', 0, 46]]))
  it('родился сегодня — «исполнится 0» не бывает, год — через год', () =>
    expect(list('2026-12-24', [{id: 'me', born: '2026-12-24', living: true}])).toEqual([['turns', 'me', '2027-12-24', 365, 1]]))
  it('29 февраля: нет его в году — 28-го, есть — 29-го', () => {
    const leap: Someone[] = [{id: 'me', born: '1980-02-29', living: true}]
    expect(list('2027-02-27', leap)).toEqual([['turns', 'me', '2027-02-28', 1, 47]])
    expect(list('2027-03-01', leap)).toEqual([['turns', 'me', '2028-02-29', 365, 48]])
    expect(list('2028-02-28', leap)).toEqual([['turns', 'me', '2028-02-29', 1, 48]])
  })
  it('умершему ничего не исполняется: у предка — годовщина рождения, у дяди — только смерть', () =>
    expect(list('2026-06-01', [{id: 'father', born: '1930-06-10', died: '2000-06-05', living: false},
      {id: 'uncle', born: '1935-06-11', died: '2001-06-12', living: false}])).toEqual([
      ['died', 'father', '2026-06-05', 4, 26], ['born', 'father', '2026-06-10', 9, 96], ['died', 'uncle', '2026-06-12', 11, 25]]))
  it('дня смерти не знаем, но жить уже не может — «исполнится» не пишем', () =>
    expect(list('2026-06-01', [{id: 'uncle', born: '1890-06-10', living: false}])).toEqual([]))
  it('9-й и 40-й день: день смерти — первый; прошедшие не показываем', () => {
    const gone: Someone[] = [{id: 'uncle', died: '2026-12-20', living: false}]
    expect(list('2026-12-28', gone)).toEqual([['day9', 'uncle', '2026-12-28', 0, 0], ['day40', 'uncle', '2027-01-28', 31, 0], ['died', 'uncle', '2027-12-20', 357, 1]])
    expect(list('2026-12-29', gone).map(x => x[0])).toEqual(['day40', 'died'])
    expect(list('2027-01-29', gone).map(x => x[0])).toEqual(['died'])
  })
  it('свадьба — одна строка на двоих; один из пары не семья — строки нет', () => {
    const w = [{a: 'me', b: 'wife', date: '2010-07-01'}]
    expect(list('2026-06-30', [], w)).toEqual([['wedding', 'me+wife', '2026-07-01', 1, 16]])
    expect(list('2026-06-30', [], w, new Map([['me', false]]))).toEqual([])
  })
  it('не семья — нет', () => expect(list('2026-06-01', [{id: 'stranger', born: '1980-06-10', living: true}])).toEqual([]))
  it('сегодня — день на часах посетителя, а не по Гринвичу', () => {
    expect(localToday(new Date(2026, 11, 31, 23, 30))).toBe('2026-12-31')
    expect(localToday(new Date(2027, 0, 1, 0, 30))).toBe('2027-01-01')
  })
})

// Блок целиком — на данных образца: Анна Ясенева из sample.ged и её родня
describe('блок на главной', () => {
  // в образце всё из одного чужого дерева, и родство там «маловероятно» — здесь считаем его доказанным
  const sample = inject('sampleIndex'), index = {...sample, people: sample.people.map(p => ({...p, kinship: 'proven' as const}))}
  const person = index.people.find(p => p.parents.length && p.spouses.length)!
  const mate = person.spouses[0]!, parent = person.parents[0]!
  let me: string | null, asked: string[]
  beforeEach(() => {
    vi.resetModules(); vi.useFakeTimers({now: new Date(2026, 11, 24, 12), toFake: ['Date']})
    me = person.id; asked = []
    vi.stubGlobal('localStorage', {getItem: (k: string) => (k === 'me' ? me : null), setItem: () => {}, removeItem: () => {}})
  })
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

  async function show(file: Pick<DatesFile, 'people' | 'weddings'>, lang: Lang = 'ru') {
    vi.stubGlobal('location', {search: '', pathname: `/${lang}/`, href: `https://x.invalid/${lang}/`})
    vi.stubGlobal('document', {documentElement: {}})
    vi.stubGlobal('fetch', vi.fn(async (url: string) => { asked.push(url); return Response.json({schema: 'dates/1', ...file}) }))
    const data = await import('../src/data'), {treeFromIndex} = await import('../src/app/fromIndex')
    data.provide({dict: inject('sampleUi').i18n, icons: inject('sampleUi').icons, tree: treeFromIndex(index), divorces: index.divorces})
    const {setLanguage} = await import('../src/i18n'); setLanguage(lang)
    const [{api}, {ui}, {FamilyDates}, {lookup}] = await Promise.all([import('../src/app/api'), import('../src/app/ui'),
      import('../src/app/FamilyDates'), import('../src/app/useIndex')])
    const store = configureStore({reducer: {ui: ui.reducer, [api.reducerPath]: api.reducer}, middleware: d => d().concat(api.middleware)})
    if (me) await store.dispatch(api.endpoints.dates.initiate(index.built))
    return renderToStaticMarkup(<Provider store={store}><MemoryRouter><FamilyDates ix={lookup(index)} /></MemoryRouter></Provider>)
  }
  const born = (day: string) => ({people: [{id: person.id, born: day, living: true}], weddings: []})

  it('«я» не выбран — одна строка со ссылкой в «Настройки», файл дат не качаем', async () => {
    me = null
    const html = await show(born('1980-12-30'))
    expect(html).toContain('href="/ru/settings"'); expect(html).not.toContain('<li'); expect(asked).toEqual([])
  })
  it('нет дат — так и сказано', async () => expect(await show({people: [], weddings: []})).toContain('Точных дат у вашей близкой родни'))
  it('пять строк, остальное — под кнопкой', async () => {
    const people = [{id: parent, born: '1850-01-02', died: '1920-03-04', living: false}, {id: mate, died: '2026-12-24', living: false}, {id: person.id, born: '1980-12-25', living: true}]
    const html = await show({people, weddings: []})
    expect(html.match(/<li/g)).toHaveLength(5); expect(html).toContain('ещё 1')
    expect(html).toContain('завтра'); expect(html).toContain('9-й день после смерти'); expect(html).toContain('177 лет со дня рождения')
  })
  it('свадьба — оба имени и «вы и …»', async () => {
    const html = await show({people: [], weddings: [{a: person.id, b: mate, date: '2016-12-24'}]})
    expect(html.match(/<li/g)).toHaveLength(1); expect(html).toMatch(/вы и (муж|жена)/); expect(html).toContain('10 лет со дня свадьбы'); expect(html).toContain('сегодня')
  })
  it.each([
    ['ru', 1, 'исполнится 1 год<'], ['ru', 2, 'исполнится 2 года'], ['ru', 5, 'исполнится 5 лет'], ['ru', 11, 'исполнится 11 лет'], ['ru', 21, 'исполнится 21 год<'],
    ['pl', 1, 'kończy 1 rok'], ['pl', 2, 'kończy 2 lata'], ['pl', 5, 'kończy 5 lat<'], ['pl', 21, 'kończy 21 lat<'], ['pl', 22, 'kończy 22 lata'],
    ['es', 1, 'cumple 1 año<'], ['es', 5, 'cumple 5 años'], ['en', 5, 'turns 5'],
  ] as [Lang, number, string][])('%s, %i — %s', async (lang, n, want) => expect(await show(born(`${2026 - n}-12-30`), lang)).toContain(want))
  it.each([['ru', 'через 6 дней', '30 декабря'], ['pl', 'za 6 dni', '30 grudnia'], ['es', 'en 6 días', '30 de diciembre'], ['en', 'in 6 days', '30 December']] as [Lang, string, string][])(
    '%s: %s, %s', async (lang, when, day) => { const html = await show(born('1980-12-30'), lang); expect(html).toContain(when); expect(html).toContain(day) })
})
