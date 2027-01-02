// @vitest-environment happy-dom
// «Лица в одном возрасте»: чья родня попадает в окно, в каком возрасте есть что сравнивать, какой снимок ближе, как вырезано лицо — и само окно
// настоящими нажатиями. Семья вымышленная: я (1980), брат, сын, отец, дядя, его дочь, дед, бабка, троюродный; жена и её отец — не кровная родня.
import {act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {Provider} from 'react-redux'
import {MemoryRouter} from 'react-router'
import {afterEach, beforeAll, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import type {Lang, Sex, TreePerson} from '../src/data'
import {provide} from '../src/data'
import type {SiteIndex, TimeFile, TimePhoto} from '../src/data/schema.gen'
import {Kinship, type Person} from '../src/kin/graph'
import {away, choices, cropBox, photosAt, relatives} from '../src/app/faces/ages'
import {newStore} from './store'

type Row = [id: string, name: string, sex: Sex, parents: string[], spouses: string[]]
const ROWS: Row[] = [
  ['wife', 'Лукерья Дубова', 'F', ['wdad'], ['me']], ['wdad', 'Евстафий Дубняк', 'M', [], []],
  ['third', 'Макар Ольхов', 'M', ['third-dad'], []], ['third-dad', 'Сила Ольхов', 'M', ['third-gran'], []], ['third-gran', 'Вера Ясенева', 'F', ['old'], []],
  ['cousin', 'Злата Ясенева', 'F', ['uncle'], []], ['gran', 'Ульяна Клён', 'F', [], ['grandpa']], ['grandpa', 'Игнат Ясенев', 'M', ['old'], ['gran']],
  ['uncle', 'Фрол Ясенев', 'M', ['grandpa', 'gran'], []], ['son', 'Ратибор Ясенев', 'M', ['me'], []], ['brother', 'Лев Ясенев', 'M', ['dad'], []],
  ['dad', 'Прокоп Ясенев', 'M', ['grandpa', 'gran'], []], ['me', 'Савва Ясенев', 'M', ['dad'], ['wife']], ['old', 'Велимир Ясенев', 'M', [], []],
  ['alone', 'Радомир Вяз', 'M', [], []],
]
const ids = ROWS.map(r => r[0])
const family = new Kinship(ROWS.map(([id, ru, g, p, s]): Person => ({id, g, p, s, x: {slug: id, url: '', ru, en: ru, pl: ru}})))

describe('родня', () => {
  const got = (people = ids, doubtful?: (id: string) => boolean) => relatives(family, 'me', people, doubtful).map(r => `${r.group}:${r.id}`)
  it('только кровная, ближние первыми; жены, тестя, чужого и самого человека нет', () =>
    expect(got()).toEqual(['parents:dad', 'siblings:brother', 'children:son', 'grandparents:gran', 'grandparents:grandpa', 'aunts:uncle', 'cousins:cousin',
      'far:old', 'far:third-gran', 'far:third-dad', 'far:third']))
  it('под сомнением — не показываем', () => expect(got(['dad', 'uncle'], id => id === 'dad')).toEqual(['aunts:uncle']))
  it('человека нет в дереве — пусто', () => expect(relatives(family, 'nobody', ids)).toEqual([]))
})

describe('какой снимок подходит', () => {
  const photo = (url: string, age?: [number, number], more: Partial<TimePhoto> = {}): TimePhoto => ({url, ...(age && {age}), ...more})
  const at = (age: number, ...rows: TimePhoto[]) => photosAt(rows, age).map(x => x.url)
  it('пять лет в обе стороны — да, шесть — нет', () =>
    expect(at(30, photo('24', [24, 24]), photo('25', [25, 25]), photo('35', [35, 35]), photo('36', [36, 36]))).toEqual(['25', '35']))
  it('сначала точные, потом примерные — даже если примерный ближе', () =>
    expect(at(21, photo('tens', [16, 26]), photo('about', [21, 21], {approx: true}), photo('17', [17, 17]), photo('21', [21, 21]))).toEqual(['21', '17', 'about', 'tens']))
  it('год оценила программа — после записанных, даже если оценка ближе', () =>
    expect(at(30, photo('guess', [29, 31], {approx: true, guess: true}), photo('tens', [22, 31], {approx: true}), photo('26', [26, 26]))).toEqual(['26', 'tens', 'guess']))
  it('среди одинаково точных — ближайший, потом у́же промежуток', () =>
    expect(at(21, photo('wide', [16, 26]), photo('far', [22, 26]), photo('thin', [20, 22]))).toEqual(['thin', 'wide', 'far']))
  it('десятилетие — по середине: 16–25 лет подходит к 16…25 и не подходит к 30', () => {
    expect(away([16, 25], 20)).toBe(.5)
    expect([15, 16, 25, 26, 30].map(age => at(age, photo('a', [16, 25])).length)).toEqual([0, 1, 1, 0, 0])
  })
  it('возраст неизвестен — не подходит никогда; снимков нет — пусто', () => {
    expect(at(30, photo('a', undefined, {year: 1990}))).toEqual([])
    expect(photosAt(undefined, 30)).toEqual([])
  })
  it('без рамки лица — подходит: на таком снимке человек один', () => expect(at(30, photo('a', [30, 30]), photo('b', [31, 31], {box: [0, 0, 1, 1]}))).toEqual(['a', 'b']))
})

describe('какой возраст выбрать', () => {
  it('сначала — где родни рядом больше всего', () => expect(choices([[2, 2], [30, 30]], [[[1, 1], [31, 31]], [[28, 28]]])!.start).toBe(30))
  it('поровну — где человек старше', () => expect(choices([[2, 2], [30, 30]], [[[1, 1], [31, 31]]])!.start).toBe(30))
  it('в списке и те возрасты, где есть только родня, но не меньше двоих', () => {
    const {ages} = choices([[2, 2]], [[[2, 2], [50, 50]], [[52, 52]], [[80, 80]]])!
    expect(ages).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 47, 48, 49, 50, 51, 52, 53, 54, 55])
  })
  it('начальный возраст всегда есть в списке', () => {
    for (const own of [[16, 25], [0, 5], [7, 7]]) { const c = choices([own], [[[own[0], own[0]], [own[1] + 2, own[1] + 2]]])!; expect(c.ages).toContain(c.start) }
  })
  it('рядом никого или своих снимков нет — сравнить не с кем', () => {
    expect(choices([[30, 30]], [[[36, 36], [60, 60]]])).toBeNull()
    expect(choices([], [[[30, 30]], [[31, 31]]])).toBeNull()
    expect(choices([[30, 30]], [])).toBeNull()
  })
})

describe('вырезка', () => {
  it('квадрат больше лица в 2,2 раза, лицо чуть выше середины', () => {
    const c = cropBox([.45, .4, .55, .5], 1000, 1000)
    expect(c.side).toBeCloseTo(220); expect(c.x).toBeCloseTo(390); expect(c.y).toBeCloseTo(350)
  })
  it('в точках, а не в долях: на вытянутом снимке вырезка остаётся квадратной', () => expect(cropBox([.4, .4, .5, .6], 2000, 1000).side).toBeCloseTo(440))
  it('за край не выходит: лицо в углу, лицо во весь снимок', () => {
    for (const box of [[0, 0, .1, .1], [.9, .9, 1, 1], [0, 0, 1, 1], [.2, .05, .8, .9]]) {
      const {x, y, side} = cropBox(box, 800, 1200)
      expect(Math.min(x, y)).toBeGreaterThanOrEqual(0)
      expect(x + side).toBeLessThanOrEqual(800 + 1e-9); expect(y + side).toBeLessThanOrEqual(1200 + 1e-9)
    }
  })
})

describe('окно', () => {
  const BOX: [number, number, number, number] = [.4, .2, .6, .4]
  const time: TimeFile = {schema: 'time/1', eras: {}, states: [], pairs: [], people: [
    {id: 'me', born: {year: 1980, basis: 'card'}, photos: [{url: '/media/me-30.jpg', year: 2010, age: [30, 30], box: BOX}]},
    {id: 'dad', born: {year: 1950, basis: 'card'}, photos: [{url: '/media/dad-28.jpg', year: 1978, age: [28, 28], box: BOX},
      {url: '/media/dad-cut.jpg', whole: '/media/dad-whole.jpg', year: 1984, from: 1980, to: 1989, approx: true, age: [30, 39]}, {url: '/media/dad-70.jpg', year: 2020, age: [70, 70]}]},
    {id: 'brother', born: {year: 1985, basis: 'card'}, photos: [{url: '/media/brother.jpg', year: 2018, from: 2010, to: 2026, approx: true, guess: true, age: [25, 41]}]},
    {id: 'uncle', born: {year: 1952, basis: 'card'}, photos: [{url: '/media/uncle-70.jpg', year: 2022, age: [70, 70]}]},
    {id: 'alone', born: {year: 1950, basis: 'card'}, photos: [{url: '/media/alone.jpg', year: 1980, age: [30, 30]}]},
  ]}
  const index = {schema: 'index/1', built: 'b1', start: 'me', divorces: {}, branches: [], places: [], sources: [],
    people: ROWS.map(([id, ru, sex, parents, spouses]) => {
      const ages = time.people.find(p => p.id === id)?.photos?.flatMap(x => (x.age ? [x.age] : []))
      return {id, slug: `${id}-slug`, names: {ru, en: ru, pl: ru}, sex, life: '', lineage: [], parents, spouses, children: [], ...(ages && {ages})}
    })} as unknown as SiteIndex

  let host: HTMLElement, root: Root
  let App: {SameAge: typeof import('../src/app/faces/SameAge').SameAge; stores: typeof import('../src/app/store'); ui: typeof import('../src/app/ui'); ix: typeof import('../src/app/useIndex'); lb: typeof import('../src/app/Lightbox')}
  beforeAll(async () => {
    Object.assign(globalThis, {IS_REACT_ACT_ENVIRONMENT: true})
    const ui = inject('sampleUi')
    provide({dict: ui.i18n, icons: ui.icons, places: [], divorces: {},
      tree: ROWS.map(([id, ru, gender, parents, spouses]) => ({id, data: {slug: `${id}-slug`, url: '', ru, en: ru, pl: ru, gender}, rels: {parents, spouses, children: []}})) as unknown as TreePerson[]})
    App = {SameAge: (await import('../src/app/faces/SameAge')).SameAge, stores: await import('../src/app/store'), ui: await import('../src/app/ui'), ix: await import('../src/app/useIndex'), lb: await import('../src/app/Lightbox')}
  })
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(time), {headers: {'content-type': 'application/json'}})))
    host = document.body.appendChild(document.createElement('div')); root = createRoot(host)
  })
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals() })

  const render = async (id: string, lang: Lang = 'ru') => {
    const store = newStore(App.stores.makeStore)
    store.dispatch(App.ui.setLang(lang))
    await act(async () => root.render(<Provider store={store}><MemoryRouter><App.lb.LightboxProvider><App.SameAge id={id} ix={App.ix.lookup(index)} /></App.lb.LightboxProvider></MemoryRouter></Provider>))
  }
  const $ = <T extends HTMLElement>(css: string) => document.querySelector<T>(css)
  const click = async (x: Element | null) => { await act(async () => { (x as HTMLElement).click(); await new Promise(r => { setTimeout(r, 0) }) }) }
  const press = async (key: string) => { await act(async () => { document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true, cancelable: true})) }) }
  const open = async (id = 'me', lang: Lang = 'ru') => { await render(id, lang); await click(host.querySelector('button')) }
  const cards = () => [...document.querySelectorAll('.sa-card')].map(x => x.textContent)
  const slide = async (age: string) => {
    const s = $<HTMLInputElement>('.sa input')!
    for (let n = 0; n < 200 && !s.getAttribute('aria-valuetext')!.startsWith(age); n++) await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(s, String(Number(s.value) + 1)); s.dispatchEvent(new Event('input', {bubbles: true}))
    })
  }

  it('сравнить не с кем — кнопки нет', async () => {
    for (const id of ['alone', 'son']) { await render(id); expect(host.querySelector('button')).toBeNull() }
  })
  it('пока окно не открыли, большой файл не грузится', async () => {
    await render('me')
    expect(fetch).not.toHaveBeenCalled()
    await click(host.querySelector('button'))
    expect(vi.mocked(fetch).mock.calls.map(([u]) => String(u))).toEqual(['/data/time.json?v=b1'])
  })
  it('открывается на своём возрасте; у каждого — имя, кем приходится, возраст и год', async () => {
    await open()
    expect($('.sa output')!.textContent).toBe('30 лет')
    expect(cards()).toEqual(['30 лет · 2010', '‹1 из 2›Прокоп Ясеневотец28 лет · 1978', 'Лев Ясеневбрат≈ 25–41 год · ≈ 2010–2026Год определила программа'])
  })
  it('второй снимок: десятилетие — со знаком ≈ и от и до', async () => {
    await open()
    await click($('.sa-turn button:last-child'))
    expect(cards()[1]).toBe('‹2 из 2›Прокоп Ясеневотец≈ 30–39 лет · 1980-е')
    await click($('section:nth-child(2) .sa-face'))
    expect($('.lb img')!.getAttribute('src')).toBe('/media/dad-whole.jpg')  // целиком — снимок, а не вырезанное лицо
  })
  it('своего снимка в этом возрасте нет — так и написано, родня на месте', async () => {
    await open()
    await slide('70')
    expect(cards()).toEqual(['Снимка в этом возрасте нет', 'Прокоп Ясеневотец70 лет · 2020', 'Фрол Ясеневдядя70 лет · 2022'])
  })
  it('Esc закрывает сначала снимок, потом окно; выбор возвращается на кнопку', async () => {
    await open()
    $('.sa-face')!.focus()
    await click($('.sa-face'))
    expect($('.lb')).not.toBeNull()
    await press('Escape')
    expect([$('.lb'), $('.sa') !== null]).toEqual([null, true])
    await press('Escape')
    expect($('.sa')).toBeNull()
  })
  it('файл не загрузился — сказано об этом', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('нет связи') }))
    await open()
    expect($('.sa .status')!.textContent).toBe(inject('sampleUi').i18n.ru.load_error)
  })
  it('на всех языках — все надписи переведены', async () => {
    for (const lang of ['ru', 'pl', 'es', 'en'] as const) {
      await open('me', lang)
      expect($('.sa')!.textContent).not.toMatch(/sa_|tm_|vp_/)
      expect($('#sa-title')!.textContent).toBe(inject('sampleUi').i18n[lang].sa_title)
      expect($('.sa-guess')!.textContent).toBe(inject('sampleUi').i18n[lang].sa_guess)
      await click($('.sa-x'))
    }
  })
})
