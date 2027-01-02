// @vitest-environment happy-dom
// «Машина времени»: кто виден в выбранные годы, какой снимок подходит, чей род, что в карточке — и сама страница настоящими нажатиями.
// Семья вымышленная: я (1980), отец и мать, дед (1905–1938) и бабка, прадед без года, жена с отцом; холостяк без супруги.
import {act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {Provider} from 'react-redux'
import {createMemoryRouter, MemoryRouter, RouterProvider, useLocation} from 'react-router'
import {afterEach, beforeAll, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import type {Sex, TreePerson} from '../src/data'
import {provide} from '../src/data'
import type {GalleryFile, SiteIndex, TimeFile, TimePerson} from '../src/data/schema.gen'
import {Kinship, type Person} from '../src/kin/graph'
import {ageIn, branches, familyEvents, families, lineage, mainSpouse, periodAt, periods, personEvents, portrait, rootsOf, shotsIn, stateIn, undated, yearsAt} from '../src/app/time/time'
import {APART, gather} from '../src/app/time/mapGroups'
import {byPlace, insideOf, kinHome, statesIn, trips, whereabouts} from '../src/app/time/where'
import {newStore} from './store'

type Row = [id: string, name: string, sex: Sex, parents: string[], spouses: string[]]
const ROWS: Row[] = [
  ['me', 'Савва Ясенев', 'M', ['dad', 'mum'], ['wife', 'ex']], ['ex', 'Бывшая Осина', 'F', [], ['me']], ['wife', 'Лукерья Дубова', 'F', ['wdad'], ['me']],
  ['wdad', 'Евстафий Дубняк', 'M', [], []], ['dad', 'Прокоп Ясенев', 'M', ['grandpa', 'grandma'], ['mum']], ['mum', 'Анна Рябина', 'F', [], ['dad']],
  ['aunt', 'Агния Ясенева', 'F', ['grandpa', 'grandma'], []], ['grandpa', 'Игнат Ясенев', 'M', ['old'], ['grandma']],
  ['grandma', 'Ульяна Клён', 'F', [], ['grandpa']], ['old', 'Велимир Ясенев', 'M', [], []], ['single', 'Радомир Вяз', 'M', [], []],
]
const kin = new Kinship(ROWS.map(([id, ru, g, p, s]): Person => ({id, g, p, s, x: {slug: `${id}-slug`, url: '', ru, en: ru, pl: ru}})), {'ex|me': '2005'})
const born = (year: number, more: object = {}) => ({born: {year, basis: 'card' as const, date: String(year), ...more}})
const file: TimeFile = {schema: 'time/1', eras: {ver: [[1930, 0], [1939, 1]]}, states: [{ru: 'Польша'}, {ru: 'СССР'}],
  people: [
    {id: 'me', ...born(1980), living: true}, {id: 'ex', ...born(1981), living: true}, {id: 'wife', ...born(1982), living: true},
    {id: 'wdad', ...born(1933), living: true},
    {id: 'dad', ...born(1930), last: 1980, until: 2020, photos: [{url: '/media/dad-1955.jpg', year: 1955}],
      places: [{from: 1930, to: 1941, place: 'ver', kind: 'home', basis: 'ev_residence'}, {from: 1935, place: 'ver', kind: 'was', basis: 'line'},
        {from: 1941, to: 1950, place: 'dub', kind: 'home', basis: 'ev_residence'}, {from: 1944, name: 'Заморск', kind: 'temp', basis: 'ev_war'}],
      moves: [{from: 1941, a: {place: 'ver'}, b: {place: 'dub'}, kind: 'move', basis: 'ev_residence'}],
      events: [{from: 1937, date: '1937', text: 'Пошёл в школу', kind: 'work'}, {from: 1952, date: '1952', text: 'Уехал на целину'}]},
    {id: 'mum', ...born(1941), last: 1980, until: 2031},
    {id: 'aunt', ...born(1937), last: 1960, until: 2027},
    {id: 'grandpa', ...born(1905), died: {year: 1938, date: '1938-02-03'},
      events: [{from: 1925, to: 1930, date: 'FROM 1925 TO 1930', kind: 'work', text: 'Служил лесником', whole: 'Служил лесником; уволен'},
        {from: 1930, date: '1930', kind: 'child', text: 'Родился сын Прокоп'}]},
    {id: 'grandma', born: {year: 1905, basis: 'spouse', by: 'grandpa', approx: true}, last: 1937, until: 1995},
    {id: 'old'}, {id: 'single', ...born(1920), last: 1950, until: 2010},
  ],
  pairs: [{a: 'dad', b: 'mum', basis: 'card', year: 1965, date: '1965'}, {a: 'grandpa', b: 'grandma', basis: 'child', year: 1930},
    {a: 'me', b: 'wife', basis: 'none'}, {a: 'ex', b: 'me', basis: 'none', divorced: true, to: 2005}],
}
const by = new Map(file.people.map(p => [p.id, p])), get = (id: string) => by.get(id)!
const parents = (id: string) => kin.P[id].p
const seen = (ids: Iterable<string>, y: number) => [...ids].filter(id => ['alive', 'unknown'].includes(stateIn(get(id), yearsAt(y)))).sort()

describe('кто жив в эти годы', () => {
  it('родившийся после окна не виден, в последний год окна — виден', () => {
    expect(stateIn(get('mum'), yearsAt(1936))).toBe('hidden')
    expect(stateIn(get('mum'), yearsAt(1937))).toBe('alive')
  })
  it('умерший до окна не живой, умерший в первый его год — ещё жил', () => {
    expect(stateIn(get('grandpa'), yearsAt(1939))).toBe('hidden')
    expect(stateIn(get('grandpa'), yearsAt(1938))).toBe('alive')
  })
  it('последнее упоминание позади — судьба неизвестна; старше 90 — не виден', () => {
    expect(stateIn(get('grandma'), yearsAt(1941))).toBe('unknown')
    expect(stateIn(get('grandma'), yearsAt(1996))).toBe('hidden')
  })
  it('записи кончились, но у него были дети: ещё предположительно жив, потом — неизвестно', () => {
    const p: TimePerson = {id: 'x', ...born(1785), last: 1811, likely: 1845, until: 1875}
    expect([1811, 1812, 1845, 1846, 1876].map(y => stateIn(p, yearsAt(y)))).toEqual(['alive', 'likely', 'likely', 'unknown', 'hidden'])
  })
  it('ни одного года — отдельный список', () => expect(stateIn(get('old'), yearsAt(1936))).toBe('nodate'))
  it('года рождения нет, но упомянут: виден, пока упомянут; раньше — неизвестно', () => {
    const p: TimePerson = {id: 'x', seen: [1875, 1905], last: 1905, until: 1965}
    expect([1860, 1876, 1906, 1966, 1700].map(y => stateIn(p, yearsAt(y)))).toEqual(['nodate', 'alive', 'unknown', 'hidden', 'hidden'])
  })
  it('возраст: от и до, у умершего — до смерти', () => {
    expect(ageIn(get('dad'), yearsAt(1936))).toEqual([6, 10])
    expect(ageIn(get('grandpa'), yearsAt(1936))).toEqual([31, 33])
    expect(ageIn(get('aunt'), yearsAt(1936))).toEqual([0, 3])
  })
})

describe('портрет', () => {
  const p = (birth: number, ...photos: (number | null)[]): TimePerson =>
    ({id: 'x', ...born(birth), photos: photos.map(y => ({url: `/media/${y}.jpg`, ...(y && {year: y})}))})
  it('взрослое фото ребёнку не ставим', () => expect(portrait(p(1930, 1955), yearsAt(1936))).toBeNull())
  it('детское фото взрослому не ставим', () => {
    expect(portrait(p(1929, 1935), yearsAt(1961))).toBeNull()
    expect(portrait(p(1929, 1935, 1990), yearsAt(1961))?.photo.year).toBe(1990)
  })
  it('снимок без года — не портрет: только внутри карточки, и то взрослому без другого портрета', () => {
    const w = yearsAt(1936)
    expect([p(1930, null), p(1900, null)].map(x => portrait(x, w))).toEqual([null, null])
    expect(undated(p(1900, null), w)?.url).toBe('/media/null.jpg')
    expect([p(1930, null), p(1900, null, 1940), p(1900)].map(x => undated(x, w))).toEqual([undefined, undefined, undefined])
  })
  it('ближайший по году; дальше 10 лет — с подписью', () => {
    expect(portrait(p(1900, 1920, 1945, 1980), yearsAt(1936))).toEqual({photo: {url: '/media/1945.jpg', year: 1945}})
    expect(portrait(p(1900, 1951), yearsAt(1936))).toMatchObject({photo: {year: 1951}, far: true})
    expect(portrait(p(1900, 1950), yearsAt(1936))?.far).toBeUndefined()
  })
  it('«1960-е» — это всё десятилетие, а не один 1965 год', () => {
    const x: TimePerson = {id: 'x', ...born(1930), shots: [{url: '/media/a.jpg', year: 1964, from: 1960, to: 1969, approx: true}, {url: '/media/b.jpg', year: 1965}]}
    const got = (y: number) => shotsIn([x], yearsAt(y)).filter(s => s.near === 0).map(s => s.shot.url)
    expect([1955, 1956, 1966, 1970].map(got)).toEqual([[], ['/media/a.jpg'], ['/media/a.jpg'], []])
    expect(got(1961)).toEqual(['/media/a.jpg', '/media/b.jpg'])
  })
  it('промежуток: считаем от ближнего края; при равных ближе тот, чей год известен точнее', () => {
    const wide = {url: '/media/w.jpg', year: 1938, from: 1930, to: 1946, approx: true as const, guess: true as const}, sharp = {url: '/media/s.jpg', year: 1937}
    expect(portrait({id: 'x', ...born(1900), photos: [wide]}, yearsAt(1951))?.far).toBeUndefined()
    expect(portrait({id: 'x', ...born(1900), photos: [wide]}, yearsAt(1961))?.far).toBe(true)
    expect(portrait({id: 'x', ...born(1900), photos: [wide, sharp]}, yearsAt(1936))?.photo).toBe(sharp)
  })
  it('общий снимок — один раз, с обоими; нет снимков этих лет — ближайшие, но не дальше 10 лет', () => {
    const shot = (year: number) => ({url: `/media/${year}.jpg`, year}), two = ['a', 'b'].map((id): TimePerson => ({id, shots: [shot(1950), shot(1980)]}))
    expect(shotsIn(two, yearsAt(1950))).toEqual([{shot: shot(1950), ids: ['a', 'b'], near: 0}])
    expect(shotsIn(two, yearsAt(1941)).map(s => [s.shot.year, s.near])).toEqual([[1950, 5]])
    expect(shotsIn(two, yearsAt(1930))).toEqual([])
  })
  it('детское фото ребёнку — можно', () => expect(portrait(p(1930, 1955, 1938), yearsAt(1936))?.photo.year).toBe(1938))
})

describe('чей род', () => {
  it('предки, а с галочкой — и братья с сёстрами', () => {
    expect([...lineage(kin, 'me')].sort()).toEqual(['dad', 'grandma', 'grandpa', 'me', 'mum', 'old'])
    expect(lineage(kin, 'me', true).has('aunt')).toBe(true)
    expect(seen(lineage(kin, 'me', true), 1936)).toEqual(['aunt', 'dad', 'grandma', 'grandpa'])
  })
  it('разведённая супруга — не главная', () => expect(mainSpouse(kin, 'me')).toBe('wife'))
  it('spouse, both, другой человек — по адресу страницы и по номеру', () => {
    expect(rootsOf(kin, 'me', 'spouse')).toEqual({roots: ['wife']})
    expect(rootsOf(kin, 'me', 'both')).toEqual({roots: ['me', 'wife']})
    expect(rootsOf(kin, null, 'single-slug')).toEqual({roots: ['single']})
    expect(rootsOf(kin, 'me', 'single')).toEqual({roots: ['single']})
  })
  it('супруга нет: spouse — пусто и объяснение, both — свой род и объяснение', () => {
    expect(rootsOf(kin, 'single', 'spouse')).toEqual({roots: [], note: 'no_spouse'})
    expect(rootsOf(kin, 'single', 'both')).toEqual({roots: ['single'], note: 'no_spouse'})
  })
  it('«я» не выбран — спросить', () => expect(rootsOf(kin, null, 'me')).toEqual({roots: [], note: 'who'}))
})

describe('семьи и события', () => {
  const homes = (ids: string[], y: number) => families(ids, file, by, yearsAt(y), parents).map(f => [f.adults, f.children])
  it('дети — при родителях; умер отец — при матери', () => {
    expect(homes(['aunt', 'dad', 'grandma', 'grandpa'], 1936)).toEqual([[['grandpa', 'grandma'], ['dad', 'aunt']]])
    expect(homes(['aunt', 'dad', 'grandma'], 1941)).toEqual([[['grandma'], ['dad', 'aunt']]])
  })
  it('ветки: пока дед с бабкой живут со своими родителями — ветки их, потом — ветка отца; строка ведёт вниз', () => {
    const got = (ids: string[], y: number, roots = ['me']) => branches(families(ids, file, by, yearsAt(y), parents), kin, roots).map(b => [b.head, b.homes.map(h => [h.family.key, h.path, h.beside])])
    expect(got(['dad', 'grandma', 'grandpa'], 1936)).toEqual([['dad', [['grandpa|grandma', ['dad', 'me'], undefined]]]])
    expect(got(['old', 'grandpa', 'mum'], 1906)).toEqual([['grandpa', [['old', ['grandpa', 'dad', 'me'], undefined]]], ['mum', [['mum', ['me'], undefined]]]])
    expect(got(['aunt'], 1941)).toEqual([['dad', [['aunt', ['me'], 'dad']]]])
    expect(got(['wdad', 'dad', 'mum'], 1966, ['me', 'wife']).map(x => x[0])).toEqual(['me', 'wdad'])
  })
  it('до свадьбы муж и жена — не семья', () => {
    expect(homes(['dad', 'mum'], 1955)).toEqual([[['dad'], []], [['mum'], []]])
    expect(homes(['dad', 'mum'], 1961)).toEqual([[['dad', 'mum'], []]])
  })
  it('сёстры и братья без родителей на экране — вместе', () => expect(homes(['aunt', 'dad'], 1941)).toEqual([[[], ['dad', 'aunt']]]))
  it('ничего из более позднего: ни события, ни конца промежутка', () => {
    const got = personEvents(get('dad'), file, yearsAt(1936), parents)
    expect(JSON.stringify(got)).toContain('Пошёл в школу')
    expect(JSON.stringify(got)).not.toContain('целину')
  })
  it('рождение сына — одной строкой: из карточки сына, а не ещё раз из рассказа отца', () =>
    expect(familyEvents(['grandpa', 'grandma'], file, yearsAt(1926), parents).map(r => [r.kind, r.id])).toEqual([['born', 'dad']]))
  it('свадьба по первому ребёнку — оценка, в события не идёт', () =>
    expect(familyEvents(['grandpa'], file, yearsAt(1926), parents).some(r => r.kind === 'wedding')).toBe(false))
})

describe('карта: кружки и стрелки', () => {
  const dot = (id: string, x: number, ...people: string[]) => ({id, at: [0, x] as [number, number], name: id, people, guess: false, on: false})
  const arrow = (a: string, b: string, more: object = {}) => ({key: a + b, a, b, temp: false, label: `${a} → ${b}`, on: false, ...more})
  const dots = [dot('a', 0, 'p', 'q'), dot('b', 10, 'p'), dot('c', 100, 'r')], pixel = (zoom: number) => (at: [number, number]) => ({x: at[1] * zoom, y: 0})
  it('близкие места — один кружок, человек в нём считается один раз; ближе — распадаются', () => {
    expect(gather(dots, [], pixel(1)).circles.map(c => [c.dots.map(d => d.id), c.count])).toEqual([[['a', 'b'], 2], [['c'], 1]])
    expect(gather(dots, [], pixel(6)).circles.map(c => c.count)).toEqual([2, 1, 1])
  })
  it('кружки не налезают друг на друга', () => {
    const {circles} = gather(Array.from({length: 40}, (_, i) => dot(`x${i}`, i * 13, 'p')), [], pixel(1)), xs = circles.map(c => c.at[1]).sort((a, b) => a - b)
    expect(Math.min(...xs.slice(1).map((x, i) => x - xs[i]))).toBeGreaterThanOrEqual(APART)
  })
  it('путь внутри кружка — знак на нём, а не стрелка; наружу — стрелка от кружка', () => {
    const {circles, lines} = gather(dots, [arrow('a', 'b'), arrow('b', 'c')], pixel(1))
    expect(circles[0].inner).toEqual(['a → b'])
    expect(lines).toMatchObject([{a: [0, 0], b: [0, 100], labels: ['b → c']}])
  })
  it('пунктир — только если все пути временные; путь выбранного человека важнее', () => {
    const temp = (...more: object[]) => gather(dots, more.map((m, i) => arrow(i ? 'b' : 'a', 'c', m)), pixel(1)).lines.map(x => [x.temp, x.on])
    expect(temp({temp: true}, {temp: true})).toEqual([[true, false]])
    expect(temp({temp: true}, {})).toEqual([[false, false]])
    expect(temp({}, {temp: true, on: true})).toEqual([[true, true]])
  })
})

describe('кто где был', () => {
  const at = (id: string, y: number) => whereabouts(get(id), yearsAt(y)).map(x => [x.place, x.spans, x.carried ?? false])
  it('повтор места — одна строка; конец, который впереди, не назван', () =>
    expect(at('dad', 1932)).toEqual([['ver', [{from: 1930, open: true}], false]]))
  it('места из более поздних лет нет: ни рядом с записью, ни когда записей ещё не было', () => {
    expect(JSON.stringify(at('dad', 1936))).not.toMatch(/dub|Заморск|19[4-9]\d/)
    expect(at('dad', 1925)).toEqual([])
  })
  it('переезд виден только в свои годы', () => {
    const n = (y: number) => trips([get('dad')], yearsAt(y)).map(m => [m.a.place, m.b.place, m.when])
    expect([n(1936), n(1941), n(1946)]).toEqual([[], [['ver', 'dub', {from: 1941}]], []])
  })
  it('в год переезда — оба места, отъезд — отдельно', () => expect(at('dad', 1941).map(x => x[0])).toEqual(['ver', 'dub', undefined]))
  it('записи нет — прежнее жильё с пометкой; отъезд на соседние годы не переносим', () => {
    expect(at('dad', 1956)).toEqual([['dub', [{from: 1950}], true]])
    const p: TimePerson = {id: 'x', places: [{from: 1944, place: 'far', kind: 'temp', basis: 'ev_war'}]}
    expect(whereabouts(p, yearsAt(1946))).toEqual([])
    expect(byPlace([p], yearsAt(1946))).toEqual({places: [], unknown: ['x']})
  })
  it('страна не нужна, если известен город в ней', () => {
    const p: TimePerson = {id: 'x', places: ['land', 'ver'].map(place => ({from: 1937, place, kind: 'was', basis: 'line'}))}
    expect(whereabouts(p, yearsAt(1936), insideOf(new Map([['ver', {parent: 'land'}], ['land', {type: 'country'}]]))).map(x => x.place)).toEqual(['ver'])
    // деревня записана внутри города — это два разных места
    expect(whereabouts(p, yearsAt(1936), insideOf(new Map([['ver', {parent: 'land'}], ['land', {type: 'city'}]]))).map(x => x.place)).toEqual(['land', 'ver'])
  })
  it('своей записи нет — место по родне: ближайшее по годам; у ребёнка — где родители; дальше 60 лет — неизвестно', () => {
    const home = (from: number, place: string, basis = 'ev_child') => ({from, place, kind: 'home' as const, basis})
    const all = new Map<string, TimePerson>([['kid', {id: 'kid', ...born(1860), places: [home(1891, 'dub')]}], ['pa', {id: 'pa', ...born(1835)}], ['old', {id: 'old', ...born(1785), places: [home(1785, 'ver')]}],
      ['ma', {id: 'ma', places: [home(1838, 'far', 'ev_birth')]}]])
    const near = (id: string) => ({kid: {p: ['pa'], s: [], c: []}, pa: {p: ['old'], s: ['ma'], c: ['kid']}, old: {p: [], s: [], c: ['pa']}, ma: {p: [], s: ['pa'], c: []}})[id]
    const at = (id: string, y: number) => kinHome(all.get(id)!, yearsAt(y), all, near).map(x => x.place)
    expect([at('pa', 1836), at('pa', 1866), at('kid', 1861)]).toEqual([['ver'], ['dub'], ['dub']])
    expect(kinHome(all.get('pa')!, yearsAt(1866), all, near)[0]).toMatchObject({kin: true, unsure: true, spans: []})
    all.get('old')!.places = [home(1700, 'ver')]; all.get('kid')!.places = [home(1990, 'dub')]
    expect(at('pa', 1866)).toEqual([])
  })
  it('ехали вместе — одна строка', () => {
    const m = get('dad').moves!, both = [{id: 'a', moves: m.map(x => ({...x, unsure: true as const}))}, {id: 'b', moves: m}]
    expect(trips(both, yearsAt(1941))).toMatchObject([{people: ['a', 'b']}])
    expect(trips(both, yearsAt(1941))[0].unsure).toBeUndefined()
  })
  it('у двоих один путь, а вид записан по-разному — одна строка без вида', () => {
    const m = get('dad').moves!, both = [{id: 'a', moves: [{...m[0], kind: 'temp' as const}]}, {id: 'b', moves: [{...m[0], kind: 'back' as const}]}]
    const got = trips(both, yearsAt(1941))
    expect(got).toMatchObject([{people: ['a', 'b']}])
    expect(got[0].kind).toBeUndefined()
  })
  it('государства — только за эти годы', () => expect([1931, 1936].map(y => statesIn(file, 'ver', yearsAt(y)))).toEqual([[0], [0, 1]]))
})

// ---------- страница ----------
const index: SiteIndex = {schema: 'index/1', built: '2026-12-01T12:00:00+00:00', start: 'me', divorces: {}, branches: [], sources: [],
  places: [{id: 'ver', slug: 'verbichi', names: {ru: 'Вербичи', es: 'Werbicze'}, people: 1, lat: 53, lng: 27}, {id: 'dub', slug: 'zarechinsk', names: {ru: 'Заречинск'}, people: 1}],
  people: ROWS.map(([id, ru, sex, p, s]) => ({id, slug: `${id}-slug`, names: {ru}, sex, life: '1900–1999', parents: p as [], spouses: s, children: [], initials: {ru: 'ЯЯ'}}))}
let Page: typeof import('../src/app/time/TimePage'), App: typeof import('../src/app/App'), stores: typeof import('../src/app/store')
let useIx: typeof import('../src/app/useIndex'), api: typeof import('../src/app/api'), ui: typeof import('../src/app/ui')
let root: Root, box: HTMLElement, where = ''
beforeAll(async () => {
  // граф родства собирается при загрузке модуля — сначала данные, потом страница
  provide({dict: inject('sampleUi').i18n, icons: inject('sampleUi').icons, divorces: {'ex|me': '2005'},
    tree: ROWS.map(([id, ru, gender, p, spouses]) => ({id, rels: {parents: p, spouses, children: []},
      data: {gender, ru, en: ru, pl: ru, slug: `${id}-slug`, life: '', avatar: '', url: '', ini: null, c: 0}})) as unknown as TreePerson[]})
  ;[Page, App, stores, useIx, api, ui] = await Promise.all([import('../src/app/time/TimePage'), import('../src/app/App'), import('../src/app/store'),
    import('../src/app/useIndex'), import('../src/app/api'), import('../src/app/ui')])
})
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  localStorage.clear()
  box = document.body.appendChild(document.createElement('div'))
  root = createRoot(box)
})
afterEach(() => { act(() => root.unmount()); document.body.innerHTML = ''; vi.unstubAllGlobals(); vi.restoreAllMocks() })

const view = (year: number) => ({url: `/media/l/${year}.jpg`, thumb: `/media/s/${year}.jpg`, year, year_txt: String(year), desc: `Улица, ${year}`})
const gallery: GalleryFile = {schema: 'gallery/1', albums: [{slug: 'ver', names: {ru: 'Вербичи'}, kind: 'place', place: 'ver', people: [], photos: [view(1938), view(1912)]},
  {slug: 'dub', names: {ru: 'Заречинск'}, kind: 'place', place: 'dub', people: [], photos: [view(1939)]}]}
const Where = () => { where = useLocation().search; return null }
function open(search: string, me: string | null = 'me', lang: 'ru' | 'es' = 'ru', data = file) {
  if (me) localStorage.setItem('me', me)
  const store = newStore(stores.makeStore)
  store.dispatch(ui.setLang(lang))
  store.dispatch(api.api.util.upsertQueryData('index', undefined, index))
  store.dispatch(api.api.util.upsertQueryData('gallery', index.built, gallery))
  act(() => root.render(<Provider store={store}><MemoryRouter initialEntries={[`/ru/time${search}`]}>
    <Where /><Page.Time ix={useIx.lookup(index)} file={data} /></MemoryRouter></Provider>))
}
const tiles = () => [...box.querySelectorAll('.tm-families .tm-tile')].map(x => x.querySelector('b')!.textContent)
const button = (text: string) => [...box.querySelectorAll('button')].find(b => b.textContent?.includes(text))!
const click = (x: HTMLElement) => act(() => x.click())

describe('отрезки шкалы', () => {
  it('с 1920 — по 5 лет, с 1850 — по 10, раньше — по 20; год попадает в свой отрезок', () => {
    const got = (y: number) => { const w = periodAt(y); return `${w.from}–${w.to}` }
    expect([1941, 1924, 1920, 1919, 1850, 1849, 1830, 1829, 1700].map(got)).toEqual(
      ['1940–1944', '1920–1924', '1920–1924', '1910–1919', '1850–1859', '1830–1849', '1830–1849', '1810–1829', '1690–1709'])
  })
  it('идут подряд: без дыр и повторов', () => {
    const all = periods(1700, 2026)
    expect(all[0].from).toBe(1690)
    expect(all.at(-1)).toEqual({from: 2025, to: 2029})
    for (const [i, x] of all.entries()) if (i) expect(x.from).toBe(all[i - 1].to + 1)
  })
})

describe('страница', () => {
  it('1935–1939: живые по семьям, годы и родство; без года — отдельно', () => {
    open('?y=1936')
    expect(tiles()).toEqual(['Игнат Ясенев', 'Ульяна Клён', 'Прокоп Ясенев'])
    expect([...box.querySelectorAll('.tm-guess')].map(x => x.textContent)).toEqual(['Женаты не позже 1930 года', 'Дальше по линии: Прокоп Ясенев → Савва Ясенев'])
    expect(box.querySelector('.tm-families h2')!.textContent).toBe('Ветка: Прокоп Ясенев отец')
    expect(box.querySelector('.tm-families')!.textContent).toContain('умер в 1938')
    expect(box.querySelector('.tm-nodate')!.textContent).toContain('Велимир Ясенев')
    const tile = (name: string) => [...box.querySelectorAll('.tm-tile')].find(b => b.textContent!.includes(name))!
    expect(tile('Ульяна Клён').className).toContain('approx')
    expect(tile('Прокоп Ясенев').textContent).toMatch(/отец.*5–9 лет/)
    expect(box.querySelector('.tm-families img')).toBeNull()  // снимок 1955 года десятилетнему не подходит
  })
  it('шаг в годах, братья и сёстры и человек попадают в адрес', () => {
    open('?y=1936')
    click(button('позже'))
    expect(where).toContain('y=1940')
    click(box.querySelector<HTMLElement>('input[type=checkbox]')!)
    expect(tiles()).toContain('Агния Ясенева')
    click(button('Прокоп Ясенев'))
    expect(new URLSearchParams(where).get('p')).toBe('dad-slug')
    expect(new URLSearchParams(where).get('sib')).toBe('1')
  })
  it('кнопки и ползунок идут по отрезкам шкалы: перед 1920–1924 — десять лет', () => {
    open('?y=1922')
    const years = () => box.querySelector('.tm-years')!.textContent
    const slider = box.querySelector<HTMLInputElement>('.tm-scale input')!
    expect(years()).toBe('1920–1924')
    click(button('раньше'))
    expect([years(), new URLSearchParams(where).get('y')]).toEqual(['1910–1919', '1910'])
    act(() => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(slider, slider.max); slider.dispatchEvent(new Event('input', {bubbles: true})) })
    expect(button('позже').disabled).toBe(true)
    expect(slider.getAttribute('aria-valuetext')).toBe(years())
  })
  it('карточка: ничего из более позднего', () => {
    open('?y=1936&p=dad-slug')
    const card = box.querySelector('.tm-person')!.textContent!
    expect(card).toContain('Пошёл в школу')
    expect(card).toContain('с 1930')
    expect(card).toContain('Польша → СССР')
    expect(card).not.toMatch(/19[45678]\d|целину/)
  })
  it('карточка открывается и закрывается, даже если прокрутка браузера отвечает обещанием', () => {
    vi.spyOn(HTMLElement.prototype, 'scrollIntoView').mockImplementation(() => Promise.resolve() as never)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({top: -500} as DOMRect)
    open('?y=1936')
    click(button('Прокоп Ясенев'))
    expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalledWith({block: 'start'})
    expect(box.querySelector('.tm-person')).not.toBeNull()
    click(button('Закрыть'))
    expect(box.querySelector('.tm-person')).toBeNull()
    expect(tiles()).toHaveLength(3)
  })
  it('кто где был: место без координат — в списке; стрелка словами; кого нет — «неизвестно»', () => {
    open('?y=1940')
    const part = box.querySelector('.tm-where')!.textContent!
    expect(part).toContain('Вербичи → Заречинск · переезд')
    expect(part).toMatch(/Заречинск.*Прокоп Ясенев.*с 1941/)
    expect(part).toMatch(/Заморск.*1944 · временно · фронтовые перевозки/)
    expect(part).not.toContain('Стрелка —')  // у Заречинска нет координат: стрелок на карте нет — и в легенде тоже
    act(() => root.unmount()); root = createRoot(box)
    open('?y=1936')
    expect(box.querySelector('.tm-where')!.textContent).toMatch(/Игнат Ясенев.*предположительно, по записям родни: своей записи за 1935–1939 нет/)
    expect(box.querySelector('.tm-where')!.textContent).not.toMatch(/Заречинск|переезд ·|Заморск/)
  })
  it('место и человек — один выбор: место отмечает своих, человек — своё место', () => {
    open('?y=1936')
    click([...box.querySelectorAll<HTMLElement>('.tm-place button')].find(b => b.textContent === 'Вербичи')!)
    expect(where).toContain('at=verbichi')
    expect([...box.querySelectorAll('.tm-tile.here b')].map(b => b.textContent)).toEqual(['Игнат Ясенев', 'Ульяна Клён', 'Прокоп Ясенев'])  // родители — по записи сына
    click(button('Прокоп Ясенев'))
    expect(where).not.toContain('at=')
    expect(box.querySelector('.tm-places > li.on')!.textContent).toContain('Вербичи')
  })
  it('выбранный ещё не родился — не говорим, когда родится', () => {
    open('?y=1936&p=mum-slug')
    expect(box.querySelector('.tm-person')!.textContent).toContain('ничего сказать нельзя')
    expect(box.querySelector('.tm-person')!.textContent).not.toMatch(/\d{4}/)
  })
  it('в списке мест и в карточке — один срок и одна пометка', () => {
    for (const y of [1936, 1956]) {
      open(`?y=${y}&p=dad-slug`)
      const inList = box.querySelector('.tm-places li li small')!.textContent!
      expect(box.querySelector('.tm-person .tm-part li .life')!.textContent!.split(' · ')[0]).toBe(inList)
      expect(inList).toBe(y === 1936 ? 'с 1930' : 'предположительно: жил здесь до этого (1950), записи за 1955–1959 нет')
      act(() => root.unmount()); root = createRoot(box)
    }
  })
  it('снимок без года — в карточке с подписью, в кружке — инициалы', () => {
    const photos = [{url: '/media/old.jpg'}], more = {...file, people: file.people.map(x => (x.id === 'grandpa' ? {...x, photos} : x))}
    open('?y=1936&p=grandpa-slug', 'me', 'ru', more)
    expect(box.querySelectorAll('.tm-person img, .tm-families img')).toHaveLength(1)
    expect(box.querySelector('.tm-extra')!.textContent).toBe('год снимка неизвестен')
    expect(box.querySelector('.tm-extra img')!.getAttribute('src')).toBe('/media/old.jpg')
  })
  it('предположительно жив — в счёте отдельно, на плитке — словами; разброс года виден', () => {
    const people = file.people.map(x => (x.id === 'grandma' ? {...x, likely: 1965, born: {...x.born!, spread: 20}} : x))
    open('?y=1940', 'me', 'ru', {...file, people})
    expect(box.querySelector('.tm-scale')!.textContent).toMatch(/Живы в эти годы: 2 · ещё предположительно: 1/)
    expect(button('Ульяна Клён').closest('.tm')!.querySelector('.tm-families')!.textContent).toMatch(/≈ 35–39 лет \(±20\).*предположительно ещё жива/)
  })
  it('снимки этих лет — и без отмеченного лица; фото места — только где тогда жили и тех лет', async () => {
    const shots = [{url: '/media/s1.jpg', year: 1937, text: 'У крыльца'}, {url: '/media/s2.jpg', year: 1968}]
    open('?y=1936&p=dad-slug', 'me', 'ru', {...file, people: file.people.map(x => (x.id === 'dad' ? {...x, shots} : x))})
    expect([...box.querySelectorAll('.tm-shots img')].map(x => x.getAttribute('src'))).toEqual(['/media/s1.jpg', '/media/s1.jpg'])  // в карточке и в общей полосе
    await act(async () => { await new Promise(r => setTimeout(r, 0)) })
    expect([...box.querySelectorAll('.ph-grid img')].map(x => x.getAttribute('src'))).toEqual(['/media/s/1938.jpg'])
  })
  it('«я» не выбран — вопрос; выбрали — страница', () => {
    open('', null)
    expect(box.querySelector('input[type=checkbox]')).toBeNull()  // «с братьями и сёстрами» — ещё не о ком
    expect(box.textContent).toContain('Кто вы в этом дереве?')
    expect(box.querySelector('.tm-scale')).toBeNull()
  })
  it('род супруги; супруги нет — так и сказано', () => {
    open('?of=spouse&y=1936')
    expect(tiles()).toEqual(['Евстафий Дубняк'])
    act(() => root.unmount()); root = createRoot(box)
    open('?of=spouse&y=1936', 'single')
    expect(box.textContent).toContain('в дереве не записаны')
    expect(tiles()).toEqual([])
  })
  it('надписи на испанском — все переведены', () => {
    open('?y=1936&p=dad-slug', 'me', 'es')
    expect(box.textContent).toContain('Máquina del tiempo')
    expect(box.textContent).toContain('están en ruso')  // события без перевода остаются русскими — предупреждаем
    expect(box.textContent).not.toMatch(/tm_/)
  })
})

describe('выключатель', () => {
  const at = async (ix: SiteIndex) => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => new Response(JSON.stringify(url.includes('time.json') ? file : {}), {headers: {'content-type': 'application/json'}})))
    localStorage.setItem('me', 'me')
    const store = newStore(stores.makeStore)
    store.dispatch(api.api.util.upsertQueryData('index', undefined, ix))
    const router = createMemoryRouter(App.routes(ix), {initialEntries: ['/ru/time?y=1936']})
    await act(async () => { root.render(<Provider store={store}><RouterProvider router={router} /></Provider>) })
    await act(async () => { await new Promise(r => { setTimeout(r, 50) }) })
    return vi.mocked(fetch).mock.calls.filter(([u]) => String(u).includes('time.json')).length
  }
  it('включено — страница есть', async () => {
    expect(await at({...index, time_machine: true})).toBe(1)
    expect(box.querySelector('.tm')).not.toBeNull()
  })
  it('выключено — «нет такой страницы», файл не просим, в меню ничего', async () => {
    expect(await at(index)).toBe(0)
    expect(box.querySelector('.tm')).toBeNull()
    expect(box.querySelector('main .status')).not.toBeNull()
    expect(box.innerHTML).not.toContain('/ru/time"')
  })
})
