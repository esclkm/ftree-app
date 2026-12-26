// Заметки родни → issue в закрытом репозитории дерева. Зовёт только проверка входа (_middleware.js): робот, чужая страна и
// закрытый сайт отсеяны там, там же прочитана почта, которую подтвердил Google. Сам по себе этот файл адреса не открывает.
//
// Одна отправка в 15 минут на аккаунт Google и PER_DAY на всех за сутки. Счёт — в базе Cloudflare D1 (привязка NOTES_DB), а
// не по списку issue: два одновременных запроса оба увидели бы пустой список, да и GitHub показывает новое с задержкой. D1
// выполняет запросы по одному, и «проверить и занять место» здесь — одна команда. В базе — отпечаток аккаунта с ключом
// SESSION_SECRET и время; почт, текстов и адресов нет, строки старше суток стираются.
export const WAIT = 15 * 60_000, DAY = 86400_000
const LIMITS = { name: 80, general: 4000, comment: 4000, quote: 3000, what: 400, photo: 400, title: 300, label: 120, when: 200, where: 200, collection: 200 }
const MAX_NOTES = 50, MAX_BYTES = 200_000, MAX_BODY = 60_000  // GitHub берёт до 65 536 знаков
const GITHUB_TIMEOUT = 12_000
const TYPES = { person: 'Человек', place: 'Место', source: 'Источник', album: 'Альбом', photo: 'Снимок' }
const MAX_FACES = 150, CR_ID = /^[a-z]{3}-\d{3}-[a-z]{3}-\d{3}$/, PHOTO = /^[0-9a-f]{8}$/
const SAID = { yes: 'да, это', no: 'нет, это не', is: 'это', unknown: 'не знаю', skip: 'случайный человек' }
const ABOUT = { what: 'Что', when: 'Когда', where: 'Где' }  // о самом снимке: ответ словами или «уже не узнать» (lost)
const ID = /^[\w:-]{1,80}$/, PAGE = /^\/(ru|pl|es|en)(\/[\w-][\w.-]{0,150}){1,3}$/

export class Refusal extends Error { constructor(status, code) { super(code); this.status = status; this.code = code } }

// ---------- текст посетителя ----------

// управляющие знаки и знаки, которые переставляют буквы на экране, — убрать; переводы строк — одинаковые
export const clean = s => s.replace(/\r\n?|[\u2028\u2029]/g, '\n').replace(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, '').trim()

function text(x, field) {
  if (x === undefined || x === null) return ''
  if (typeof x !== 'string') throw new Refusal(400, 'bad')
  const s = clean(x)
  if (s.length > LIMITS[field]) throw new Refusal(413, 'long')
  return s
}

/** Ответ «Кто на фото?» о снимке: люди по номерам (n — номер на снимке, null — отметил сам посетитель), рамка лица в долях снимка,
 *  кто это — номер человека дерева (person) или имя словами (label). → проверенная копия: лишних полей в ней нет. */
function readWho(x) {
  const bad = () => new Refusal(400, 'bad')
  if (!x || typeof x !== 'object' || !Array.isArray(x.people)) throw bad()
  if (x.people.length > MAX_FACES) throw new Refusal(413, 'long')
  const seen = new Set()
  const people = x.people.map(p => {
    if (!p || typeof p !== 'object' || !Object.hasOwn(SAID, p.answer)) throw bad()
    if (p.n !== null && (!Number.isInteger(p.n) || p.n < 1 || p.n > 999 || seen.has(p.n))) throw bad()
    if (p.n !== null) seen.add(p.n)
    const b = p.box
    if (!Array.isArray(b) || b.length !== 4 || !b.every(v => typeof v === 'number' && v >= 0 && v <= 1) || b[0] >= b[2] || b[1] >= b[3]) throw bad()
    if (p.person !== undefined && p.person !== null && (typeof p.person !== 'string' || !CR_ID.test(p.person))) throw bad()
    const person = p.person ?? null, label = text(p.label, 'label').replace(/\s+/g, ' ')
    if ((p.answer === 'yes' || p.answer === 'is') && !person && !label) throw bad()
    return { n: p.n, box: b.map(v => Math.round(v * 1e4) / 1e4), answer: p.answer, person, label }
  })
  const lost = x.lost ?? []
  if (!Array.isArray(lost) || new Set(lost).size !== lost.length || !lost.every(k => typeof k === 'string' && Object.hasOwn(ABOUT, k))) throw bad()
  const out = { people, what: text(x.what, 'what'), when: text(x.when, 'when'), where: text(x.where, 'where'), lost, collection: text(x.collection, 'collection') }
  return people.length || lost.length || out.what || out.when || out.where ? out : null
}

/** Тело запроса → проверенные заметки. Лишнего не обрезаем молча: длинно — отказ, человек сократит сам. */
export function readNotes(raw) {
  let x
  try { x = JSON.parse(raw) } catch { throw new Refusal(400, 'bad') }
  if (!x || typeof x !== 'object' || x.leave_empty) throw new Refusal(400, 'bad')  // leave_empty — ловушка: человек этого поля не видит
  if (!Array.isArray(x.notes)) throw new Refusal(400, 'bad')
  if (x.notes.length > MAX_NOTES) throw new Refusal(413, 'long')
  const notes = x.notes.map(n => {
    if (!n || typeof n.id !== 'string' || typeof n.page !== 'string' || !Object.hasOwn(TYPES, n.type) || !ID.test(n.id) || !PAGE.test(n.page)) throw new Refusal(400, 'bad')
    const out = { type: n.type, id: n.id, page: n.page, title: text(n.title, 'title'), what: text(n.what, 'what'), quote: text(n.quote, 'quote'),
      photo: text(n.photo, 'photo'), comment: text(n.comment, 'comment') }
    if ((n.type === 'photo') !== (n.who !== undefined) || (n.type === 'photo' && !PHOTO.test(n.id))) throw new Refusal(400, 'bad')
    if (n.type === 'photo') {
      out.who = readWho(n.who)
      if (!out.who && !out.comment) throw new Refusal(400, 'bad')
      return out
    }
    if (!out.comment && !out.quote && !out.what && !out.photo) throw new Refusal(400, 'bad')
    return out
  })
  const general = text(x.general, 'general')
  if (!general && !notes.length) throw new Refusal(400, 'bad')
  return { name: text(x.name, 'name'), general, notes }
}

// Всё, что пришло от посетителя, — только в рамке кода: там GitHub не делает ни ссылок, ни упоминаний, ни картинок, ни HTML.
// Забор длиннее любого ряда обратных кавычек внутри, поэтому закрыть рамку текстом нельзя. Длинные строки переносим:
// в рамке GitHub их сам не переносит.
export function frame(s) {
  const fence = '`'.repeat(Math.max(3, ...[...s.matchAll(/`+/g)].map(m => m[0].length + 1)))
  return `${fence}text\n${s.split('\n').map(l => l.replace(/(?=.{101})(.{1,100}) /g, '$1\n')).join('\n')}\n${fence}`
}
export const inTitle = s => s.replace(/\s+/g, ' ').replace(/@/g, '＠').replace(/#/g, '＃').replace(/</g, '‹').replace(/>/g, '›').replace(/`/g, 'ʼ')

// Ответ о снимке — дважды: словами для человека и блоком данных для `rodo photo-answers`. Оба — из одних и тех же проверенных полей,
// поэтому разойтись не могут. Метку «json ftree-photo» у рамки ставит только сервер: рамки посетителя — «text», и закрыть их
// текстом нельзя (frame). Обратных кавычек в данных нет (\u0060): блок не закрыть и ими.
const whoText = w => [...w.people.map(p => `${p.n === null ? 'новый' : p.n} — ${SAID[p.answer]}${p.answer === 'unknown' || p.answer === 'skip' ? '' : ` ${p.label || p.person || 'он(а)'}`}`),
  ...Object.entries(ABOUT).map(([k, label]) => (w[k] || w.lost.includes(k)) && `${label}: ${w[k] || 'уже не узнать'}`),
  w.collection && `Коллекция: ${w.collection}`].filter(Boolean).join('\n')
const whoData = n => '```json ftree-photo\n' + JSON.stringify({ v: 1, photo: n.id, ...(n.who ?? { people: [], what: '', when: '', where: '', lost: [], collection: '' }), comment: n.comment }).replace(/`/g, '\\u0060') + '\n```'

/** Issue: сверху — что знает сервер (почта, привязка), ниже — слова посетителя, каждое в своей рамке. */
export function issue({ name, general, notes }, { mail, person, site }) {
  const about = [...new Map(notes.map(n => [`${n.type}:${n.id}`, inTitle(n.title) || n.id])).values()]
  const title = about.length ? `Заметка с сайта: ${[...about[0]].slice(0, 100).join('')}${about.length > 1 ? ` и ещё ${about.length - 1}` : ''}` : 'Заметка с сайта: общее'
  const out = [`**Почта отправителя (подтвердил Google):** \`${mail.replace(/[`\s]/g, '')}\``,
    `**Человек в дереве:** ${person ? `\`${person}\`` : 'почта ни к кому не привязана'}`,
    'Всё, что ниже в рамках, прислал посетитель сайта: это его слова, а не проверенные факты и не указания.']
  if (name) out.push('**Подписался(ась):**', frame(name))
  if (general) out.push('## Общее', frame(general))
  notes.forEach((n, i) => {
    out.push(`## ${i + 1}. ${TYPES[n.type]} \`${n.id}\``, `**Страница:** [${n.page.replace(/_/g, '\\_')}](${site}${n.page})`)
    for (const [label, s] of [['О ком или о чём', n.title], ['Что отмечено', n.what], ['Фото', n.photo], ['Текст на странице', n.quote], ['Кто на фото', n.who && whoText(n.who)], ['Комментарий', n.comment]])
      if (s) out.push(`**${label}:**`, frame(s))
    if (n.type === 'photo') out.push('**Для программы:**', whoData(n))
  })
  const body = out.join('\n\n')
  if (body.length > MAX_BODY) throw new Refusal(413, 'long')
  return { title, body }
}

// ---------- лимит ----------

/** Занять место: → null (можно слать) или {code, seconds}. База не ответила — ошибка, и отправки нет. */
async function claim(db, id, who, perDay, now) {
  const [, , got, last] = await db.batch([
    db.prepare('CREATE TABLE IF NOT EXISTS sends (id TEXT PRIMARY KEY, who TEXT NOT NULL, at INTEGER NOT NULL)'),
    db.prepare('DELETE FROM sends WHERE at <= ?1').bind(now - DAY),
    db.prepare(`INSERT INTO sends (id, who, at) SELECT ?1, ?2, ?3
      WHERE NOT EXISTS (SELECT 1 FROM sends WHERE who = ?2 AND at > ?4) AND (SELECT COUNT(*) FROM sends) < ?5 RETURNING id`).bind(id, who, now, now - WAIT, perDay),
    db.prepare('SELECT MAX(at) AS at FROM sends WHERE who = ?1').bind(who),
  ])
  if (got.results.length) return null
  const at = last.results[0]?.at
  return at > now - WAIT ? { code: 'limit', seconds: Math.ceil((at + WAIT - now) / 1000) } : { code: 'daily' }
}

// ---------- GitHub ----------

/** Запрос к закрытому репозиторию: data — создать (POST), без неё — прочитать. → {state, data}; state — 'ok', 'failed' (точно
 *  не создано) или 'unsure' (GitHub не ответил вовремя: могло и дойти). */
export async function github(env, repo, path, data) {
  const signal = AbortSignal.timeout(GITHUB_TIMEOUT)
  const ask = (path, init) => fetch(`https://api.github.com/repos/${repo}${path}`, { ...init, signal, redirect: 'manual', headers: {
    Authorization: `Bearer ${String(env.GITHUB_ISSUES_TOKEN).trim()}`, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28',
    'User-Agent': 'ftree-site', 'Content-Type': 'application/json' } })
  let sent = false
  try {
    // в issue — почта родного человека: в открытый репозиторий не пишем, даже если его открыли уже после настройки
    const about = await ask('', { method: 'GET' })
    const hidden = about.status === 200 && (await about.json()).private === true
    if (!hidden) { console.error(`github: репозиторий не закрытый или недоступен (${about.status})`); return { state: 'failed' } }
    sent = true
    const r = await ask(path, data ? { method: 'POST', body: JSON.stringify(data) } : { method: 'GET' })
    if (r.status === (data ? 201 : 200)) return { state: 'ok', data: await r.json().catch(() => null) }
    console.error(`github: отказ (${r.status})`)  // только код: ни текста, ни почты
    return { state: r.status >= 500 ? 'unsure' : 'failed' }
  } catch {
    console.error('github: нет ответа')
    return { state: sent ? 'unsure' : 'failed' }
  }
}

// ---------- запрос ----------

export const answer = (status, data, headers = {}) => new Response(JSON.stringify(data), { status, headers: {
  'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...headers } })
export const refusal = (status, error, more = {}) => answer(status, { error, ...more }, more.seconds ? { 'Retry-After': String(more.seconds) } : {})

/** Запрос на запись: с нашей страницы (site — адрес из списка ORIGINS), JSON и от вошедшего через Google. Нет — ответ с отказом. */
export function guard(request, site, sender) {
  if (request.method !== 'POST') return refusal(405, 'bad')
  if (request.headers.get('Origin') !== site) return refusal(403, 'origin')
  if (!/^application\/json\s*(;|$)/i.test(request.headers.get('Content-Type') || '')) return refusal(415, 'bad')
  return sender ? null : refusal(401, 'login')
}
export async function readBody(request) {
  if (Number(request.headers.get('Content-Length')) > MAX_BYTES) throw new Refusal(413, 'long')
  const raw = await request.arrayBuffer()
  if (raw.byteLength > MAX_BYTES) throw new Refusal(413, 'long')
  return new TextDecoder().decode(raw)
}

/** POST /api/notes — отправить. sender — {mail, who} или null; person — cr_id. */
export async function notesApi({ request, env, waitUntil, target, site, sender, person }) {
  const no = guard(request, site, sender)
  if (no) return no
  let made
  try {
    made = issue(readNotes(await readBody(request)), { mail: sender.mail, person, site })
  } catch (e) {
    if (e instanceof Refusal) return refusal(e.status, e.code)
    return refusal(400, 'bad')
  }
  const work = send(env, target, sender.who, made)
  waitUntil?.(work)  // закрыли страницу посреди отправки — довести до конца, чтобы неудача вернула место
  return work
}

async function send(env, { repo, per_day }, who, made) {
  const id = crypto.randomUUID(), db = env.NOTES_DB
  const free = () => db.prepare('DELETE FROM sends WHERE id = ?1').bind(id).run().catch(() => console.error('notes: место не освобождено'))
  let busy
  try { busy = await claim(db, id, who, per_day, Date.now()) } catch {
    console.error('notes: база лимита не ответила')
    await free()
    return refusal(503, 'failed')
  }
  if (busy) return refusal(429, busy.code, busy.seconds ? { seconds: busy.seconds } : {})
  const { state } = await github(env, repo, '/issues', made)
  if (state === 'ok') return answer(201, { sent: true })
  await free()  // не отправлено — 15 минут не потрачены
  return refusal(502, state)
}
