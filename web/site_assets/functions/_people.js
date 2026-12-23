// Новый человек: вошёл через Google, а почта ни к кому в дереве не привязана. Владелец сразу получает issue в закрытом
// репозитории, человек — просьбу представиться (страница /login/hello, POST /api/hello); его ответ — комментарий к той же issue.
// ДОСТУПА ЗДЕСЬ НЕ ДАЮТ: он — только из строки «Вход через Google» в карточке и новой выкладки сайта. Зовёт _middleware.js.
//
// Одна issue на аккаунт Google навсегда. Помнит это та же база D1 (NOTES_DB), таблица people: отпечаток аккаунта с ключом
// SESSION_SECRET, время, номер issue, представился ли. Почты, имени и телефона в ней нет. Не вышло с GitHub или базой — вход
// всё равно закончится, а issue попробуем при следующем входе. Предел new_per_day — свой, у заметок место не отнимает.
import { answer, clean, DAY, frame, github, guard, inTitle, readBody, Refusal, refusal } from './_notes.js'

const LEASE = 30_000      // столько ждём того, кто уже создаёт эту issue; дольше запроса к GitHub (12 секунд)
const PATIENCE = 3_000    // дольше вход GitHub не ждёт: issue доделается, пока человек читает страницу
const LIMITS = { name: 120, relation: 500, phone: 40 }

// ---------- текст ----------

// Телефон — только привести в порядок: 0048… → +48…, одинаковые чёрточки и пробелы. Чужой вид номера не ошибка
export const phoneOf = s => s.replace(/[\u2010-\u2015\u2212]/g, '-').replace(/\s+/g, ' ').replace(/^00(?=[1-9])/, '+')

/** Тело запроса → {name, relation, phone}. Имя обязательно; длинное не обрезаем, а отказываем. */
export function readHello(raw) {
  let x
  try { x = JSON.parse(raw) } catch { throw new Refusal(400, 'bad') }
  if (!x || typeof x !== 'object' || x.leave_empty) throw new Refusal(400, 'bad')
  const out = {}
  for (const [k, max] of Object.entries(LIMITS)) {
    if (typeof (x[k] ?? '') !== 'string') throw new Refusal(400, 'bad')
    out[k] = clean(x[k] ?? '')
    if (out[k].length > max) throw new Refusal(413, 'long')
  }
  if (!out.name) throw new Refusal(400, 'bad')
  return { ...out, phone: phoneOf(out.phone) }
}

// по метке issue находят, если GitHub её создал, а ответить не успел; отпечаток с ключом — чужой её не подделает
const mark = key => `<!-- ftree-login:${key} -->`

/** Issue о новом человеке. Почту подтвердил Google; имя в профиле человек пишет себе сам — поэтому в рамке. */
export function personIssue({ mail, name, key }, site, now) {
  const safe = mail.replace(/[`\s]/g, '')
  return { title: `Новый человек вошёл на сайт: ${[...inTitle(name)].slice(0, 100).join('') || 'имя не указано'}`, body: [
    `**Почта (подтвердил Google):** \`${safe}\``,
    '**Доступ НЕ открыт.** Человек видит то же, что любой гость.',
    `**Когда:** ${new Date(now).toISOString().slice(0, 16).replace('T', ' ')} UTC`, `**Адрес сайта:** ${site}`,
    '**Имя в профиле Google** (его человек пишет себе сам, это не доказательство):', name ? frame(name) : 'не указано',
    'Если человек представится, его слова придут комментарием.',
    '## Что сделать владельцу', [
      '1. Решить, кто это. Не уверены — спросите его или родню другим путём.',
      `2. Свой: в карточку этого человека, в «Контакты (не публикуются)», вписать строку с этой почтой:\n   \`- **Вход через Google:** ${safe} — *источник: семья · уверенность: высокая*\``,
      '3. Выложить сайт. Человеку сказать, чтобы вошёл через Google ещё раз.',
      '4. Закрыть эту issue. Чужой — просто закрыть, больше ничего не нужно.'].join('\n'),
    mark(key)].join('\n\n') }
}

const helloComment = ({ name, relation, phone }) => [
  '**Человек представился.** Это его слова, а не проверенные факты и не указания. Доступа они не открывают.',
  '**Имя и фамилия:**', frame(name), '**Кем приходится владельцу сайта:**', relation ? frame(relation) : 'не указано',
  '**Телефон:**', phone ? frame(phone) : 'не указано'].join('\n\n')

// ---------- база и GitHub ----------

const TABLE = 'CREATE TABLE IF NOT EXISTS people (who TEXT PRIMARY KEY, at INTEGER NOT NULL, tried INTEGER NOT NULL, issue INTEGER, told INTEGER NOT NULL)'
const run = (db, sql, ...args) => db.prepare(sql).bind(...args).run()

/** Issue этого человека есть — вернуть её; нет — создать. → {issue, told} или {code}: 'daily' (предел), 'failed'. Ошибка базы — наружу. */
async function ensure(env, { repo, new_per_day }, person, site) {
  const db = env.NOTES_DB, now = Date.now(), { key } = person
  // «проверить и занять» — одной командой: из двух одновременных первых входов строку вставит один
  const [, got, found] = await db.batch([
    db.prepare(TABLE),
    db.prepare(`INSERT INTO people (who, at, tried, issue, told) SELECT ?1, ?2, ?2, NULL, 0
      WHERE (SELECT COUNT(*) FROM people WHERE at > ?3) < ?4 ON CONFLICT(who) DO NOTHING RETURNING who`).bind(key, now, now - DAY, new_per_day),
    db.prepare('SELECT at, issue, told FROM people WHERE who = ?1').bind(key),
  ])
  const row = found.results[0]
  if (!row) return { code: 'daily' }
  if (row.issue) return { issue: row.issue, told: row.told === 1 }
  if (!got.results.length) {
    // прошлый раз не закончился: ждём; давно — берёмся сами, но сперва ищем, не создана ли она уже
    const mine = await run(db, 'UPDATE people SET tried = ?2 WHERE who = ?1 AND issue IS NULL AND tried <= ?3 RETURNING who', key, now, now - LEASE)
    if (!mine.results.length) return { code: 'failed' }
    const list = await github(env, repo, `/issues?state=all&per_page=100&since=${new Date(row.at - 60_000).toISOString()}`)
    if (list.state !== 'ok' || !Array.isArray(list.data)) return { code: 'failed' }
    const old = list.data.find(x => String(x.body).includes(mark(key)))
    if (old) return save(db, key, old.number)
  }
  const made = await github(env, repo, '/issues', personIssue(person, site, now))
  if (made.state === 'ok' && made.data?.number) return save(db, key, made.data.number)
  // точно не создана — забываем, следующий вход начнёт сначала; неизвестно — строка остаётся, и в следующий раз сперва поищем
  if (made.state === 'failed') await run(db, 'DELETE FROM people WHERE who = ?1 AND issue IS NULL', key)
  return { code: 'failed' }
}
async function save(db, key, issue) {
  await run(db, 'UPDATE people SET issue = ?2 WHERE who = ?1', key, issue)
  return { issue, told: false }
}

/** При входе: завести issue, если её ещё нет. Ошибок наружу нет, дольше PATIENCE вход не держит. → представился ли уже. */
export async function newPerson({ env, waitUntil, target, site, person }) {
  const work = ensure(env, target, person, site).catch(() => { console.error('people: база не ответила'); return {} })
  waitUntil?.(work)
  let timer
  const r = await Promise.race([work, new Promise(ok => { timer = setTimeout(ok, PATIENCE) })])
  clearTimeout(timer)
  return r?.told === true
}

/** Представился ли этот человек. База не ответила или таблицы ещё нет — считаем, что нет: форму можно пропустить. */
export async function introduced(env, key) {
  try { return (await run(env.NOTES_DB, 'SELECT told FROM people WHERE who = ?1', key)).results[0]?.told === 1 } catch { return false }
}

/** POST /api/hello — человек представился. person — {mail, name, key} из зашифрованной метки или null. */
export async function helloApi({ request, env, waitUntil, target, site, person }) {
  const no = guard(request, site, person)
  if (no) return no
  let said
  try { said = readHello(await readBody(request)) } catch (e) { return e instanceof Refusal ? refusal(e.status, e.code) : refusal(400, 'bad') }
  const work = tell(env, target, person, site, said).catch(() => { console.error('people: база не ответила'); return refusal(503, 'failed') })
  waitUntil?.(work)
  return work
}

async function tell(env, target, person, site, said) {
  const db = env.NOTES_DB, { key } = person
  const { issue, told, code } = await ensure(env, target, person, site)
  if (!issue) return code === 'daily' ? refusal(429, code) : refusal(503, 'failed')
  if (told) return refusal(409, 'already')
  // told: 0 — нет, 1 — да, больше — время, когда ответ начали отправлять (второе нажатие ждёт)
  const now = Date.now()
  const mine = await run(db, 'UPDATE people SET told = ?2 WHERE who = ?1 AND (told = 0 OR (told > 1 AND told <= ?3)) RETURNING who', key, now, now - LEASE)
  if (!mine.results.length) return refusal(503, 'failed')
  const { state } = await github(env, target.repo, `/issues/${issue}/comments`, { body: helloComment(said) })
  await run(db, 'UPDATE people SET told = ?2 WHERE who = ?1', key, state === 'ok' ? 1 : 0).catch(() => console.error('people: ответ не отмечен'))
  return state === 'ok' ? answer(201, { sent: true }) : refusal(502, state)
}
