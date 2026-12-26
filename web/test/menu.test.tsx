// @vitest-environment happy-dom
// Меню телефона: открыть, выбрать, закрыть, какой раздел отмечен. Раскладки в happy-dom нет — размеры проверены в браузере.
import {act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {Provider} from 'react-redux'
import {createMemoryRouter, RouterProvider} from 'react-router'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import {LangRoot} from '../src/app/LangRoot'
import {present, ROW, SECTIONS, sectionOf, SETTINGS} from '../src/app/sections'
import {makeStore} from '../src/app/store'
import {provide} from '../src/data'
import {newStore} from './store'

let root: Root | undefined, router: ReturnType<typeof createMemoryRouter>
const ui = inject('sampleUi')
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('fetch', vi.fn(async (url: string) => url === '/api/notes'
    ? new Response(JSON.stringify({who: 'guest', on: false, google: false, mail: null}), {headers: {'content-type': 'application/json'}})
    : new Response(JSON.stringify({people: [], places: [], sources: []}), {headers: {'content-type': 'application/json'}})))
  localStorage.clear()
  provide({dict: ui.i18n, icons: ui.icons})
})
afterEach(() => { act(() => root?.unmount()); root = undefined; document.body.innerHTML = ''; vi.unstubAllGlobals() })

async function show(...paths: string[]) {
  router = createMemoryRouter([{path: '/:lang', element: <LangRoot />, children: [{path: '*', element: <p id="page">страница</p>}, {index: true, element: <p id="page">главная</p>}]}], {initialEntries: paths})
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root!.render(<Provider store={newStore(makeStore)}><RouterProvider router={router} /></Provider>))
}
const button = () => document.querySelector<HTMLButtonElement>('.menu-btn')!
const list = () => document.querySelector<HTMLElement>('.menu-list')
const click = (x: Element) => act(async () => (x as HTMLElement).click())
const press = (key: string) => act(async () => { document.dispatchEvent(new KeyboardEvent('keydown', {key})) })
const item = (name: string) => [...list()!.querySelectorAll('a')].find(a => a.textContent === name)!
const closed = () => { expect(list()).toBeNull(); expect(button().getAttribute('aria-expanded')).toBe('false') }

describe('какой раздел отмечен', () => {
  it.each([
    ['/ru', 'nav_home'], ['/ru/', 'nav_home'], ['/ru/tree', 'nav_tree'], ['/es/people/', 'nav_people'], ['/ru/people/x', 'nav_people'], ['/ru/gallery/houses', 'nav_gallery'], ['/ru/who', 'nav_who'], ['/pl/who/1a2b3c4d', 'nav_who'],
    ['/ru/sources', 'nav_sources'], ['/ru/sources/audio-01', 'nav_sources'], ['/ru/sources/review', 'nav_sources'], ['/ru/sources/next', 'research_title'],
    ['/ru/settings', 'set_title'], ['/ru/places/x', undefined], ['/ru/peoples', undefined],
  ])('%s — %s', (path, label) => expect(sectionOf(path)?.label).toBe(label))
})

describe('список разделов', () => {
  it('у каждого есть значок и надписи на четырёх языках', () => {
    for (const s of [...SECTIONS, SETTINGS]) {
      expect(ui.icons[s.icon], s.icon).toBeTruthy()
      for (const lang of ['ru', 'pl', 'es', 'en'] as const) expect(ui.i18n[lang][s.label], `${lang} ${s.label}`).toBeTruthy()
    }
  })
  it('«Машина времени» — в меню, только если она выгружена', () => {
    expect(present(SECTIONS).map(s => s.to)).not.toContain('/time')
    expect(present(SECTIONS, {time_machine: true}).map(s => s.to)).toContain('/time')
  })
  it('ряд широкого экрана — по порядку', () =>
    expect(ROW.map(s => s.to)).toEqual(['/tree', '/map', '/people', '/lifelines', '/time', '/gallery', '/who', '/sources', '/news']))
})

describe('меню телефона', () => {
  it('закрыто: на кнопке раздел; у страницы без раздела — «Меню»', async () => {
    await show('/ru/people/x')
    closed()
    expect(button().textContent).toBe('Люди')
    expect(button().getAttribute('aria-label')).toBe('Меню: Люди')
    await act(async () => router.navigate('/ru/places/x'))
    expect(button().textContent).toBe('Меню')
  })
  it('открыто: группы и пункты по порядку, «Сверки» нет, отмечен один', async () => {
    await show('/ru/gallery/houses')
    await click(button())
    expect(button().getAttribute('aria-expanded')).toBe('true')
    expect(button().getAttribute('aria-controls')).toBe(list()!.id)
    expect([...list()!.querySelectorAll('section')].map(s => [s.querySelector('h2')!.textContent, ...[...s.querySelectorAll('a')].map(a => a.textContent)])).toEqual([
      ['Семья', 'Главная', 'Дерево', 'Веер', 'Люди', 'Линии жизни', 'Кто на фото?'],
      ['Места и история', 'Карта', 'Хроника'],
      ['Поиски', 'Источники', 'Что ещё искать', 'Новое', 'Состояние дерева'],
    ])
    expect([...list()!.querySelectorAll('.menu-foot a')].map(a => a.getAttribute('href'))).toEqual(['/ru/settings'])
    expect([...list()!.querySelectorAll('[aria-current]')].map(a => a.textContent)).toEqual(['Хроника'])
  })
  it('выбрали пункт — перешли, закрылось, фокус на кнопке, страница с начала', async () => {
    await show('/ru/tree')
    await click(button())
    await click(item('Карта'))
    expect(router.state.location.pathname).toBe('/ru/map')
    closed()
    expect(button().textContent).toBe('Карта')
    expect(document.activeElement).toBe(button())
    expect(window.scrollTo).toHaveBeenCalledExactlyOnceWith(0, 0)
  })
  it('выбрали раздел, где уже стоим, — просто закрылось', async () => {
    await show('/ru/tree')
    await click(button())
    await click(item('Дерево'))
    closed()
  })
  it('Esc, кнопка, нажатие мимо', async () => {
    await show('/ru/tree')
    await click(button())
    await press('Escape')
    closed()
    expect(document.activeElement).toBe(button())
    for (const x of ['.menu-btn', '.menu-back', '#page']) {
      await click(button())
      expect(list()).not.toBeNull()
      await click(document.querySelector(x)!)
      closed()
    }
  })
  it('«назад» в браузере закрывает', async () => {
    await show('/ru/map', '/ru/tree')
    await click(button())
    await act(async () => router.navigate(-1))
    expect(router.state.location.pathname).toBe('/ru/map')
    closed()
  })
  it('фокус ушёл за край списка — закрылось', async () => {
    await show('/ru/tree')
    await click(button())
    await act(async () => item('Карта').focus())
    expect(list()).not.toBeNull()
    await act(async () => document.querySelector<HTMLElement>('.brand')!.focus())
    closed()
  })
  it('язык — та же страница на другом языке', async () => {
    await show('/ru/people/x?a=1')
    await click(button())
    await click([...list()!.querySelectorAll('.menu-langs button')].find(b => b.textContent === 'ES')!)
    expect(router.state.location.pathname + router.state.location.search).toBe('/es/people/x?a=1')
    closed()
    expect(button().textContent).toBe('Personas')
  })
})
