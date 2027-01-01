// Видео без разметки: чем играть (loadVideo), длина словами («6:23») и где остановились в прошлый раз.

export type Loaded = 'locked' | 'failed' | {play: string}

/** Чем играть: адрес для плеера, или «закрыто» (401, 403), или «не вышло» (нет сети; хостинг вместо файла дал страницу).
 *  Сначала просим первый байт: ответ сразу говорит, пустили ли и отдаёт ли адрес файл кусками. Кусками (206) — плеер играет
 *  сам, не дожидаясь конца файла, и мотает. Целиком (адрес-пересыльщик выбросил Range) — скачиваем весь и играем из памяти:
 *  иначе iPhone не играет вовсе, а другие не мотают. */
export async function loadVideo(url: string, whole = false): Promise<Loaded> {
  try {
    const r = await fetch(url, {credentials: 'same-origin', headers: whole ? {} : {Range: 'bytes=0-0'}})
    if (r.status === 401 || r.status === 403) return 'locked'
    if (!r.ok || !(r.headers.get('content-type') ?? '').startsWith('video/')) return 'failed'
    return {play: r.status === 206 ? url : URL.createObjectURL(await r.blob())}
  } catch { return 'failed' }
}
/** Видео из памяти больше не нужно — память отдаём */
export const release = (src: string) => { if (src.startsWith('blob:')) URL.revokeObjectURL(src) }

/** 383 → «6:23», 3725 → «1:02:05» */
export function clock(seconds: number): string {
  const s = Number.isFinite(seconds) && seconds > 0 ? Math.floor(seconds) : 0, h = Math.floor(s / 3600), two = (v: number) => String(v).padStart(2, '0')
  return h ? `${h}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}` : `${Math.floor(s / 60)}:${two(s % 60)}`
}

// Где остановились: {адрес видео: секунда}, не больше KEEP последних. Хранилище браузера бывает закрыто или переполнено —
// тогда просто начинаем сначала.
const KEY = 'video_at', KEEP = 50
/** Ближе этого к началу или к концу помнить нечего: начинаем сначала */
const EDGE = 5

function places(): Record<string, number> {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY) ?? '{}')
    return v && typeof v === 'object' && !Array.isArray(v) ? v as Record<string, number> : {}
  } catch { return {} }
}
/** Секунда, с которой продолжить, или 0 — с начала */
export function savedPlace(url: string): number {
  const s = places()[url]
  return typeof s === 'number' && Number.isFinite(s) && s > 0 ? s : 0
}
export function savePlace(url: string, at: number, length: number) {
  const {[url]: _, ...rest} = places()
  const list = Object.entries(rest).slice(1 - KEEP)
  if (at >= EDGE && !(at > length - EDGE)) list.push([url, Math.floor(at)])
  try { localStorage.setItem(KEY, JSON.stringify(Object.fromEntries(list))) } catch { /* хранить негде — не помним */ }
}
