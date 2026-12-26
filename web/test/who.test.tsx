// @vitest-environment happy-dom
// «Кто на фото?» — настоящими нажатиями: ответы, отметка пропущенного лица, память после закрытия страницы, предпросмотр и отправка
// подставному серверу. Люди вымышленные.
import {act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {Provider} from 'react-redux'
import {MemoryRouter, Route, Routes} from 'react-router'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import type {WhoFile} from '../src/data/schema.gen'
import type {Payload} from '../src/app/notes/outbox'
import {FamilyPhotos, WhoList, WhoPage} from '../src/app/pages/Who'
import {type AppStore, makeStore} from '../src/app/store'
import {boxAt, toNote} from '../src/app/who/answers'
import {provide} from '../src/data'

const index = inject('sampleIndex'), [anna, ivan] = index.people.filter(p => !p.unknown)
const pair: WhoFile['photos'][number] = {id: '0a1b2c3d', url: '/media/l/a.jpg', thumb: '/media/s/a.jpg', w: 1000, h: 500, title: 'Двое на скамье', when: 'около 1968', state: 'guess', collection: 'aaaaaaaa', ask: ['where'],
  people: [{n: 1, box: [0.1, 0.2, 0.2, 0.4], status: 'guess', person: anna.id, basis: 'по платью'}, {n: 2, box: [0.6, 0.2, 0.7, 0.4], status: 'unknown'}], others: [ivan.id]}
const crowd: WhoFile['photos'][number] = {id: '11111111', url: '/media/l/b.jpg', thumb: '/media/s/b.jpg', w: 800, h: 600, state: 'todo', people: [{n: 1, box: [0.1, 0.1, 0.2, 0.2], status: 'unknown'}]}

const solved: WhoFile['photos'][number] = {id: '22222222', url: '/media/c.jpg', thumb: '/media/s/c.jpg', w: 800, h: 600, state: 'done', title: 'Свадьба', when: '1970', collection: 'bbbbbbbb',
  people: [{n: 1, box: [0.1, 0.1, 0.2, 0.2], status: 'known', person: anna.id}, {n: 2, box: [0.5, 0.1, 0.6, 0.2], status: 'skip'}]}
const collections = [{id: 'aaaaaaaa', title: 'Альбом Дубовых'}, {id: 'bbbbbbbb', title: 'Альбом Ясеневых'}]

// хранилище берёт requestAnimationFrame себе, и отложенный им вызов может прийти, когда окна теста уже нет (так упало на GitHub);
// без него — обычный таймер, которому окно не нужно
function newStore(): AppStore {
  const frame = window.requestAnimationFrame
  Object.assign(window, {requestAnimationFrame: undefined})
  try { return makeStore() } finally { window.requestAnimationFrame = frame }
}
let root: Root, posted: Payload[], me: object, store: AppStore
const json = (x: object, status = 200) => new Response(JSON.stringify(x), {status, headers: {'content-type': 'application/json'}})
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  Element.prototype.scrollIntoView = () => {}
  localStorage.clear()
  sessionStorage.clear()
  provide({dict: inject('sampleUi').i18n, icons: inject('sampleUi').icons})
  posted = []
  me = {on: true, google: true, who: 'linked', mail: 'anna@example.com'}
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url.startsWith('/data/index.json')) return json(index)
    if (url.startsWith('/data/who.json')) return json({schema: 'who/1', collections, photos: [pair, crowd], done: [solved]})
    if (url !== '/api/notes') return json({}, 404)
    if (init?.method !== 'POST') return json(me)
    posted.push(JSON.parse(String(init.body)))
    return json({sent: true}, 201)
  }))
})
afterEach(() => { act(() => root.unmount()); document.body.innerHTML = ''; vi.unstubAllGlobals(); vi.restoreAllMocks() })

async function mount(at: string) {
  localStorage.setItem('lang', 'ru')
  store = newStore()
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root.render(<Provider store={store}><MemoryRouter initialEntries={[at]}><Routes>
    <Route path="/ru/who" element={<WhoList />} /><Route path="/ru/who/:id" element={<WhoPage />} /><Route path="/ru/gallery/family" element={<FamilyPhotos />} /></Routes></MemoryRouter></Provider>))
  await vi.waitFor(() => expect(document.querySelector('.who')).toBeTruthy())
}
const reopen = async (at: string) => { act(() => root.unmount()); document.body.innerHTML = ''; await mount(at) }
const row = (k: string) => document.querySelector<HTMLElement>(`.who-row[data-n="${k}"]`)!
const press = async (where: ParentNode, text: string) => {
  const b = [...where.querySelectorAll<HTMLElement>('button, a')].find(x => x.textContent === text)
  expect(b, text).toBeTruthy()
  await act(async () => b!.click())
}
async function type(x: Element | null, text: string) {
  const proto = x instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(x, text)
    x!.dispatchEvent(new Event('input', {bubbles: true}))
  })
}
const PAGE = '/ru/who/0a1b2c3d'

describe('страница снимка', () => {
  it('догадка с опорой; «Да», «может быть, это», слова — и всё помнится после закрытия', async () => {
    await mount(PAGE)
    expect(row('1').textContent).toContain(`Это ${anna.names.ru}?`)
    expect(row('1').textContent).toContain('по платью')
    await press(row('1'), 'Да')
    await press(row('2'), 'Это…')
    await press(row('2'), ivan.names.ru)
    await reopen(PAGE)
    expect(row('1').textContent).toContain(`да, это ${anna.names.ru}`)
    expect(row('2').textContent).toContain(`это ${ivan.names.ru}`)
    await press(row('2'), 'Изменить')
    await press(row('2'), 'Это…')
    await type(row('2').querySelector('input[type=text]'), 'Анна, соседка')
    await press(row('2'), 'Готово')
    expect(store.getState().who[pair.id].people[2]).toEqual({answer: 'is', label: 'Анна, соседка'})
  })
  it('«Нет» — и сразу можно сказать, кто это', async () => {
    await mount(PAGE)
    await press(row('1'), 'Нет')
    expect(row('1').textContent).toContain(`нет, это не ${anna.names.ru}`)
    await press(row('1'), 'Это…')
    await press(row('1'), ivan.names.ru)
    expect(store.getState().who[pair.id].people[1]).toEqual({answer: 'is', person: ivan.id, label: ivan.names.ru})
  })
  it('отметить пропущенное лицо; снимок без ответов из памяти уходит', async () => {
    await mount(PAGE)
    await press(document, 'Отметить ещё одного человека')
    const pic = document.querySelector<HTMLElement>('.who-pic')!
    vi.spyOn(pic, 'getBoundingClientRect').mockReturnValue({left: 0, top: 0, width: 1000, height: 500} as DOMRect)
    await act(async () => { pic.dispatchEvent(new MouseEvent('click', {bubbles: true, clientX: 400, clientY: 250})) })
    const [added] = store.getState().who[pair.id].added
    expect(added.box[0]).toBeLessThan(0.4)
    expect(added.box[2]).toBeGreaterThan(0.4)
    expect(toNote(pair, store.getState().who[pair.id], 'ru')).toBeNull()  // отметка без ответа — отправлять нечего
    await press(row('+0'), 'Не знаю')
    expect(toNote(pair, store.getState().who[pair.id], 'ru')!.who!.people).toEqual([{n: null, box: added.box, answer: 'unknown', person: undefined, label: undefined}])
    await press(row('+0'), 'Убрать отметку')
    expect(store.getState().who).toEqual({})
  })
  it('случайный человек и «уже не узнать»: слова вместо «не узнать» снимают его', async () => {
    await mount(PAGE)
    await press(row('2'), 'Случайный человек')
    const lost = [...document.querySelectorAll('.who-about button')]
    expect(lost.map(x => x.textContent)).toEqual(['Уже не узнать'])  // спрашиваем только «где»: «когда» известно
    await press(document.querySelector('.who-about')!, 'Уже не узнать')
    const out = () => toNote(pair, store.getState().who[pair.id], 'ru', 'Альбом Дубовых')!.who!
    expect(out()).toMatchObject({people: [{n: 2, answer: 'skip'}], lost: ['where'], where: '', collection: 'Альбом Дубовых'})
    // поле заполнено тем, что записано: пока не поправили — это не ответ
    const [, when, where] = document.querySelectorAll<HTMLTextAreaElement>('.who-about textarea')
    expect(when.value).toBe('около 1968')
    await type(when, 'лето 1968')
    expect(out()).toMatchObject({when: 'лето 1968', what: ''})
    await type(when, 'около 1968')
    expect(out().when).toBe('')
    await type(where, 'в саду')
    expect(out()).toMatchObject({lost: [], where: 'в саду'})
  })
  it('разобранный снимок: ссылка не ведёт в пустоту — кто на нём и дорога в галерею', async () => {
    await mount('/ru/who/22222222')
    expect(document.querySelector('.who-form')).toBeNull()
    expect(document.querySelector('.who')!.textContent).toContain('Снимок распознан')
    expect(document.querySelector('.who-solved ul')!.textContent).toBe(anna.names.ru)
    expect(document.querySelector('.who-solved a.btn')!.getAttribute('href')).toBe('/ru/gallery/family?c=bbbbbbbb')
  })
  it('рамка отметки не выходит за край', () => {
    for (const [x, y] of [[0, 0], [1, 1], [0.5, 0.99]]) {
      const b = boxAt({people: [], w: 400, h: 3000}, x, y)
      expect(b.every(v => v >= 0 && v <= 1) && b[0] < b[2] && b[1] < b[3], String(b)).toBe(true)
    }
  })
  it('нет такого снимка', async () => {
    localStorage.setItem('lang', 'ru')
    store = newStore()
    root = createRoot(document.body.appendChild(document.createElement('div')))
    await act(async () => root.render(<Provider store={store}><MemoryRouter initialEntries={['/ru/who/ffffffff']}><Routes><Route path="/ru/who/:id" element={<WhoPage />} /></Routes></MemoryRouter></Provider>))
    await vi.waitFor(() => expect(document.querySelector('.status')?.textContent).not.toContain('…'))
    expect(document.querySelector('.who-form')).toBeNull()
  })
})

describe('список и отправка', () => {
  it('отбор и поиск по имени человека', async () => {
    await mount('/ru/who?f=guess')
    expect(document.querySelectorAll('.who-tile')).toHaveLength(1)
    await reopen(`/ru/who?q=${encodeURIComponent(ivan.names.ru)}`)
    expect([...document.querySelectorAll('.who-tile b')].map(x => x.textContent)).toEqual(['Двое на скамье'])
    await reopen('/ru/who')
    expect(document.querySelectorAll('.who-tile')).toHaveLength(2)
  })
  it('коллекция: отбор по ссылке; разобранные — в галерее по коллекциям, а в списке их нет', async () => {
    const titles = () => [...document.querySelectorAll('.who-tile b')].map(x => x.textContent)
    await mount('/ru/who?c=aaaaaaaa')
    expect(titles()).toEqual(['Двое на скамье'])
    expect(document.querySelector('.who-tile-coll')!.textContent).toBe('Альбом Дубовых')
    await reopen('/ru/who?c=bbbbbbbb')
    expect(titles()).toEqual([])
    expect(document.querySelector('.who')!.textContent).toContain('В этой коллекции все снимки разобраны')
    await reopen('/ru/gallery/family')
    expect(titles()).toEqual(['Свадьба'])
    expect(document.querySelector('.who-group')!.textContent).toBe('Альбом Ясеневых')
  })
  it('уходят все отвеченные снимки разом — ровно то, что в предпросмотре; потом память чистая', async () => {
    await mount(PAGE)
    await press(row('1'), 'Да')
    await type(document.querySelectorAll('.who-about textarea')[1], 'лето 1967')
    await reopen('/ru/who/11111111')
    await press(row('1'), 'Не знаю')
    await press(document, 'Посмотреть и отправить')
    const dialog = document.querySelector('dialog')!
    expect(dialog.textContent).toContain(`да, это ${anna.names.ru}`)
    expect(dialog.textContent).toContain('лето 1967')
    expect(posted).toHaveLength(0)
    await act(async () => dialog.querySelector<HTMLElement>('footer button')!.click())
    expect(posted[0].notes).toMatchObject([
      {type: 'photo', id: pair.id, page: PAGE, who: {people: [{n: 1, box: pair.people[0].box, answer: 'yes', person: anna.id, label: anna.names.ru}], when: 'лето 1967'}},
      {type: 'photo', id: crowd.id, who: {people: [{n: 1, answer: 'unknown'}]}}])
    expect(store.getState().who).toEqual({})
    expect(JSON.parse(localStorage.getItem('who-answers')!)).toEqual({})
  })
  it('отправка не настроена — так и сказано, ответы целы', async () => {
    me = {on: false, google: false, who: 'none', mail: null}
    await mount(PAGE)
    await press(row('1'), 'Да')
    expect(document.querySelector('.who-send')!.textContent).toContain('Отправка сейчас не работает')
    expect(store.getState().who[pair.id]).toBeTruthy()
  })
  it('испорченная память не ломает страницу', async () => {
    localStorage.setItem('who-answers', '{"0a1b2c3d": {"people": 5}, "x": null}')
    await mount(PAGE)
    expect(row('1')).toBeTruthy()
  })
})
