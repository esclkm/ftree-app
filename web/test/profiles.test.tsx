// «В соцсетях»: кому видно, и что до нажатия к Инстаграму ничего не уходит. Аккаунты вымышленные.
import {configureStore} from '@reduxjs/toolkit'
import type {ReactNode} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import {Provider} from 'react-redux'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import {api} from '../src/app/api'
import {embedUrl, InstagramFrame, Profiles} from '../src/app/Profiles'
import {ui} from '../src/app/ui'
import {provide} from '../src/data'

const file = {schema: 'profiles/1', people: {adult: {instagram: ['anna.yasenev'], facebook: ['profile.php?id=10000000000001']}, onlyfb: {facebook: ['ivan.yasenev']}}}

describe('профили в соцсетях', () => {
  beforeEach(() => { vi.stubGlobal('localStorage', {getItem: () => null}); vi.stubGlobal('location', {search: '', pathname: '/ru/x'}); provide({dict: inject('sampleUi').i18n, icons: inject('sampleUi').icons}) })
  afterEach(() => { vi.unstubAllGlobals() })
  const load = async (status: number, body = JSON.stringify(file), type = 'application/json') => {
    const fetch = vi.fn(async (_url: string) => new Response(body, {status, headers: {'content-type': type}}))
    vi.stubGlobal('fetch', fetch)
    const store = configureStore({reducer: {ui: ui.reducer, [api.reducerPath]: api.reducer}, middleware: d => d().concat(api.middleware)})
    await store.dispatch(api.endpoints.profiles.initiate('v1'))
    return {fetch, show: (x: ReactNode) => renderToStaticMarkup(<Provider store={store}>{x}</Provider>)}
  }

  it('вошедшему — кнопка, ссылки и пояснение; окошка и запросов к Инстаграму до нажатия нет', async () => {
    const {fetch, show} = await load(200), html = show(<Profiles id="adult" v="v1" />)
    expect(html).toContain('Показать фото из Инстаграма')
    expect(html).toContain('href="https://www.instagram.com/anna.yasenev/"')
    expect(html).toContain('href="https://www.facebook.com/profile.php?id=10000000000001"')
    expect(html).toContain('Профиль может быть закрыт')
    expect(html).not.toMatch(/<iframe|<img|<script|preconnect|\/embed/)
    expect(fetch.mock.calls.map(c => c[0])).toEqual(['/data/private/profiles.json?v=v1'])
  })
  it('после нажатия — окошко Инстаграма и строка о загрузке', async () => {
    const {show} = await load(200), html = show(<InstagramFrame name="anna.yasenev" />)
    expect(html).toContain('src="https://www.instagram.com/anna.yasenev/embed/"')
    expect(html).toContain('Инстаграм загружается')
    expect(html).toMatch(/referrerPolicy="no-referrer"/i)
  })
  it('только Фейсбук — ссылка без кнопки', async () => {
    const html = (await load(200)).show(<Profiles id="onlyfb" v="v1" />)
    expect(html).toContain('Открыть в Фейсбуке')
    expect(html).not.toContain('<button')
  })
  it('нет профиля — ничего', async () => expect((await load(200)).show(<Profiles id="nobody" v="v1" />)).toBe(''))
  it.each([401, 403])('без входа (%i) — ничего, и второй раз не спрашиваем', async status => {
    const {fetch, show} = await load(status, 'нет', 'text/plain')
    expect(show(<Profiles id="adult" v="v1" />)).toBe('')
    expect(fetch).toHaveBeenCalledTimes(1)
  })
  it('файла нет, хостинг отдал главную — ничего', async () =>
    expect((await load(200, '<!doctype html>', 'text/html')).show(<Profiles id="adult" v="v1" />)).toBe(''))
  it('имя в адресе экранируется', () => expect(embedUrl('a/../b?x')).toBe('https://www.instagram.com/a%2F..%2Fb%3Fx/embed/'))
})
