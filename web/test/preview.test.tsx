// @vitest-environment happy-dom
// Предпросмотр перед отправкой — настоящими нажатиями: панель заметок и форма «Заметили ошибку?» на одной странице, подставной
// сервер запоминает, что ему прислали. Люди вымышленные.
import {act, type ReactElement} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {Provider} from 'react-redux'
import {MemoryRouter} from 'react-router'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import type {Me} from '../src/app/api'
import {type Note, noteKey, type Subject} from '../src/app/notes/model'
import {NotesPanel} from '../src/app/notes/NotesPanel'
import {draftKey, type Payload, pageOf, pick, selected, UNPICKED} from '../src/app/notes/outbox'
import {NoteScope} from '../src/app/notes/scope'
import {FixForm} from '../src/app/notes/Send'
import {type AppStore, makeStore} from '../src/app/store'
import {provide} from '../src/data'
import {newStore} from './store'

const savva: Subject = {type: 'person', id: 'aaa-001-aaa-001', name: 'Савва Ясенев', path: '/people/savva-yasenev'}
const luker: Subject = {type: 'person', id: 'bbb-001-bbb-001', name: 'Лукерья Дубова', path: '/people/lukerya-dubova'}
const make = (subject: Subject, where: string, text: string, comment: string): Note => {
  const n = {subject, kind: 'lifeline' as const, where, text, lang: 'ru' as const}
  return {...n, key: noteKey(n), comment, at: 0}
}
const a = make(savva, 'строка 1', '1944 — переезд', 'Не 1944, а 1945'), a2 = make(savva, 'строка 2', '1950 — учёба', '')
const b = make(luker, 'строка 3', '1912 — родилась', ''), c = make(luker, 'строка 4', '1930 — брак', 'Год другой')

let root: Root, posted: Payload[], answer: () => Promise<Response>, me: Partial<Me>, store: AppStore
const json = (x: object, status: number) => new Response(JSON.stringify(x), {status, headers: {'content-type': 'application/json'}})
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  // как в браузере: под открытым окном фокус не ставится (happy-dom этого не умеет)
  const focus = HTMLElement.prototype.focus
  vi.spyOn(HTMLElement.prototype, 'focus').mockImplementation(function (this: HTMLElement) {
    const d = document.querySelector('dialog[open]')
    if (!d || d.contains(this)) focus.call(this)
  })
  localStorage.clear()
  sessionStorage.clear()
  provide({dict: inject('sampleUi').i18n, icons: inject('sampleUi').icons})
  posted = []
  me = {on: true, google: true, who: 'linked', mail: 'anna@example.com'}
  answer = async () => json({sent: true}, 201)
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url !== '/api/notes') return json({}, 404)
    if (init?.method !== 'POST') return json(me, 200)
    posted.push(JSON.parse(String(init.body)))
    return answer()
  }))
})
afterEach(() => { act(() => root.unmount()); document.body.innerHTML = ''; vi.unstubAllGlobals(); vi.restoreAllMocks() })

const seed = (items: Note[], general = '') => localStorage.setItem('notes', JSON.stringify({open: true, general, items}))
async function mount(at: string, what: ReactElement = <NotesPanel />) {
  // язык — из адреса страницы, а его здесь ведёт MemoryRouter: у документа — русский по умолчанию
  localStorage.setItem('lang', 'ru')
  store = newStore(makeStore)
  const host = document.body.appendChild(document.createElement('div'))
  root = createRoot(host)
  await act(async () => root.render(<Provider store={store}><MemoryRouter initialEntries={[at]}>{what}</MemoryRouter></Provider>))
}
const remount = async (at: string, what?: ReactElement) => { act(() => root.unmount()); document.body.innerHTML = ''; await mount(at, what) }
const $ = <T extends HTMLElement>(q: string) => document.querySelector<T>(q)
const byText = (text: string | RegExp) => [...document.querySelectorAll<HTMLButtonElement>('button')].find(x => typeof text === 'string' ? x.textContent === text : text.test(x.textContent ?? ''))
const click = async (x: HTMLElement | null | undefined) => { expect(x).toBeTruthy(); await act(async () => x!.click()) }
const ticks = () => [...document.querySelectorAll<HTMLInputElement>('dialog input[type=checkbox]')].map(x => [x.closest('label')!.textContent, x.checked])
const tick = (part: string) => [...document.querySelectorAll<HTMLInputElement>('dialog input[type=checkbox]')].find(x => x.closest('label')!.textContent!.includes(part))
const open = () => click(byText('Посмотреть и отправить'))
const last = () => $<HTMLButtonElement>('dialog footer button')!
async function type(x: HTMLTextAreaElement, text: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(x, text)
    x.dispatchEvent(new Event('input', {bubbles: true}))
  })
}
const left = () => store.getState().notes.items.map(n => n.where)

describe('предпросмотр панели', () => {
  it('открыть — ничего не отправить; показано всё собранное, чужое — без галочки', async () => {
    seed([a, b, c], 'Общее слово')
    await mount('/ru/people/savva-yasenev')
    await open()
    expect($<HTMLDialogElement>('dialog')!.open).toBe(true)
    expect(posted).toHaveLength(0)
    expect(ticks()).toEqual([['Общее', false], ['Строка линии жизни · строка 1', true], ['Строка линии жизни · строка 3', false], ['Строка линии жизни · строка 4', false]])
    expect(last().textContent).toBe('Отправить 1 из 4')
    expect($('dialog')!.textContent).toContain('anna@example.com')
  })
  it('у страницы своих заметок нет — отмечено всё', async () => {
    seed([a, b], 'Общее слово')
    await mount('/ru/map')
    await open()
    expect(ticks().map(x => x[1])).toEqual([true, true, true])
  })
  it('уходит только отмеченное и исчезает из панели; остальное остаётся', async () => {
    seed([a, b, c], 'Общее слово')
    await mount('/ru/people/savva-yasenev')
    await open()
    await click(tick('строка 4'))
    await click(last())
    expect(posted).toHaveLength(1)
    expect(posted[0].notes.map(n => n.id)).toEqual([savva.id, luker.id])
    expect(posted[0].general).toBe('')
    expect(JSON.stringify(posted[0])).not.toMatch(/строка 3|1912|Общее слово/)
    expect(left()).toEqual(['строка 3'])
    expect(store.getState().notes.general).toBe('Общее слово')
    expect($('dialog')).toBeNull()
    expect(document.activeElement?.textContent).toBe('Отправлено владельцу сайта. Спасибо!')
  })
  it('что показано, то и ушло: каждое поле видно в окне, убранный текст и правка комментария — тоже', async () => {
    seed([a, c, {...b, photo: {url: '/media/l/abc123_Вокзал.jpg', source: 'альбом'}, kind: 'photo'}])
    await mount('/ru/map')
    await open()
    await click(byText('Не отправлять этот текст со страницы'))
    await type($<HTMLTextAreaElement>('dialog textarea')!, 'Точно 1945')
    const shown = $('dialog')!.textContent! + [...document.querySelectorAll<HTMLTextAreaElement>('dialog textarea')].map(x => x.value).join()
    await click(last())
    const [first, ...rest] = posted[0].notes
    expect(first).not.toHaveProperty('quote')
    expect(first.comment).toBe('Точно 1945')
    expect(rest.map(n => n.quote)).toEqual(['1930 — брак', '1912 — родилась'])
    for (const n of posted[0].notes) for (const x of [n.title, n.what, n.quote, n.photo, n.comment, n.page]) if (x) expect(shown).toContain(x)
    expect(shown).not.toContain('1944 — переезд')
    expect(rest[1].photo).toBeTruthy()
  })
  it('убранный текст можно вернуть; из самой заметки он не пропадает', async () => {
    seed([a])
    await mount('/ru/map')
    await open()
    await click(byText('Не отправлять этот текст со страницы'))
    expect($('dialog')!.textContent).toContain('Текст со страницы не уйдёт')
    expect(store.getState().notes.items[0].text).toBe('1944 — переезд')
    await click(byText('Вернуть текст'))
    await click(last())
    expect(posted[0].notes[0].quote).toBe('1944 — переезд')
  })
  it('«снять все» — отправить нельзя, «отметить все» — можно', async () => {
    seed([a, b], 'Общее слово')
    await mount('/ru/map')
    await open()
    await click(byText('Снять все'))
    expect([last().textContent, last().disabled]).toEqual(['Отправить 0 из 3', true])
    await click(last())
    expect(posted).toHaveLength(0)
    await click(byText('Отметить все'))
    expect([last().textContent, last().disabled]).toEqual(['Отправить 3 из 3', false])
  })
  it('без слов — «без пояснения», но отправить можно', async () => {
    seed([a, a2])
    await mount('/ru/people/savva-yasenev')
    await open()
    expect($('dialog')!.textContent!.match(/без пояснения/g)).toHaveLength(1)
    expect(last().disabled).toBe(false)
  })
  it.each<[string, () => Promise<Response>, string]>([['GitHub не принял', async () => json({error: 'failed'}, 502), 'Не отправлено'],
    ['рано', async () => json({error: 'limit', seconds: 600}, 429), 'через 10 мин'], ['нет связи', async () => { throw new TypeError('offline') }, 'Ответа нет']])(
    '%s: заметки, выбор и правка остаются, окно открыто', async (_, bad, words) => {
      seed([a, b, c])
      await mount('/ru/people/savva-yasenev')
      await open()
      await click(tick('строка 4'))
      await click(byText('Не отправлять этот текст со страницы'))
      const before = ticks()
      answer = bad
      await click(last())
      expect(posted).toHaveLength(1)
      expect($('dialog [role=alert]')!.textContent).toContain(words)
      expect(ticks()).toEqual(before)
      expect($('dialog')!.textContent).toContain('Текст со страницы не уйдёт')
      expect(left()).toHaveLength(3)
    })
  it('дописали, пока шла отправка, — заметка остаётся', async () => {
    seed([a, a2])
    await mount('/ru/people/savva-yasenev')
    await open()
    let finish = (_: Response) => {}
    answer = () => new Promise(ok => { finish = ok })
    await click(last())
    await click(last())  // второе нажатие, пока идёт первое
    await type($<HTMLTextAreaElement>('dialog textarea')!, 'Не 1944, а 1945. И не переезд')
    await act(async () => finish(json({sent: true}, 201)))
    expect(posted).toHaveLength(1)
    expect(left()).toEqual(['строка 1'])
    expect(store.getState().notes.items[0].comment).toContain('И не переезд')
  })
  it('«Назад» и Escape возвращают к кнопке, выбор помнится; на другой странице — галочки по ней', async () => {
    seed([a, a2, b])
    await mount('/ru/people/savva-yasenev')
    await open()
    expect(document.activeElement?.textContent).toBe('Что уйдёт владельцу сайта')
    await click(tick('строка 2'))
    await click(byText('Назад'))
    expect($('dialog')).toBeNull()
    expect(document.activeElement).toBe(byText('Посмотреть и отправить'))
    await open()
    expect(ticks().map(x => x[1])).toEqual([true, false, false])
    await act(async () => { $('dialog')!.dispatchEvent(new Event('cancel', {cancelable: true})) })
    expect($('dialog')).toBeNull()
    expect(document.activeElement).toBe(byText('Посмотреть и отправить'))
    expect(posted).toHaveLength(0)
    await remount('/pl/people/lukerya-dubova')
    await click($('.notes-panel .send-btn'))
    expect(ticks().map(x => x[1])).toEqual([false, false, true])
  })
  it('не вошёл — вместо отправки вход; после Google окно снова открыто с тем же выбором', async () => {
    seed([a, a2, b])
    me = {on: true, google: true, who: 'guest', mail: null}
    await mount('/ru/people/savva-yasenev?x=1')
    await open()
    await click(tick('строка 2'))
    await click(byText('Не отправлять этот текст со страницы'))
    expect($('dialog footer button')).toBeNull()
    expect($<HTMLAnchorElement>('dialog footer a')!.getAttribute('href')).toBe('/login/google?back=%2Fru%2Fpeople%2Fsavva-yasenev%3Fx%3D1')
    expect($('dialog')!.textContent).toMatch(/Viber.*скопируйте/)
    me = {on: true, google: true, who: 'linked', mail: 'anna@example.com'}
    await remount('/ru/people/savva-yasenev?x=1')
    expect(ticks().map(x => x[1])).toEqual([true, false, false])
    await click(last())
    expect(posted[0].notes).toHaveLength(1)
    expect(posted[0].notes[0]).not.toHaveProperty('quote')
  })
})

describe('форма «Заметили ошибку?»', () => {
  const both = <><NotesPanel /><NoteScope subject={savva}><FixForm /></NoteScope></>
  it('окно то же, но уходит только своя заметка, а собранное в панели остаётся', async () => {
    seed([a, b], 'Общее слово')
    localStorage.setItem(draftKey(savva), 'Родился весной')
    await mount('/ru/people/savva-yasenev', both)
    await click($('.fix .send-btn'))
    expect(posted).toHaveLength(0)
    expect(ticks()).toEqual([])
    expect($('dialog')!.textContent).not.toMatch(/Лукерья|Общее слово|строка 1/)
    await type($<HTMLTextAreaElement>('dialog textarea')!, 'Родился осенью')
    await click(last())
    expect(posted[0].notes).toEqual([expect.objectContaining({id: savva.id, page: '/ru/people/savva-yasenev', comment: 'Родился осенью'})])
    expect(posted[0].general).toBe('')
    expect(left()).toHaveLength(2)
    expect(localStorage.getItem(draftKey(savva))).toBeNull()
  })
  it('стёрли все слова — отправить нельзя; неудача оставляет черновик', async () => {
    localStorage.setItem(draftKey(savva), 'Родился весной')
    await mount('/ru/people/savva-yasenev', both)
    await click($('.fix .send-btn'))
    answer = async () => json({error: 'failed'}, 502)
    await click(last())
    expect(localStorage.getItem(draftKey(savva))).toBe('Родился весной')
    await type($<HTMLTextAreaElement>('dialog textarea')!, '  ')
    expect(last().disabled).toBe(true)
  })
})

describe('выбор', () => {
  it('добавили заметку после «Назад» — галочки заново: чужое само не уйдёт', () => {
    const first = pick({general: '', items: [b, c]}, savva.path)
    expect(first.on).toHaveLength(2)
    expect(pick({general: '', items: [b, c, a]}, savva.path, first).on).toEqual([a.key])
  })
  it('пока окно не открывали, не выбрано ничего', () =>
    expect(selected({general: 'x', items: [a]}, UNPICKED, 'ru')).toEqual({general: '', notes: []}))
  it('страница — адрес без языка и .html', () =>
    expect(['/ru/people/x', '/pl/people/x.html', '/es/people/x/', '/ru'].map(pageOf)).toEqual(['/people/x', '/people/x', '/people/x', '']))
})
