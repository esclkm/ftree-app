// @vitest-environment happy-dom
// Шапка: гостю — «Войти» с возвратом на ту же страницу, вошедшему — меню с тем, кто он. Люди вымышленные.
import {act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {Provider} from 'react-redux'
import {MemoryRouter} from 'react-router'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import {Account} from '../src/app/Account'
import type {Me} from '../src/app/api'
import {makeStore} from '../src/app/store'
import {provide} from '../src/data'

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

async function show(me: Partial<Me> | null) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => url === '/api/notes' ? me ? json({on: true, google: true, mail: null, ...me}) : json({error: 'closed'}, 403) : json(index)))
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root!.render(<Provider store={makeStore()}><MemoryRouter initialEntries={['/ru/people/x?a=1#b']}><Account /></MemoryRouter></Provider>))
  await act(async () => {})
}
const back = '?back=%2Fru%2Fpeople%2Fx%3Fa%3D1%23b'
const button = () => document.querySelector<HTMLButtonElement>('button.account-btn, button.icon-btn')
const open = async () => { await act(async () => button()!.click()); return document.querySelector('.account')! }
const links = (x: Element) => [...x.querySelectorAll('a')].map(a => [a.textContent, a.getAttribute('href')])

describe('кнопка входа', () => {
  it.each<[string, Partial<Me> | null]>([['гость', {who: 'guest'}], ['сервер не ответил', null]])('%s — «Войти», вернёт на ту же страницу', async (_, me) => {
    await show(me)
    expect(links(document.body)).toEqual([['Войти', `/login${back}`]])
    expect(button()).toBeNull()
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
