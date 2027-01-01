// @vitest-environment happy-dom
// Видео и снимки в одном окне: сетка, листание, остановка при уходе, кнопки и клавиши, память места, закрытое видео.
import {act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {Provider} from 'react-redux'
import {MemoryRouter} from 'react-router'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import {LightboxProvider} from '../src/app/Lightbox'
import {MediaGallery} from '../src/app/pages/PersonParts'
import {makeStore} from '../src/app/store'
import {lookup} from '../src/app/useIndex'
import {clock, loadVideo, savedPlace, savePlace} from '../src/app/video'
import {type Media, photosOf} from '../src/app/VideoTile'
import {provide} from '../src/data'
import {newStore} from './store'

const photo: Media = {url: '/media/a.jpg', kind: 'photo', private: false, caption: {ru: 'Во дворе'}}
const film: Media = {url: '/media/v/film.mp4', kind: 'video', private: true, thumb: '/media/v/film.jpg', seconds: 383.4, width: 1280, height: 720, caption: {ru: 'Праздник'}}
const last: Media = {url: '/media/b.jpg', kind: 'photo', private: false}
const ui = inject('sampleUi'), index = inject('sampleIndex')

// у окна теста видео не играет: подставляем пуск, паузу, время и отрезок, который уже загружен
let root: Root | undefined, asked: {url: string; range: boolean}[] = [], status = 206
const loads = vi.fn()
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  localStorage.clear(); asked = []; status = 206; loads.mockClear()
  provide({dict: ui.i18n, icons: ui.icons})
  vi.stubGlobal('fetch', vi.fn(async (url: string, o: {headers: {Range?: string}}) => {
    asked.push({url, range: !!o.headers.Range})
    return new Response('x', {status: o.headers.Range ? status : status === 403 ? 403 : 200, headers: {'content-type': 'video/mp4'}})
  }))
  const own = new WeakMap<object, {paused: boolean; at: number}>()
  const of = (v: object) => own.get(v) ?? own.set(v, {paused: true, at: 0}).get(v)!
  const P = HTMLMediaElement.prototype, define = (k: string, d: PropertyDescriptor) => vi.spyOn(P, k as 'paused', 'get').mockImplementation(d.get as () => boolean)
  vi.spyOn(P, 'play').mockImplementation(async function (this: HTMLMediaElement) { of(this).paused = false; this.dispatchEvent(new Event('play')) })
  vi.spyOn(P, 'pause').mockImplementation(function (this: HTMLMediaElement) { if (!of(this).paused) { of(this).paused = true; this.dispatchEvent(new Event('pause')) } })
  vi.spyOn(P, 'load').mockImplementation(loads)
  define('paused', {get(this: object) { return of(this).paused }})
  define('duration', {get() { return 383 }})
  vi.spyOn(P, 'currentTime', 'get').mockImplementation(function (this: object) { return of(this).at })
  vi.spyOn(P, 'currentTime', 'set').mockImplementation(function (this: object, v: number) { of(this).at = v })
})
afterEach(() => { act(() => root?.unmount()); root = undefined; document.body.innerHTML = ''; vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers() })

async function show(media: Media[]) {
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root!.render(<Provider store={newStore(makeStore)}><MemoryRouter><LightboxProvider>
    <MediaGallery media={media} ix={lookup(index)} title="Фото" /></LightboxProvider></MemoryRouter></Provider>))
}
const $ = <T extends HTMLElement>(q: string) => document.querySelector<T>(q)
const video = () => $<HTMLVideoElement>('.pl video')
const click = (e: HTMLElement | null) => act(async () => { e!.click() })
const press = (key: string, more: KeyboardEventInit = {}, on: EventTarget = document.body) => act(async () => {
  on.dispatchEvent(new KeyboardEvent('keydown', {key, code: key.length === 1 && key !== ' ' ? `Key${key.toUpperCase()}` : key, bubbles: true, cancelable: true, ...more})) })
const button = (label: string) => $<HTMLButtonElement>(`.pl [aria-label="${label}"]`)
const where = () => $('.lb-c')!.textContent
/** Сетка из снимка, видео и ещё снимка; нажали на видео — оно играет */
async function playing(media = [photo, film, last]) {
  await show(media)
  await click($('.vt > button'))
  await act(async () => { video()!.dispatchEvent(new Event('loadedmetadata')) })
}

describe('сетка', () => {
  it('видео — рядом со снимками: заставка, ▶, длина; сам файл не просим', async () => {
    await show([photo, film, last])
    expect(document.querySelectorAll('.gallery > *')).toHaveLength(3)
    expect($('.vt img')!.getAttribute('src')).toBe('/media/v/film.jpg')
    expect($('.vt-len')!.textContent).toBe('6:23')
    expect($('h2')!.textContent).toBe('Фото и видео')
    expect($('.vt > button')!.getAttribute('aria-label')).toContain('Праздник')
    expect([asked.length, document.querySelectorAll('video').length]).toEqual([0, 0])
  })
  it('одно видео — большое, по форме кадра', async () => {
    await show([{...film, width: 720, height: 1280}])
    expect($('.vt')!.className).toBe('vt big')
    expect($('.vt')!.style.getPropertyValue('--frame')).toBe(String(720 / 1280))
  })
  it('закрытого снимка нет ни в сетке, ни в окне', async () => {
    const closed = {...photo, url: '/media/secret.jpg', private: true}
    expect(photosOf([film, closed, photo])).toEqual([photo])
    await show([closed, photo, film])
    await click($('.vt > button'))
    expect(document.body.innerHTML).not.toContain('secret')
  })
})

describe('листание', () => {
  it('снимки и видео — одной лентой; до видео долистали — оно ждёт нажатия', async () => {
    await show([photo, film, last])
    await click($('.gallery a'))
    expect([where(), $('.lb-ph img')!.getAttribute('src')]).toEqual(['1 / 3', '/media/a.jpg'])
    await press('ArrowRight'); await press('ArrowRight')
    expect([where(), $('.pl-start') !== null, asked.length]).toEqual(['3 / 3', true, 0])
    expect(document.querySelectorAll('.lb-t button')).toHaveLength(3)
    expect(document.querySelectorAll('.lb-t .vt-play')).toHaveLength(1)
    await press('ArrowLeft')
    expect($('.lb-ph img')!.getAttribute('src')).toBe('/media/b.jpg')
  })
  it('перелистнули или закрыли — видео остановлено, файл отпущен', async () => {
    for (const leave of ['.lb-n', '.lb-t button', '.lb-x']) {
      await playing()
      const v = video()!
      expect(v.paused).toBe(false)
      loads.mockClear()
      await click($(leave))
      expect([v.paused, v.hasAttribute('src'), loads.mock.calls.length, video()], leave).toEqual([true, false, 1, null])
      act(() => root!.unmount()); document.body.innerHTML = ''
    }
  })
  const swipe = (q: string, dx: number) => act(async () => {
    const at = (x: number) => ({touches: [{clientX: x, clientY: 9}], changedTouches: [{clientX: x, clientY: 9}]})
    for (const [type, x] of [['touchstart', 200], ['touchend', 200 + dx]] as const) $(q)!.dispatchEvent(Object.assign(new Event(type, {bubbles: true}), at(x)))
  })
  it('палец по кадру листает, по полосе перемотки — нет', async () => {
    await playing()
    await swipe('.pl-seek', -150)
    expect(where()).toBe('3 / 3')
    await swipe('.pl video', 150)
    expect(where()).toBe('2 / 3')
  })
})

describe('клавиши', () => {
  it('стрелки: играет — мотают, на паузе — листают, с Shift — листают всегда', async () => {
    await playing()
    await press('ArrowRight'); await press('ArrowRight'); await press('ArrowLeft')
    expect([video()!.currentTime, where()]).toEqual([5, '3 / 3'])
    await press(' ')
    expect(video()!.paused).toBe(true)
    await press('ArrowRight', {}, $('.pl-seek')!)
    expect([video()!.currentTime, where()], 'выбрана полоса — мотает и на паузе').toEqual([10, '3 / 3'])
    await press('ArrowLeft')
    expect(where()).toBe('2 / 3')
    await click(document.querySelectorAll<HTMLElement>('.lb-t button')[2]); await click($('.pl-start'))
    expect(video()!.paused).toBe(false)
    await press('ArrowLeft', {shiftKey: true})
    expect(where()).toBe('2 / 3')
  })
  it('M — звук, F — на весь экран, Esc — закрыть; на весь экран Esc окно не закрывает', async () => {
    await playing()
    const full = vi.fn(async () => {})
    $('.pl')!.requestFullscreen = full
    await press('m')
    expect(video()!.muted).toBe(true)
    await press('ь', {code: 'KeyM'})
    expect(video()!.muted, 'русская раскладка').toBe(false)
    await press('f')
    expect(full).toHaveBeenCalledOnce()
    Object.defineProperty(document, 'fullscreenElement', {configurable: true, value: $('.pl')})
    await press('Escape')
    expect($('.lb')).not.toBeNull()
    Object.defineProperty(document, 'fullscreenElement', {configurable: true, value: null})
    await press('Escape')
    expect($('.lb')).toBeNull()
  })
  it('пробел на выбранной кнопке — её нажатие, а не пауза', async () => {
    await playing()
    await press(' ', {}, button('Выключить звук')!)
    expect(video()!.paused).toBe(false)
  })
  it('Tab ходит только по окну; закрыли — выбрана та же плитка', async () => {
    await show([photo, film])
    const tile = $('.vt > button')!
    tile.focus()
    await click(tile)
    expect(document.activeElement).toBe($('.lb'))
    const all = [...document.querySelectorAll<HTMLElement>('.lb a[href], .lb button, .lb input')]
    all.at(-1)!.focus(); await press('Tab')
    expect(document.activeElement).toBe(all[0])
    await press('Tab', {shiftKey: true})
    expect(document.activeElement).toBe(all.at(-1))
    await press('Escape')
    expect(document.activeElement).toBe(tile)
  })
})

describe('плеер', () => {
  it('нажатие на кадр — пауза и дальше; скорость меняется', async () => {
    await playing()
    await click(video()); expect(video()!.paused).toBe(true)
    await click(video()); expect(video()!.paused).toBe(false)
    await click(button('Скорость: 1')); expect(video()!.playbackRate).toBe(1.25)
  })
  it('кнопки прячутся, пока играет, и стоят на паузе; палец сначала их показывает', async () => {
    vi.useFakeTimers()
    await playing()
    act(() => { vi.advanceTimersByTime(3100) })
    expect($('.pl')!.className).toBe('pl quiet')
    await act(async () => { video()!.dispatchEvent(Object.assign(new Event('pointerdown', {bubbles: true}), {pointerType: 'touch'})); video()!.click() })
    expect([$('.pl')!.className, video()!.paused]).toEqual(['pl', false])
    await click(button('Пауза'))
    act(() => { vi.advanceTimersByTime(9000) })
    expect($('.pl')!.className).toBe('pl')
  })
  it('закрытое: объяснение и вход, адреса файла нет; заставку не дали — тёмное поле', async () => {
    status = 403
    await show([photo, film])
    await act(async () => { $('.vt img')!.dispatchEvent(new Event('error')) })
    expect([$('.vt img'), $('.vt .vt-play') !== null]).toEqual([null, true])
    await click($('.vt > button'))
    expect($('.pl')!.textContent).toContain('открывается после входа')
    expect($('.pl a')!.getAttribute('href')).toMatch(/^\/login\?back=/)
    expect([video(), $('.pl')!.innerHTML.includes('film.mp4')]).toEqual([null, false])
  })
  it('кусками не сыграло — берём целиком, и память потом отдаём', async () => {
    const free = vi.spyOn(URL, 'revokeObjectURL')
    await playing()
    expect(video()!.getAttribute('src')).toBe('/media/v/film.mp4')
    await act(async () => { video()!.dispatchEvent(new Event('error')) })
    const blob = video()!.getAttribute('src')!
    expect([blob.startsWith('blob:'), asked.map(x => x.range)]).toEqual([true, [true, false]])
    await click($('.lb-x'))
    expect(free).toHaveBeenCalledWith(blob)
  })
  it('закрыли, пока грузилось, — играть уже нечего, память отдана', async () => {
    const free = vi.spyOn(URL, 'revokeObjectURL')
    let give = (_: Response) => {}
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(r => { give = r })))
    await show([photo, film])
    await click($('.vt > button')); await click($('.lb-x'))
    await act(async () => { give(new Response('x', {status: 200, headers: {'content-type': 'video/mp4'}})); await new Promise(r => setTimeout(r, 20)) })
    expect(free).toHaveBeenCalledOnce()
  })
})

describe('место, где остановились', () => {
  it('закрыли на 2:14 — в другой раз продолжаем, можно и сначала', async () => {
    await playing()
    video()!.currentTime = 134
    await click($('.lb-x'))
    await click($('.gallery a')); await press('ArrowLeft')
    expect($('.pl-start')!.textContent).toContain('Продолжить с 2:14')
    await click($('.pl-start'))
    await act(async () => { video()!.dispatchEvent(new Event('loadedmetadata')) })
    expect([video()!.currentTime, $('.pl-hint')!.textContent]).toEqual([134, 'Продолжаем с 2:14С начала'])
    await click($('.pl-hint button'))
    expect([video()!.currentTime, $('.pl-hint')]).toEqual([0, null])
  })
  it('самое начало и самый конец не помним; помним не больше пятидесяти', () => {
    for (const s of [2, 380]) { savePlace('/v', 100, 383); savePlace('/v', s, 383); expect(savedPlace('/v')).toBe(0) }
    for (let i = 0; i < 60; i++) savePlace(`/v${i}`, 100, 383)
    expect([savedPlace('/v9'), savedPlace('/v10'), savedPlace('/v59')]).toEqual([0, 100, 100])
  })
  it('хранилище закрыто или испорчено — видео всё равно играет', async () => {
    localStorage.setItem('video_at', '[oops'); expect(savedPlace('/v')).toBe(0)
    const closed = (k: string) => { if (k === 'video_at') throw new Error('closed'); return null }
    vi.stubGlobal('localStorage', {getItem: closed, setItem: closed})
    await playing()
    video()!.currentTime = 134
    await click($('.lb-x'))
    expect($('.lb')).toBeNull()
  })
})

describe('чем играть', () => {
  const answer = (code: number, type: string) => vi.stubGlobal('fetch', vi.fn(async () => new Response('x', {status: code, headers: {'content-type': type}})))
  it('без входа — «закрыто»', async () => { answer(403, 'text/plain'); expect(await loadVideo('/v')).toBe('locked') })
  it('файла нет, хостинг отдал главную — «не вышло»', async () => { answer(200, 'text/html'); expect(await loadVideo('/v')).toBe('failed') })
  it('отдаёт кусками — плеер берёт адрес сам, файл не качаем', async () => { answer(206, 'video/mp4'); expect(await loadVideo('/v')).toEqual({play: '/v'}) })
  it('отдаёт только целиком — играем из памяти', async () => { answer(200, 'video/mp4'); expect(await loadVideo('/v')).toEqual({play: expect.stringMatching(/^blob:/)}) })
  it('длина словами', () => expect([0, 59.9, 383.4, 3725, NaN].map(clock)).toEqual(['0:00', '0:59', '6:23', '1:02:05', '0:00']))
})
