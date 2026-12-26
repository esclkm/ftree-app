// Ответы «Кто на фото?»: что посетитель сказал о людях на снимках. Лежат в этом браузере (localStorage), пока не отправлены: закрыл
// страницу, ушёл входить через Google — всё на месте. Отправка — та же, что у заметок (notes/Send.tsx): снимок с ответами
// превращается в заметку (toNote).
import {createSlice, type PayloadAction} from '@reduxjs/toolkit'
import type {Lang, WhoFile} from '../../data/schema.gen'
import type {Note, WhoAsk, WhoOut, WhoSaid} from '../notes/model'

export type WhoPhoto = WhoFile['photos'][number]
export type WhoFace = WhoPhoto['people'][number]

/** person — номер человека дерева, label — имя словами, если карточки нет */
export interface Said { answer: WhoSaid; person?: string; label?: string }
/** Лицо, которое отметил сам посетитель: номера у него ещё нет */
export interface Added { box: number[]; said?: Said }
export interface PhotoAnswer { people: Record<string, Said>; added: Added[]; what: string; when: string; where: string; lost: WhoAsk[]; comment: string; at: number }
export type WhoState = Record<string, PhotoAnswer>
export type Field = WhoAsk | 'comment'

const STORE = 'who-answers', SENT = 'who-sent'
const EMPTY: PhotoAnswer = {people: {}, added: [], what: '', when: '', where: '', lost: [], comment: '', at: 0}
const blank = (a: PhotoAnswer) => !Object.keys(a.people).length && !a.added.length && !a.lost.length && !a.what.trim() && !a.when.trim() && !a.where.trim() && !a.comment.trim()

function saved(key: string): WhoState {
  if (typeof localStorage === 'undefined') return {}
  try {
    const x = JSON.parse(localStorage.getItem(key) ?? '{}') as Record<string, Partial<PhotoAnswer>>
    return Object.fromEntries(Object.entries(x).flatMap(([id, a]) =>
      a && typeof a.people === 'object' && Array.isArray(a.added) ? [[id, {...EMPTY, ...a, lost: Array.isArray(a.lost) ? a.lost : []}]] : []))
  } catch { return {} }
}
export function persistWho(s: WhoState, sent: WhoState): void { try { localStorage.setItem(STORE, JSON.stringify(s)); localStorage.setItem(SENT, JSON.stringify(sent)) } catch { /* памяти нет — ответы живут до закрытия */ } }

export const who = createSlice({
  name: 'who',
  initialState: () => saved(STORE),
  reducers: {
    /** Ответ про номер n; null — снять ответ */
    say(s, {payload: {id, n, said}}: PayloadAction<{id: string; n: number; said: Said | null}>) {
      const a = (s[id] ??= {...EMPTY, people: {}, added: [], at: Date.now()})
      if (said) a.people[n] = said
      else delete a.people[n]
      if (blank(a)) delete s[id]
    },
    mark(s, {payload: {id, box}}: PayloadAction<{id: string; box: number[]}>) {
      const a = (s[id] ??= {...EMPTY, people: {}, added: [], at: Date.now()})
      a.added.push({box})
    },
    sayAdded(s, {payload: {id, i, said}}: PayloadAction<{id: string; i: number; said: Said | null}>) {
      const x = s[id]?.added[i]
      if (x) x.said = said ?? undefined
    },
    unmark(s, {payload: {id, i}}: PayloadAction<{id: string; i: number}>) {
      s[id]?.added.splice(i, 1)
      if (s[id] && blank(s[id])) delete s[id]
    },
    write(s, {payload: {id, field, text}}: PayloadAction<{id: string; field: Field; text: string}>) {
      const a = (s[id] ??= {...EMPTY, people: {}, added: [], at: Date.now()})
      a[field] = text
      if (text.trim()) a.lost = a.lost.filter(k => k !== field)
      if (blank(a)) delete s[id]
    },
    /** «Уже не узнать» — вместо слов; ещё раз — снять */
    lose(s, {payload: {id, ask}}: PayloadAction<{id: string; ask: WhoAsk}>) {
      const a = (s[id] ??= {...EMPTY, people: {}, added: [], at: Date.now()})
      if (a.lost.includes(ask)) a.lost = a.lost.filter(k => k !== ask)
      else { a.lost = [...a.lost, ask]; a[ask] = '' }
      if (blank(a)) delete s[id]
    },
    /** Отправлено: убрать; снимок, где за время отправки что-то поменяли, остаётся целиком */
    sent(s, {payload}: PayloadAction<WhoState>) {
      for (const [id, was] of Object.entries(payload)) if (JSON.stringify(s[id]) === JSON.stringify(was)) delete s[id]
    },
  },
})
export const whoActions = who.actions

/** Что уже ушло — чтобы на снимке было видно ответ, а не вопрос заново. Отправили о снимке ещё раз — складывается, новое важнее. */
export const whoSent = createSlice({
  name: 'whoSent',
  initialState: () => saved(SENT),
  reducers: {},
  extraReducers: b => b.addCase(who.actions.sent, (s, {payload}) => {
    for (const [id, a] of Object.entries(payload)) {
      const was = s[id] ?? EMPTY, lost = [...new Set([...was.lost, ...a.lost])].filter(k => !a[k].trim())
      s[id] = {people: {...was.people, ...a.people}, added: [...was.added, ...a.added.filter(x => x.said)], lost, at: a.at,
        what: a.what || was.what, when: a.when || was.when, where: a.where || was.where, comment: [was.comment, a.comment].filter(x => x.trim()).join('\n')}
      for (const k of a.lost) s[id][k] = ''
    }
  }),
})

/** Свои отметки из отправленного: владелец уже дал лицу номер — отметка больше не нужна */
export const sentMarks = (p: WhoPhoto, sent?: PhotoAnswer): Added[] => (sent?.added ?? []).filter(({box: [l, t, r, b]}) => {
  const x = (l + r) / 2, y = (t + b) / 2
  return !p.people.some(({box: f}) => x >= f[0] && x <= f[2] && y >= f[1] && y <= f[3])
})
/** Ответы вместе с уже отправленными: для счёта и чтобы названного не предлагать снова */
export const withSent = (p: WhoPhoto, a?: PhotoAnswer, sent?: PhotoAnswer): PhotoAnswer | undefined =>
  sent ? {...(a ?? EMPTY), people: {...sent.people, ...a?.people}, added: [...sentMarks(p, sent), ...(a?.added ?? [])]} : a

const one = (n: number | null, box: number[], said: Said) => ({n, box, answer: said.answer, person: said.person, label: said.label})
/** Ответы о снимке → то, что уходит владельцу; отвечать нечего — null. Отметка без имени не уходит. */
export function whoOut(p: WhoPhoto, a: PhotoAnswer, collection = ''): WhoOut | null {
  const people = [...p.people.flatMap(f => a.people[f.n] ? [one(f.n, f.box, a.people[f.n])] : []),
    ...a.added.flatMap(x => x.said ? [one(null, x.box, x.said)] : [])]
  return people.length || a.lost.length || a.what.trim() || a.when.trim() || a.where.trim() || a.comment.trim() ? {people, what: a.what, when: a.when, where: a.where, lost: a.lost, collection: collection.slice(0, 200)} : null
}

/** Снимок с ответами → заметка для отправки (Send.tsx, outbox.ts). Подпись — по-русски, как в данных: читает владелец. */
export function toNote(p: WhoPhoto, a: PhotoAnswer, lang: Lang, collection = ''): Note | null {
  const out = whoOut(p, a, collection)
  return out && {key: `photo:${p.id}`, subject: {type: 'photo', id: p.id, name: plainText(p.title) || p.id, path: `/who/${p.id}`},
    kind: 'who', lang, comment: a.comment, who: out, at: a.at}
}

/** Текст описи без разметки: [подпись](person:…) → подпись */
export const plainText = (s = ''): string => s.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/[*`]/g, '')

/** На сколько номеров уже ответили — вместе со своими отметками */
export const answered = (p: WhoPhoto, a?: PhotoAnswer): number => a ? p.people.filter(f => a.people[f.n]).length + a.added.filter(x => x.said).length : 0
