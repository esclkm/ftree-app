// Ответы «Кто на фото?»: что посетитель сказал о людях на снимках. Лежат в этом браузере (localStorage): закрыл
// страницу, ушёл входить через Google — всё на месте. Отправленный ответ остаётся с пометкой sent, пока снимок не разберут (settled). Отправка — та же, что у заметок (notes/Send.tsx): снимок с ответами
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
export interface PhotoAnswer { people: Record<string, Said>; added: Added[]; what: string; when: string; where: string; lost: WhoAsk[]; comment: string; at: number
  sent?: {at: number; was: Words}  // когда ушло и что именно: поменяли — ответ снова неотправленный
}
type Words = Omit<PhotoAnswer, 'at' | 'sent'>
export type WhoState = Record<string, PhotoAnswer>
export type Field = WhoAsk | 'comment'

const STORE = 'who-answers'
const EMPTY: PhotoAnswer = {people: {}, added: [], what: '', when: '', where: '', lost: [], comment: '', at: 0}
const wordsOf = ({people, added, what, when, where, lost, comment}: PhotoAnswer): Words => ({people, added, what, when, where, lost, comment})
/** То, что уходит, — для сравнения: рамка без имени не уходит, порядок «не узнать» не важен */
const gist = (a: Words) => JSON.stringify([Object.entries(a.people).map(([n, x]) => [n, x.answer, x.person, x.label]), a.added.filter(x => x.said).map(x => [x.box, x.said!.answer, x.said!.person, x.said!.label]),
  a.what.trim(), a.when.trim(), a.where.trim(), [...a.lost].sort(), a.comment.trim()])
export const isSent = (a?: PhotoAnswer): boolean => !!a?.sent && gist(a) === gist(a.sent.was)
// отправленное и потом стёртое не забываем: владельцу надо сказать, что прежний ответ отменён
const blank = (a: PhotoAnswer) => !a.sent && !Object.keys(a.people).length && !a.added.length && !a.lost.length && !a.what.trim() && !a.when.trim() && !a.where.trim() && !a.comment.trim()

function saved(): WhoState {
  try {
    const x = JSON.parse(localStorage.getItem(STORE) ?? '{}') as Record<string, Partial<PhotoAnswer>>
    return Object.fromEntries(Object.entries(x).flatMap(([id, a]) =>
      a && typeof a.people === 'object' && Array.isArray(a.added) ? [[id, {...EMPTY, ...a, lost: Array.isArray(a.lost) ? a.lost : [], sent: a.sent?.was?.people ? a.sent : undefined}]] : []))
  } catch { return {} }
}
export function persistWho(s: WhoState): void { try { localStorage.setItem(STORE, JSON.stringify(s)) } catch { /* памяти нет — ответы живут до закрытия */ } }

export const who = createSlice({
  name: 'who',
  initialState: (): WhoState => typeof localStorage === 'undefined' ? {} : saved(),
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
    /** Отправлено: пометить тем, что ушло; поменяли что-то за время отправки — isSent это увидит */
    sent(s, {payload: {at, items}}: PayloadAction<{at: number; items: WhoState}>) {
      for (const [id, a] of Object.entries(items)) (s[id] ??= {...EMPTY, people: {}, added: [], at}).sent = {at, was: wordsOf(a)}
    },
    forget(s, {payload}: PayloadAction<string[]>) { for (const id of payload) delete s[id] },
  },
})
export const whoActions = who.actions

const letters = (s = '') => plainText(s).toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '')
const inside = ([l, t, r, b]: number[], f: number[]) => (l + r) / 2 >= f[0] && (l + r) / 2 <= f[2] && (t + b) / 2 >= f[1] && (t + b) / 2 <= f[3]
/** Отправленный ответ больше не нужен: снимок ушёл со страницы, или всё сказанное в нём уже записано */
export function settled(a: PhotoAnswer, p?: WhoPhoto): boolean {
  if (!isSent(a)) return false
  if (!p) return true
  const face = (f: WhoFace | undefined, x: Said) => !!f && (x.answer === 'skip' ? f.status === 'skip' : x.answer === 'no' ? f.person !== x.person || letters(f.name) !== letters(x.person ? f.name : x.label)
    : f.status === 'known' && (x.person ? f.person === x.person : letters(f.name) === letters(x.label)))
  const facts = [...Object.entries(a.people).flatMap(([n, x]) => x.answer === 'unknown' ? [] : [face(p.people.find(f => f.n === Number(n)), x)]),
    ...a.added.flatMap(x => !x.said || x.said.answer === 'unknown' ? [] : [face(p.people.find(f => inside(x.box, f.box)), x.said)]),
    ...a.lost.map(k => !p.ask?.includes(k)), ...(['what', 'when', 'where'] as const).flatMap(k => a[k].trim() ? [letters(k === 'what' ? p.title : p[k]) === letters(a[k])] : [])]
  return facts.length > 0 && facts.every(Boolean)
}

const one = (n: number | null, box: number[], said: Said) => ({n, box, answer: said.answer, person: said.person, label: said.label})
const DUNNO: Said = {answer: 'unknown'}
/** Ответы о снимке → то, что уходит владельцу; отвечать нечего — null. Отметка без имени не уходит. */
export function whoOut(p: WhoPhoto, a: PhotoAnswer, collection = ''): WhoOut | null {
  const people = [...p.people.flatMap(f => a.people[f.n] ? [one(f.n, f.box, a.people[f.n])] : []),
    ...a.added.flatMap(x => x.said ? [one(null, x.box, x.said)] : []),
    // раньше отправили, а теперь стёрли — «не знаю» отменяет прежнее (photo_answers.py берёт последний ответ)
    ...p.people.flatMap(f => a.sent?.was.people[f.n] && !a.people[f.n] ? [one(f.n, f.box, DUNNO)] : []),
    ...(a.sent?.was.added ?? []).flatMap(x => x.said && !a.added.some(y => y.said && y.box.join() === x.box.join()) ? [one(null, x.box, DUNNO)] : [])]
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
