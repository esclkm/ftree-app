// @vitest-environment happy-dom
// Альбом события с семейным видео: виден без снимков, отбор по годам и поиск его находят, видео стоит выше снимков,
// а закрытая заставка (403) не ломает плитку.
import {act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {Provider} from 'react-redux'
import {createMemoryRouter, RouterProvider} from 'react-router'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import {api} from '../src/app/api'
import {LightboxProvider} from '../src/app/Lightbox'
import {AlbumPage, GalleryIndex} from '../src/app/pages/Gallery'
import {makeStore} from '../src/app/store'
import {provide} from '../src/data'
import type {GalleryFile} from '../src/data/schema.gen'
import {newStore} from './store'

const index = inject('sampleIndex'), ui = inject('sampleUi')
const film = (n: string) => ({url: `/media/v/${n}.mp4`, kind: 'video' as const, private: true, thumb: `/media/v/${n}.jpg`, caption: {ru: 'Плёнка дедушки'}})
const shot = {url: '/media/l/a.jpg', thumb: '/media/s/a.jpg', year: 1962, year_txt: '1962', desc: 'За столом'}
const gallery: GalleryFile = {schema: 'gallery/1', albums: [
  {slug: 'oba', names: {ru: 'Юбилей'}, kind: 'theme', year: 1962, videos: [film('oba')], photos: [shot]},
  {slug: 'prazdnik', names: {ru: 'Праздник'}, kind: 'theme', year: 1985, videos: [film('fest')], photos: []}]}

let root: Root | undefined
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  localStorage.clear()
  provide({dict: ui.i18n, icons: ui.icons})
})
afterEach(() => { act(() => root?.unmount()); root = undefined; document.body.innerHTML = ''; vi.unstubAllGlobals() })

async function show(path: string) {
  const store = newStore(makeStore)
  store.dispatch(api.util.upsertQueryData('index', undefined, index))
  store.dispatch(api.util.upsertQueryData('gallery', index.built, gallery))
  const router = createMemoryRouter([{path: '/ru/gallery/events', element: <GalleryIndex tab="events" />}, {path: '/ru/gallery/:slug', element: <AlbumPage />}], {initialEntries: [path]})
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root!.render(<Provider store={store}><LightboxProvider><RouterProvider router={router} /></LightboxProvider></Provider>))
}
const tiles = () => [...document.querySelectorAll<HTMLElement>('.album')]
const names = () => tiles().map(x => x.querySelector('b')!.textContent)

describe('список событий', () => {
  it('альбом без снимков виден, с заставкой и годом; где есть снимок — обложка снимок', async () => {
    await show('/ru/gallery/events')
    expect(names()).toEqual(['Юбилей', 'Праздник'])
    expect(tiles().map(x => x.querySelector('.cover img')!.getAttribute('src'))).toEqual(['/media/s/a.jpg', '/media/v/fest.jpg'])
    expect(tiles()[1].textContent).toContain('Видео: 1 · 1985')
    expect(tiles()[1].textContent).not.toContain('0 фото')
  })
  it('заставка закрыта — вместо битой картинки поле со значком', async () => {
    await show('/ru/gallery/events')
    await act(async () => { tiles()[1].querySelector('.cover img')!.dispatchEvent(new Event('error')) })
    expect(tiles()[1].querySelector('.cover img')).toBeNull()
    expect(tiles()[1].querySelector('.cover .vt-play')).not.toBeNull()
  })
  it.each([['?from=1980&to=1980', ['Праздник']], ['?from=1960&to=1960', ['Юбилей']], ['?from=1970&to=1970', []], ['?q=праздник', ['Праздник']], ['?q=плёнка', ['Юбилей', 'Праздник']], ['?q=столом', ['Юбилей']]])(
    'отбор %s', async (query, want) => { await show(`/ru/gallery/events${query}`); expect(names()).toEqual(want) })
})

describe('страница альбома', () => {
  it('без снимков — видео есть, «0 фото» и «ничего за эти годы» нет', async () => {
    await show('/ru/gallery/prazdnik?from=1920&to=1920')
    expect(document.querySelectorAll('.vt.big')).toHaveLength(1)
    expect(document.querySelector('.hero')!.textContent).toContain('1985 · Видео: 1')
    expect(document.body.textContent).not.toContain('0 фото')
    expect(document.querySelector('p.note')).toBeNull()
  })
  it('видео — выше снимков', async () => {
    await show('/ru/gallery/oba')
    const video = document.querySelector('.vt.big')!, photo = document.querySelector('.ph-card')!
    expect(video.compareDocumentPosition(photo) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
  it('видео и снимки альбома листаются в одном окне', async () => {
    await show('/ru/gallery/oba')
    await act(async () => { document.querySelector<HTMLElement>('.ph-card a')!.click() })
    expect([document.querySelector('.lb-c')!.textContent, document.querySelector('.lb-ph img')!.getAttribute('src')]).toEqual(['2 / 2', '/media/l/a.jpg'])
    await act(async () => { document.querySelector<HTMLElement>('.lb-p')!.click() })
    expect(document.querySelector('.pl-start img')!.getAttribute('src')).toBe('/media/v/oba.jpg')
  })
})
