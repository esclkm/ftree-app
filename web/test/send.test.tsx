// Отправка заметок в браузере: что видно вошедшему и невошедшему, что уходит, и что без успеха ничего не стирается.
import {configureStore} from '@reduxjs/toolkit'
import type {ReactNode} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import {Provider} from 'react-redux'
import {MemoryRouter} from 'react-router'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import {api} from '../src/app/api'
import {type NotesState, notes, notesActions, type Subject} from '../src/app/notes/model'
import {draftKey, keep, outgoing, type Payload, post, recall} from '../src/app/notes/outbox'
import {NoteScope} from '../src/app/notes/scope'
import {FixForm, SendBox} from '../src/app/notes/Send'
import {ui} from '../src/app/ui'
import {provide} from '../src/data'

const savva: Subject = {type: 'person', id: 'aaa-001-aaa-001', name: 'Савва Ясенев', path: '/people/savva-yasenev'}
const memory = new Map<string, string>()
const json = (x: unknown, status = 200) => async () => new Response(JSON.stringify(x), {status, headers: {'content-type': 'application/json'}})
beforeEach(() => {
  memory.clear()
  vi.stubGlobal('localStorage', {getItem: (k: string) => memory.get(k) ?? null, setItem: (k: string, v: string) => memory.set(k, v), removeItem: (k: string) => memory.delete(k)})
  vi.stubGlobal('location', {search: '', pathname: '/ru/x'})
  provide({dict: inject('sampleUi').i18n, icons: inject('sampleUi').icons})
})
afterEach(() => { vi.unstubAllGlobals() })

async function show(answer: () => Promise<Response>, x: ReactNode) {
  vi.stubGlobal('fetch', vi.fn(answer))
  const store = configureStore({reducer: {ui: ui.reducer, [api.reducerPath]: api.reducer}, middleware: d => d().concat(api.middleware)})
  await store.dispatch(api.endpoints.sender.initiate())
  return renderToStaticMarkup(<Provider store={store}><MemoryRouter initialEntries={['/ru/people/savva-yasenev?a=1']}>{x}</MemoryRouter></Provider>)
}
const nothing = () => ({general: '', notes: []}), ignore = () => {}
const box = <SendBox what={nothing} empty={false} onSent={ignore} />, form = <NoteScope subject={savva}><FixForm /></NoteScope>

describe('что видно', () => {
  it.each<[string, () => Promise<Response>]>([['не настроено', json({error: 'off'}, 404)], ['сервер разработки отдал главную', async () => new Response('<!doctype html>', {headers: {'content-type': 'text/html'}})],
    ['нет связи', async () => { throw new TypeError('offline') }]])('%s — ни кнопки, ни формы', async (_, answer) => {
    expect(await show(answer, box)).toBe('')
    expect(await show(answer, form)).not.toContain('<button')
  })
  it('не вошёл — вход через Google с возвратом сюда же и подсказка про Viber; кнопки «Отправить» нет', async () => {
    const html = await show(json({on: true, mail: null}), box)
    expect(html).toContain('href="/login/google?for=notes&amp;back=%2Fru%2Fpeople%2Fsavva-yasenev%3Fa%3D1"')
    expect(html).toMatch(/Viber.*скопируйте.*Chrome или Safari/)
    expect(html).not.toContain('Отправить</button>')
  })
  it('вошёл — своя почта, поле имени и «Отправить»', async () => {
    const html = await show(json({on: true, mail: 'anna@example.com'}), box)
    expect(html).toContain('Владелец сайта увидит вашу почту: anna@example.com')
    expect(html).toContain('Ваше имя')
    expect(html).toContain('Отправить</button>')
  })
  it('форма свёрнута; есть черновик — открыта с ним (вернулись из Google)', async () => {
    expect(await show(json({on: true, mail: null}), form)).not.toContain('<textarea')
    keep(draftKey(savva), 'Родился весной')
    expect(await show(json({on: true, mail: null}), form)).toMatch(/<textarea[^>]*>Родился весной<\/textarea>/)
  })
  it('браузер не даёт хранить — форма работает без памяти', () => {
    vi.stubGlobal('localStorage', {getItem: () => { throw new Error('нет') }, setItem: () => { throw new Error('нет') }})
    expect(() => keep('a', 'b')).not.toThrow()
    expect(recall('a')).toBe('')
  })
})

describe('отправка', () => {
  const payload: Payload = {name: '', general: 'x', notes: [], leave_empty: ''}
  it.each<[unknown, number, object]>([[{sent: true}, 201, {kind: 'sent'}], [{}, 200, {kind: 'failed'}], [{error: 'limit', seconds: 61}, 429, {kind: 'limit', seconds: 61}],
    [{error: 'daily'}, 429, {kind: 'daily'}], [{error: 'login'}, 401, {kind: 'login'}], [{error: 'long'}, 413, {kind: 'long'}], [{error: 'unsure'}, 502, {kind: 'unsure'}],
    [{error: 'что-то новое'}, 500, {kind: 'failed'}]])('ответ %j (%i)', async (x, status, outcome) => {
    vi.stubGlobal('fetch', json(x, status))
    expect(await post(payload)).toEqual(outcome)
  })
  it('связь оборвалась или вместо ответа страница — «отправлено» не говорим', async () => {
    vi.stubGlobal('fetch', async () => { throw new TypeError('offline') })
    expect(await post(payload)).toEqual({kind: 'unsure'})
    vi.stubGlobal('fetch', async () => new Response('<!doctype html>', {status: 201}))
    expect(await post(payload)).toEqual({kind: 'unsure'})
  })
  it('два нажатия подряд — один запрос; потом можно снова', async () => {
    const fetch = vi.fn(json({sent: true}, 201))
    vi.stubGlobal('fetch', fetch)
    expect(await Promise.all([post(payload), post(payload)])).toEqual([{kind: 'sent'}, null])
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(await post(payload)).toEqual({kind: 'sent'})
  })
  it('у каждого итога есть надпись на четырёх языках', () => {
    const dict = inject('sampleUi').i18n
    for (const lang of ['ru', 'pl', 'es', 'en'] as const)
      for (const k of ['sent', 'limit', 'daily', 'long', 'login', 'failed', 'unsure']) expect(dict[lang][`s_${k}`], `${lang} ${k}`).toBeTruthy()
  })
})

describe('панель', () => {
  const empty: NotesState = {enabled: true, open: true, general: '', items: []}
  const line = {subject: savva, kind: 'lifeline' as const, where: 'Линия жизни, строка 3', text: '1944 — переезд', lang: 'pl' as const, verdict: 'wrong_date' as const}
  it('уходит номер, страница на её языке, подпись по-русски; длинный кусок страницы укорочен, слова посетителя — нет', () => {
    let s = notes.reducer(empty, notesActions.add({...line, text: 'я'.repeat(5000), comment: 'ю'.repeat(5000)}))
    s = notes.reducer(s, notesActions.setGeneral('общее'))
    const out = outgoing(s, 'ru')
    expect(out.general).toBe('общее')
    expect(out.notes[0]).toMatchObject({type: 'person', id: 'aaa-001-aaa-001', page: '/pl/people/savva-yasenev', what: 'Строка линии жизни · Линия жизни, строка 3 · неверная дата'})
    expect(out.notes[0].quote).toHaveLength(3000)
    expect(out.notes[0].comment).toHaveLength(5000)
  })
  it('после успеха исчезает только ушедшее: добавленное и дописанное за это время остаётся', () => {
    let s = notes.reducer(empty, notesActions.add(line))
    s = notes.reducer(s, notesActions.add({...line, where: 'строка 4'}))
    s = notes.reducer(s, notesActions.setGeneral('общее'))
    const sent = s
    s = notes.reducer(s, notesActions.edit({key: s.items[1].key, comment: 'дописал'}))
    s = notes.reducer(s, notesActions.add({...line, where: 'строка 5'}))
    s = notes.reducer(s, notesActions.sent(sent))
    expect(s.items.map(n => n.where)).toEqual(['строка 4', 'строка 5'])
    expect(s.general).toBe('')
  })
})
