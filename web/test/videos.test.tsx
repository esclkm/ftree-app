// Видео: что рисуется до нажатия, что отвечает загрузка, и что видео не попадает в сетку фото.
import {configureStore} from '@reduxjs/toolkit'
import {renderToStaticMarkup} from 'react-dom/server'
import {Provider} from 'react-redux'
import {afterEach, describe, expect, it, vi} from 'vitest'
import {ui} from '../src/app/ui'
import {loadVideo, type Media, photosOf, Videos} from '../src/app/Videos'

const video: Media = {url: '/media/v/a.mp4', kind: 'video', private: true, thumb: '/media/v/a.jpg', caption: {ru: 'Двор', pl: 'Podwórko'}}
const photo: Media = {url: '/media/b.jpg', kind: 'photo', private: false}

describe('видео', () => {
  afterEach(() => { vi.unstubAllGlobals() })
  it('в сетку фото не идут ни видео (даже открытое), ни закрытые снимки', () =>
    expect(photosOf([video, {...video, private: false}, photo, {...photo, private: true}])).toEqual([photo]))
  it('до нажатия — заставка, без самого файла', () => {
    vi.stubGlobal('localStorage', {getItem: () => null}); vi.stubGlobal('location', {search: '', pathname: '/pl/x'})
    const store = configureStore({reducer: {ui: ui.reducer}})
    const html = renderToStaticMarkup(<Provider store={store}><Videos media={[photo, video]} /></Provider>)
    expect(html).toContain('/media/v/a.jpg')
    expect(html).toContain('Podwórko')
    expect(html).not.toContain('a.mp4')
    expect(html).not.toContain('b.jpg')
  })
  it('несколько видео у одного — каждое своей плиткой, один раздел', () => {
    vi.stubGlobal('localStorage', {getItem: () => null}); vi.stubGlobal('location', {search: '', pathname: '/ru/x'})
    const store = configureStore({reducer: {ui: ui.reducer}}), more = [1, 2, 3].map(n => ({...video, url: `/media/v/${n}.mp4`}))
    const html = renderToStaticMarkup(<Provider store={store}><Videos media={more} /></Provider>)
    expect([html.split('<figure').length - 1, html.split('<section').length - 1]).toEqual([3, 1])
  })
  const answer = (status: number, type: string) => vi.stubGlobal('fetch', vi.fn(async () => new Response('x', {status, headers: {'content-type': type}})))
  it('без входа — «закрыто»', async () => { answer(403, 'text/plain'); expect(await loadVideo('/v')).toBe('locked') })
  it('файла нет, хостинг отдал главную — «не вышло»', async () => { answer(200, 'text/html'); expect(await loadVideo('/v')).toBe('failed') })
  it('отдаёт кусками — плеер берёт адрес сам, файл не качаем', async () => { answer(206, 'video/mp4'); expect(await loadVideo('/v')).toEqual({play: '/v'}) })
  it('отдаёт только целиком — играем из памяти', async () => { answer(200, 'video/mp4'); expect(await loadVideo('/v')).toEqual({play: expect.stringMatching(/^blob:/)}) })
})
