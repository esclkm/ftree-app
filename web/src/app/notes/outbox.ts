// Отправка заметок владельцу дерева: POST /api/notes (site_assets/functions/_notes.js) → issue в закрытом репозитории.
// Здесь всё без разметки: что уходит, как прочесть ответ, черновик формы. Кнопка — Send.tsx.
import type {Lang} from '../../data/schema.gen'
import {kindLabel, type Note, type NotesState, photoName, type Subject, verdictText} from './model'

export interface OutNote { type: Subject['type']; id: string; page: string; title: string; what?: string; quote?: string; photo?: string; comment: string }
export interface Payload { name: string; general: string; notes: OutNote[]; leave_empty: string }
export type What = Pick<Payload, 'general' | 'notes'>

/** Итог: sent — issue создан; limit — ещё рано (seconds); login — вход истёк; unsure — связь оборвалась, могло и дойти */
export type Outcome = {kind: 'sent' | 'login' | 'long' | 'daily' | 'failed' | 'unsure'} | {kind: 'limit'; seconds: number}

const clip = (s: string | undefined, n: number) => s && s.length > n ? `${s.slice(0, n - 1)}…` : s

/** Заметки панели → то, что уходит. Подписи — по-русски, на каком бы языке ни был сайт: читает владелец дерева. Кусок страницы
 *  укорачиваем (по адресу и началу его найдут), слова посетителя — никогда. */
export const outgoing = (s: Pick<NotesState, 'general' | 'items'>, lang: Lang): What => ({
  general: s.general,
  notes: s.items.map((n: Note) => ({type: n.subject.type, id: n.subject.id, page: `/${n.lang ?? lang}${n.subject.path}`, title: clip(n.subject.name, 300) ?? '',
    what: clip([kindLabel(n.kind, 'ru'), n.where, n.verdict && verdictText(n.verdict, 'ru')].filter(Boolean).join(' · '), 400),
    quote: clip(n.text, 3000), photo: n.photo && clip([photoName(n.photo.url), n.photo.source, n.photo.link].filter(Boolean).join(' · '), 400), comment: n.comment})),
})

// ---------- что из собранного уйдёт (Preview.tsx) ----------

export type Collected = Pick<NotesState, 'general' | 'items'>
/** Выбор в предпросмотре: какие заметки (on) и общее уйдут, у каких убран текст страницы (bare). page — где окно открыли
 *  (null — ещё не открывали), seen — какие заметки тогда были */
export interface Picks { page: string | null; on: string[]; general: boolean; bare: string[]; seen: string[] }
export const UNPICKED: Picks = {page: null, on: [], general: false, bare: [], seen: []}
export interface OutRow { key: string; on: boolean; out: OutNote }

/** Адрес страницы без языка — как Subject.path */
export const pageOf = (pathname: string): string => pathname.replace(/^\/\w\w(?=\/|$)/, '').replace(/(\.html|\/)$/, '')

/** Галочки, с которыми окно открывается. У страницы есть свои заметки — только они, иначе всё; чужие видны без галочки, а не
 *  спрятаны. Вернулись к окну на той же странице и ничего не добавили — выбор прежний (was). */
export function pick(s: Collected, page: string, was: Picks = UNPICKED): Picks {
  if (was.page === page && s.items.every(n => was.seen.includes(n.key))) return was
  const own = s.items.filter(n => n.subject.path === page)
  return {page, on: (own.length ? own : s.items).map(n => n.key), general: !own.length, bare: was.bare, seen: s.items.map(n => n.key)}
}

/** Все заметки в том виде, в каком уходят; on — уйдёт ли. И окно, и отправка (selected) берут только отсюда. */
export const rows = (s: Collected, p: Picks, lang: Lang): OutRow[] => {
  const {notes} = outgoing({...s, items: s.items.map(n => p.bare.includes(n.key) ? {...n, text: undefined} : n)}, lang)
  return s.items.map((n, i) => ({key: n.key, on: p.on.includes(n.key), out: notes[i]}))
}
export const selected = (s: Collected, p: Picks, lang: Lang): What =>
  ({general: p.general ? s.general : '', notes: rows(s, p, lang).filter(r => r.on).map(r => r.out)})

// Выбор и «окно открыто» — в памяти вкладки: переживают вход через Google и перезагрузку, а через неделю окно само не всплывёт.
export interface Stash { open: boolean; picks: Picks }
export function recallStash(key: string): Stash | null {
  try {
    const x = JSON.parse(sessionStorage.getItem(`preview:${key}`) ?? 'null') as Stash | null
    return x && Array.isArray(x.picks.on) && Array.isArray(x.picks.bare) && Array.isArray(x.picks.seen) ? x : null
  } catch { return null }
}
export function keepStash(key: string, x: Stash | null): void {
  try { if (x) sessionStorage.setItem(`preview:${key}`, JSON.stringify(x)); else sessionStorage.removeItem(`preview:${key}`) } catch { /* памяти нет */ }
}

// ---------- отправка ----------

const KNOWN = new Set(['login', 'long', 'daily', 'unsure'])
let busy = false
/** Отправить. null — предыдущая отправка ещё идёт (второе нажатие подряд). «Отправлено» — только ответ 201 от самого сервера. */
export async function post(payload: Payload): Promise<Outcome | null> {
  if (busy) return null
  busy = true
  try {
    const r = await fetch('/api/notes', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload), signal: AbortSignal.timeout(40_000)})
    const x = await r.json() as {sent?: boolean; error?: string; seconds?: number}
    if (r.status === 201 && x.sent === true) return {kind: 'sent'}
    if (x.error === 'limit' && x.seconds) return {kind: 'limit', seconds: x.seconds}
    return {kind: KNOWN.has(x.error ?? '') ? x.error as 'login' : 'failed'}
  } catch { return {kind: 'unsure'} } finally { busy = false }
}

/** Вход Google и обратно на эту же страницу */
export const loginUrl = (back: string): string => `/login/google?for=notes&back=${encodeURIComponent(back)}`

// Черновик формы и имя — в браузере: переживают поход в Google, перезагрузку и неудачную отправку. Браузер не даёт хранить
// (частное окно) — форма всё равно работает, просто без памяти.
export function recall(key: string): string { try { return localStorage.getItem(key) ?? '' } catch { return '' } }
export function keep(key: string, text: string): void {
  try { if (text) localStorage.setItem(key, text); else localStorage.removeItem(key) } catch { /* памяти нет */ }
}
export const draftKey = (s: Subject): string => `fix:${s.type}:${s.id}`
