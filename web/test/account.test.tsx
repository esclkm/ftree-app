// @vitest-environment happy-dom
// Шапка: гостю — «Войти» с возвратом на ту же страницу, вошедшему — меню с тем, кто он. Люди вымышленные.
import {act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {Provider} from 'react-redux'
import {Link, MemoryRouter} from 'react-router'
import {compile} from 'sass'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import {Account} from '../src/app/Account'
import type {Me} from '../src/app/api'
import {makeStore} from '../src/app/store'
import {provide} from '../src/data'
import {newStore} from './store'

let root: Root | undefined
const index = {people: [{id: 'aaa-001-aaa-001', slug: 'savva-yasenev', names: {ru: 'Савва Ясенев'}}], places: [], sources: []}
const json = (x: object | null, status = 200) => new Response(JSON.stringify(x), {status, headers: {'content-type': 'application/json'}})
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  localStorage.clear()
  localStorage.setItem('lang', 'ru')
  provide({dict: inject('sampleUi').i18n, icons: inject('sampleUi').icons})
})
afterEach(() => { act(() => root?.unmount()); root = undefined; document.body.innerHTML = ''; vi.unstubAllGlobals() })

const answer = (me: Partial<Me> | null) => me ? json({on: true, google: true, mail: null, ...me}) : json({error: 'closed'}, 403)
const page = (status = 200) => new Response('<!doctype html>', {status, headers: {'content-type': 'text/html'}})
const show = (me: Partial<Me> | null) => serve(() => answer(me))
async function serve(notes: () => Response) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => url === '/api/notes' ? notes() : json(index)))
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root!.render(<Provider store={newStore(makeStore)}><MemoryRouter initialEntries={['/ru/people/x?a=1#b']}><Account /><Link id="next" to="/ru/map">дальше</Link></MemoryRouter></Provider>))
  await act(async () => {})
}
const back = '?back=%2Fru%2Fpeople%2Fx%3Fa%3D1%23b'
const button = () => document.querySelector<HTMLButtonElement>('button.account-btn, button.icon-btn')
const open = async () => { await act(async () => button()!.click()); return document.querySelector('.account')! }
const links = (x: Element) => [...x.querySelectorAll('a:not(#next)')].map(a => [a.textContent, a.getAttribute('href')])

describe('кнопка входа', () => {
  it.each<[string, Partial<Me> | null]>([['гость', {who: 'guest'}], ['сервер не ответил', null]])('%s — «Войти», вернёт на ту же страницу', async (_, me) => {
    await show(me)
    expect(links(document.body)).toEqual([['Войти', `/login${back}`]])
    expect(button()).toBeNull()
  })
  it.each([['главная вместо ответа', 200], ['нет такой страницы', 404]])('сервера входа нет (%s) — кнопки нет', async (_, status) => {
    await serve(() => page(status))
    expect(links(document.body)).toEqual([])
    expect(button()).toBeNull()
  })
  it.each<[string, () => Response]>([['нет связи', () => { throw new TypeError('Failed to fetch') }], ['хостинг сломался', () => page(503)]])('%s — «Войти» остаётся', async (_, notes) => {
    await serve(notes)
    expect(links(document.body)).toEqual([['Войти', `/login${back}`]])
  })
  it.each<[string, () => Response]>([['чужая страница вместо ответа', page], ['нет связи', () => { throw new TypeError('Failed to fetch') }]])('%s — на следующей странице спросили ещё раз', async (_, bad) => {
    let notes = bad
    await serve(() => notes())
    notes = () => answer({who: 'unlinked', mail: 'guest@example.com'})
    await act(async () => document.querySelector<HTMLElement>('#next')!.click())
    await act(async () => {})
    expect(button()!.textContent).toBe('guest')
  })
  it('привязанный — имя из дерева и «Выйти»', async () => {
    await show({who: 'linked', mail: 'anna@example.com', person: 'aaa-001-aaa-001'})
    expect(button()!.textContent).toBe('Савва')
    expect(links(await open())).toEqual([['Савва Ясенев', '/ru/people/savva-yasenev'], ['Выйти', `/logout${back}`]])
  })
  it('непривязанный — почта, «ещё не подтверждён», форма; представился — без формы', async () => {
    await show({who: 'unlinked', mail: 'guest@example.com', granted: false, told: false})
    const menu = await open()
    expect(menu.textContent).toContain('guest@example.com')
    expect(menu.textContent).toContain('Доступ ещё не подтверждён')
    expect(links(menu)).toEqual([['Представьтесь, пожалуйста', `/login/hello${back}`], ['Выйти', `/logout${back}`]])
    act(() => root!.unmount())
    document.body.innerHTML = ''
    await show({who: 'unlinked', mail: 'guest@example.com', granted: false, told: true})
    expect(links(await open())).toHaveLength(1)
  })
  it('почту уже привязали — «войдите ещё раз»', async () => {
    await show({who: 'unlinked', mail: 'guest@example.com', granted: true})
    const menu = await open()
    expect(menu.textContent).toContain('Доступ открыт')
    expect(links(menu)[0]).toEqual(['Войти через Google', `/login/google${back}`])
  })
  it('по паролю — сказано об этом и предложен Google; Google не настроен — не предложен', async () => {
    await show({who: 'password'})
    expect(button()!.textContent).toBe('Вы вошли')
    expect(button()!.getAttribute('aria-label')).toBe('Вы вошли')
    const menu = await open()
    expect(menu.textContent).toContain('Вы вошли по имени и паролю')
    expect(links(menu).map(x => x[0])).toEqual(['Войти через Google', 'Выйти'])
    act(() => root!.unmount())
    document.body.innerHTML = ''
    await show({who: 'password', google: false, on: false})
    expect(links(await open()).map(x => x[0])).toEqual(['Выйти'])
  })
  it('с клавиатуры: Escape закрывает и возвращает на кнопку; черновики на месте', async () => {
    localStorage.setItem('fix:person:1', 'черновик')
    await show({who: 'unlinked', mail: 'guest@example.com'})
    await open()
    expect(button()!.getAttribute('aria-expanded')).toBe('true')
    await act(async () => { document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'})) })
    expect(document.querySelector('.account')).toBeNull()
    expect(document.activeElement).toBe(button())
    expect(localStorage.getItem('fix:person:1')).toBe('черновик')
  })
})

// Ширину текста здесь не измерить (раскладки в happy-dom нет) — проверяем то, что освобождает место; сама ширина проверена в браузере.
describe('шапка на узком экране компьютера', () => {
  const css = compile('src/styles/_appbar.scss').css
  it.each([[1024, 'none', '5px', 'none'], [1280, 'none', '6px', 'inline'], [1440, 'none', '8px', 'inline'], [1600, 'inline', '8px', 'inline'], [1720, 'inline', '14px', 'inline']])('%i точек', (width, icon, padding, name) => {
    (window as unknown as {happyDOM: {setViewport: (v: object) => void}}).happyDOM.setViewport({width, height: 800})
    document.body.innerHTML = `<style>.ic, span { display: inline } ${css}</style><header class="appbar"><nav><a><i class="ic"></i>Дерево</a></nav><button class="account-btn"><span>Имя</span></button></header>`
    expect(getComputedStyle(document.querySelector('.ic')!).display).toBe(icon)
    expect(getComputedStyle(document.querySelector('nav a')!).paddingLeft).toBe(padding)
    expect(getComputedStyle(document.querySelector('.account-btn span')!).display).toBe(name)
  })
})
