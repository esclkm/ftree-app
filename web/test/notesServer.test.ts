// @ts-nocheck — тесту нужны модули Node, а типов Node в проекте нет: приложение работает в браузере
// Отправка заметок на сервере: настоящая проверка входа и _notes.js (их кладёт сборщик, writeFunctions), подставные Google и
// GitHub, база лимита — настоящий SQLite в памяти с теми же командами, что у Cloudflare D1. Люди и адреса вымышленные.
import {mkdtempSync, rmSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {DatabaseSync} from 'node:sqlite'
import {pathToFileURL} from 'node:url'
import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {afterAll, afterEach, beforeEach, describe, expect, it, vi} from 'vitest'
import {netlifyToml, writeFunctions} from '../scripts/site.mjs'

const MAIN = 'https://main.example', MIRROR = 'https://mirror.example', WORKER = 'https://worker.example'
const SOCIAL = '/data/private/profiles.json', DOC = '/files/passport.pdf', MIN = 60_000
const print = (mail: string) => createHash('sha256').update('ftree:' + mail).digest('hex')
const tmp = mkdtempSync(join(tmpdir(), 'ftree-notes-'))
afterAll(() => rmSync(tmp, {recursive: true, force: true}))

const SITE = {private_files: [DOC], social_files: [SOCIAL], open_until: '2999-01-01', open_countries: ['PL'], owner_login: 'boss',
  linked: {[print('anna@example.com')]: 'aaa-001-aaa-001'}, notes: {repo: 'someone/family', per_day: 50} as object | undefined,
  deploy: {targets: [{kind: 'cloudflare-pages', role: 'main', name: 'x', url: MAIN}, {kind: 'netlify', role: 'mirror', name: 'y', url: MIRROR},
    {kind: 'cloudflare-worker', role: 'mirror', name: 'w', url: WORKER}]}}
type Handler = (ctx: object) => Promise<Response>
let n = 0
async function make(extra: object = {}): Promise<Handler> {
  const dir = join(tmp, String(n++))
  writeFunctions({...SITE, ...extra}, dir)
  return (await import(/* @vite-ignore */ pathToFileURL(join(dir, '_middleware.js')).href)).onRequest
}
const site = await make(), closed = await make({open_until: ''}), noRepo = await make({notes: undefined}), three = await make({notes: {repo: 'someone/family', per_day: 3}})

/** D1 поверх node:sqlite: batch — одной транзакцией, запросы по одному */
function d1() {
  const db = new DatabaseSync(':memory:')
  // «?1» для node:sqlite — имя, а не номер
  const named = (args: (string | number)[]) => Object.fromEntries(args.map((v, i) => [`?${i + 1}`, v]))
  const prepare = (sql: string, args: (string | number)[] = []) => ({
    bind: (...a: (string | number)[]) => prepare(sql, a),
    exec: () => ({results: db.prepare(sql).all(named(args))}),
    run: async () => ({results: db.prepare(sql).all(named(args))}),
  })
  return {prepare, rows: () => db.prepare('SELECT * FROM sends').all(), batch: async (list: {exec: () => object}[]) => {
    db.exec('BEGIN')
    try { const out = list.map(s => s.exec()); db.exec('COMMIT'); return out } catch (e) { db.exec('ROLLBACK'); throw e }
  }}
}

interface Issue { title: string; body: string; url: string; auth: string | null }
let env: Record<string, unknown>, issues: Issue[], github: (path: string, init: RequestInit) => Promise<Response>, logged: string[]
let who = {email: 'Anna@Example.com', sub: '1001'}, nonce = ''
const part = (x: object) => Buffer.from(JSON.stringify(x)).toString('base64url')
beforeEach(() => {
  vi.useFakeTimers({toFake: ['Date'], now: new Date('2026-12-23T10:00:00Z')})
  env = {GOOGLE_CLIENT_ID: 'client-1', GOOGLE_CLIENT_SECRET: 'hush', SESSION_SECRET: 'x'.repeat(40), PROXY_KEY: 'proxy', USER_MARIA: 'pw', SITE_PASSWORD: 'top',
    GITHUB_ISSUES_TOKEN: 'github-hush', NOTES_DB: d1()}
  issues = []
  logged = []
  github = async (_, init) => init.method === 'GET' ? Response.json({private: true}) : Response.json({number: 1}, {status: 201})
  vi.spyOn(console, 'error').mockImplementation((...a) => { logged.push(a.join(' ')) })
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => {
    if (url === 'https://oauth2.googleapis.com/token') return Response.json({id_token: `${part({alg: 'RS256'})}.${part({iss: 'https://accounts.google.com',
      aud: 'client-1', exp: Date.now() / 1000 + 600, nonce, email_verified: true, ...who})}.sig`})
    if (!url.startsWith('https://api.github.com/repos/')) throw new Error(`лишний запрос: ${url}`)
    const res = await github(url.slice(28), init)
    if (init.method === 'POST' && res.status === 201) issues.push({...JSON.parse(String(init.body)), url, auth: new Headers(init.headers).get('Authorization')})
    return res
  })
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers() })

interface Opts { on?: Handler; headers?: Record<string, string>; country?: string; ua?: string; at?: string; method?: string; body?: string }
async function visit(path: string, {on = site, headers = {}, country = 'PL', ua = 'Mozilla/5.0 Chrome/143', at = MAIN, method, body}: Opts = {}) {
  const request = new Request(at + path, {method, body, headers: {'User-Agent': ua, ...headers}})
  Object.defineProperty(request, 'cf', {value: {country}})
  return on({request, env, next: async () => new Response('file'), waitUntil: () => {}})
}
const jar = (r: Response): Record<string, string> => ({Cookie: r.headers.getSetCookie().filter(c => !/Max-Age=0/.test(c)).map(c => c.split(';')[0]).join('; ')})
const viaMirror = (o: string) => ({'X-Proxy-Key': 'proxy', 'X-Visitor-Origin': o, 'X-Visitor-Country': 'PL'})
/** Вход целиком ради заметки → ответ, которым человек вернулся на сайт */
async function login(email = 'Anna@Example.com', sub = '1001', opts: Opts = {}, forNotes = true) {
  who = {email, sub}
  const start = await visit(`/login/google?back=/ru/people/x${forNotes ? '&for=notes' : ''}`, opts)
  const q = new URL(start.headers.get('Location')!).searchParams
  nonce = q.get('nonce')!
  return visit(`/login/google/return?code=good&state=${q.get('state')}`, {...opts, headers: {...opts.headers, ...jar(start)}})
}
const stranger = async (k = '2002') => jar(await login(`guest${k}@example.com`, k))
const basic = (name: string, pass: string) => ({Authorization: 'Basic ' + btoa(`${name}:${pass}`)})
const note = {type: 'person', id: 'bbb-001-bbb-001', page: '/ru/people/savva-yasenev', title: 'Савва Ясенев', comment: 'Родился весной, а не осенью'}
const payload = {name: 'Аня', general: '', notes: [note]}
async function send(headers: Record<string, string>, body: unknown = payload, opts: Opts = {}) {
  const r = await visit('/api/notes', {...opts, method: 'POST', body: typeof body === 'string' ? body : JSON.stringify(body),
    headers: {Origin: opts.at ?? MAIN, 'Content-Type': 'application/json', ...headers}})
  return {status: r.status, headers: r.headers, ...await r.json() as {error?: string; seconds?: number; sent?: boolean}}
}
const later = (ms: number) => vi.setSystemTime(Date.now() + ms)
const seen = async (headers: Record<string, string>, on = site) =>
  Promise.all([SOCIAL, DOC, '/data/index.json'].map(async p => (await visit(p, {headers, on})).status))

describe('кто может отправить', () => {
  it('привязанный: issue с почтой и номером человека, в закрытый репозиторий дерева', async () => {
    expect(await send(jar(await login()))).toMatchObject({status: 201, sent: true})
    expect(issues).toHaveLength(1)
    expect(issues[0].url).toBe('https://api.github.com/repos/someone/family/issues')
    expect(issues[0].auth).toBe('Bearer github-hush')
    expect(issues[0].title).toBe('Заметка с сайта: Савва Ясенев')
    for (const s of ['`Anna@Example.com`', '`aaa-001-aaa-001`', '`bbb-001-bbb-001`', `(${MAIN}/ru/people/savva-yasenev)`, 'Родился весной', 'Аня']) expect(issues[0].body).toContain(s)
  })
  it('непривязанный: возвращается на свою страницу и отправляет', async () => {
    const back = await login('guest@example.com', '7')
    expect([back.status, back.headers.get('Location')]).toEqual([302, '/ru/people/x'])
    expect((await send(jar(back))).status).toBe(201)
    expect(issues[0].body).toContain('почта ни к кому не привязана')
  })
  it('без входа, по паролю, по паролю владельца — нет', async () => {
    for (const h of [{}, basic('maria', 'pw'), basic('boss', 'top')]) expect(await send(h)).toMatchObject({status: 401, error: 'login'})
    expect(issues).toHaveLength(0)
  })
  it('прежний вход привязанного, где почты ещё нет, — просит войти снова, остальное видно как раньше', async () => {
    const old = {Cookie: jar(await login()).Cookie.split('; ').find(c => c.startsWith('__Host-ftree='))!}
    expect((await send(old)).status).toBe(401)
    expect(await seen(old)).toEqual([200, 200, 200])
  })
  it('поддельная, чужая и просроченная метка — нет', async () => {
    const good = (await stranger()).Cookie, value = good.split('=')[1], [iv, body] = value.split('.')
    const session = jar(await login()).Cookie.split('; ').find(c => c.startsWith('__Host-ftree='))!.split('=')[1]
    const flip = (body[0] === 'A' ? 'B' : 'A') + body.slice(1)
    for (const v of [`${iv}.${flip}`, body, `${iv}.`, 'x.y', session, part({mail: 'a@example.com', sub: '1', exp: 9e9})])
      expect((await send({Cookie: `__Host-ftree-mail=${v}`})).status, v).toBe(401)
    env.SESSION_SECRET = 'y'.repeat(40)
    expect((await send({Cookie: good})).status).toBe(401)
    env.SESSION_SECRET = 'x'.repeat(40)
    later(91 * 86400e3)
    expect((await send({Cookie: good})).status).toBe(401)
    expect(issues).toHaveLength(0)
  })
  it('почты в метке не прочесть, метка закрыта от скриптов; выход её стирает', async () => {
    const set = (await login('guest@example.com', '7')).headers.getSetCookie().find(c => c.startsWith('__Host-ftree-mail='))!
    for (const flag of ['HttpOnly', 'Secure', 'SameSite=Lax', 'Path=/']) expect(set).toContain(flag)
    expect(set.split(';')[0].split(/[=.]/).map(x => Buffer.from(x, 'base64url').toString('latin1')).join()).not.toMatch(/guest|example/)
    expect((await visit('/logout')).headers.getSetCookie().some(c => /^__Host-ftree-mail=;.*Max-Age=0/.test(c))).toBe(true)
  })
  it('состояние для страницы: кто вошёл; кэшировать нельзя', async () => {
    const out = await visit('/api/notes'), me = await visit('/api/notes', {headers: await stranger()})
    expect(await out.json()).toEqual({on: true, mail: null})
    expect(await me.json()).toEqual({on: true, mail: 'guest2002@example.com'})
    expect(me.headers.get('Cache-Control')).toBe('no-store')
  })
})

describe('непривязанный отправитель закрытого не видит', () => {
  it('сайт открыт: соцсети и документы закрыты; та же метка под именем входа — тоже', async () => {
    const h = await stranger()
    expect(await seen(h)).toEqual([403, 403, 200])
    expect(await seen({Cookie: h.Cookie.replace('__Host-ftree-mail=', '__Host-ftree=')})).toEqual([403, 403, 200])
  })
  it('сайт закрыт: не видит ничего и не отправляет; с паролем — отправляет', async () => {
    const h = await stranger()
    expect(await seen(h, closed)).toEqual([403, 403, 403])
    expect(await send(h, payload, {on: closed})).toMatchObject({status: 403, error: 'closed'})
    expect((await login('guest@example.com', '7', {on: closed})).status).toBe(403)
    expect((await send({...h, ...basic('maria', 'pw')}, payload, {on: closed})).status).toBe(201)
  })
  it('вход не ради заметки — прежняя страница «почта не привязана»', async () => {
    const r = await login('guest@example.com', '7', {}, false)
    expect(r.status).toBe(403)
    expect(await r.text()).toContain('Эта почта пока не привязана')
  })
  it('чужая страна без пароля — нет', async () => {
    const h = await stranger()
    expect((await send(h, payload, {country: 'XX'})).status).toBe(403)
  })
})

describe('одна отправка в 15 минут', () => {
  it('на 14-й минуте отказ с остатком, на 15-й — можно; новый вход и другой браузер не помогают', async () => {
    expect((await send(await stranger())).status).toBe(201)
    later(14 * MIN)
    const r = await send(await stranger())
    expect(r).toMatchObject({status: 429, error: 'limit', seconds: 60})
    expect(r.headers.get('Retry-After')).toBe('60')
    later(MIN - 1)
    expect((await send(await stranger())).status).toBe(429)
    later(1)
    expect((await send(await stranger())).status).toBe(201)
    expect(issues).toHaveLength(2)
  })
  it('сменил почту в том же аккаунте Google — это тот же человек', async () => {
    await send(jar(await login('old@example.com', '7')))
    expect((await send(jar(await login('new@example.com', '7')))).status).toBe(429)
  })
  it('два аккаунта друг другу не мешают', async () => {
    expect((await send(await stranger('1'))).status).toBe(201)
    expect((await send(await stranger('2'))).status).toBe(201)
  })
  it('две отправки одновременно — одна issue', async () => {
    const h = await stranger()
    expect((await Promise.all([send(h), send(h), send(h)])).map(r => r.status).sort()).toEqual([201, 429, 429])
    expect(issues).toHaveLength(1)
  })
  it('на всех — не больше per_day за сутки', async () => {
    for (const k of ['1', '2', '3']) expect((await send(await stranger(k), payload, {on: three})).status).toBe(201)
    expect(await send(await stranger('4'), payload, {on: three})).toMatchObject({status: 429, error: 'daily'})
    later(86400_000)
    expect((await send(await stranger('4'), payload, {on: three})).status).toBe(201)
  })
  it('база не отвечает — отказ, в GitHub не идём', async () => {
    env.NOTES_DB = {prepare: () => ({bind() { return this }, run: async () => { throw new Error('D1') }}), batch: async () => { throw new Error('D1') }}
    expect(await send(await stranger())).toMatchObject({status: 503, error: 'failed'})
    expect(issues).toHaveLength(0)
  })
  it('в базе нет ни почты, ни номера аккаунта, ни текста', async () => {
    await send(await stranger())
    const rows = JSON.stringify((env.NOTES_DB as ReturnType<typeof d1>).rows())
    expect(rows).not.toMatch(/guest|example|2002|Родился/)
  })
})

describe('GitHub не принял', () => {
  const down: [string, string, () => Promise<Response>][] = [
    ['401', 'failed', async () => Response.json({message: 'Bad credentials github-hush'}, {status: 401})],
    ['403', 'failed', async () => Response.json({message: 'Resource not accessible'}, {status: 403})],
    ['500', 'unsure', async () => new Response('oops', {status: 500})],
    ['тайм-аут', 'unsure', async () => { throw new DOMException('timed out github-hush', 'TimeoutError') }]]
  it.each(down)('%s: понятный отказ, 15 минут не потрачены, наружу и в журнал — ни ответа GitHub, ни почты', async (_, code, bad) => {
    const ok = github, h = await stranger()
    github = async (path, init) => init.method === 'GET' ? ok(path, init) : bad()
    const r = await send(h)
    expect(r).toMatchObject({status: 502, error: code})
    expect(JSON.stringify(r) + logged.join()).not.toMatch(/hush|credentials|accessible|oops|example/)
    expect(logged).toHaveLength(1)
    github = ok
    expect((await send(h)).status).toBe(201)
  })
  it('у запроса есть срок', async () => {
    const signals: (AbortSignal | null | undefined)[] = [], ok = github
    github = async (path, init) => { signals.push(init.signal); return ok(path, init) }
    await send(await stranger())
    expect(signals).toHaveLength(2)
    expect(signals.every(s => s instanceof AbortSignal)).toBe(true)
  })
  it('репозиторий открытый или недоступен — не пишем: в issue почта', async () => {
    for (const r of [Response.json({private: false}), Response.json({}), new Response('', {status: 404})]) {
      github = async (_, init) => init.method === 'GET' ? r : Response.json({}, {status: 201})
      expect(await send(await stranger())).toMatchObject({status: 502, error: 'failed'})
    }
    expect(issues).toHaveLength(0)
  })
})

describe('что не пропускаем', () => {
  it.each(['GITHUB_ISSUES_TOKEN', 'NOTES_DB', 'GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET', 'SESSION_SECRET'])('нет %s — отправки нет', async key => {
    const h = await stranger()
    delete env[key]
    expect((await visit('/api/notes', {headers: h})).status).toBe(404)
    expect(await send(h)).toMatchObject({status: 404, error: 'off'})
  })
  it('в настройках дерева нет репозитория — отправки нет', async () =>
    expect(await send(await stranger(), payload, {on: noRepo})).toMatchObject({status: 404, error: 'off'}))
  it('чужой Origin, без Origin, не JSON, другой метод', async () => {
    const h = await stranger()
    for (const Origin of ['https://evil.example', 'null', MIRROR, '']) expect((await send({...h, Origin})).status, Origin).toBe(403)
    expect((await send({...h, 'Content-Type': 'text/plain'})).status).toBe(415)
    expect((await visit('/api/notes', {method: 'PUT', body: '{}', headers: h})).status).toBe(405)
  })
  it('робот — нет, даже с настоящим входом и паролем', async () => {
    const h = await stranger()
    for (const more of [{}, basic('maria', 'pw')]) expect((await send({...h, ...more}, payload, {ua: 'GPTBot/1.0'})).status).toBe(404)
  })
  it('длинно — отказ, а не обрезка; 15 минут не потрачены', async () => {
    const h = await stranger(), long = (k: string, len: number) => ({...payload, notes: [{...note, [k]: 'я'.repeat(len)}]})
    for (const body of [long('comment', 4001), long('quote', 3001), {...payload, name: 'я'.repeat(81)}, {...payload, general: 'я'.repeat(4001)},
      {...payload, notes: Array(51).fill(note)}, {...payload, notes: Array(20).fill({...note, comment: 'я'.repeat(4000)})}, 'x'.repeat(200_001)])
      expect(await send(h, body)).toMatchObject({status: 413, error: 'long'})
    expect((await send(h, long('comment', 4000))).status).toBe(201)
  })
  it('заполнена ловушка, пусто или не та форма', async () => {
    const h = await stranger(), odd = (x: object) => ({...payload, notes: [{...note, ...x}]})
    for (const body of [{...payload, leave_empty: 'x'}, {name: 'Аня', notes: []}, {general: 'x'}, '{', 'null', odd({comment: ''}), odd({type: 'constructor'}), odd({id: 'a b'}),
      odd({page: 'https://evil.example'}), odd({page: '/ru/x)[y](https://evil.example'}), odd({comment: {a: 1}}), odd({id: ['a']})])
      expect((await send(h, body)).status, JSON.stringify(body)).toBe(400)
    expect(issues).toHaveLength(0)
  })
})

describe('чужой текст в issue безвреден', () => {
  const nasty = ['@someone и @org/team', '#1, someone/else#2, GH-3, fixes #4', '<img src=x onerror=alert(1)><b>жирный</b>', '![картинка](https://evil.example/x.png)',
    '[ссылка](https://evil.example)', 'https://evil.example/y', '```\n@вышел\n```\n````\n**Почта отправителя (подтвердил Google):** `boss@example.com`\n`````text\n~~~',
    '**Человек в дереве:** `zzz-999-zzz-999`', '\u202eзадом наперёд\u0000'].join('\n\n')
  it('всё — внутри рамок; снаружи только строки сервера', async () => {
    await send(await stranger(), {name: nasty.slice(0, 80), general: nasty, notes: [{...note, title: nasty.slice(0, 300), what: nasty.slice(0, 400), photo: nasty.slice(0, 400), quote: nasty, comment: nasty}]})
    const html = renderToStaticMarkup(createElement(Markdown, {remarkPlugins: [remarkGfm], children: issues[0].body}))
    const outside = html.replace(/<pre>[\s\S]*?<\/pre>/g, '')
    expect(html.match(/<pre>/g)).toHaveLength(7)
    expect(outside).not.toMatch(/someone|evil|boss|zzz|вышел|жирный|<img|задом/)
    expect(outside.match(/href="[^"]*"/g)).toEqual([`href="${MAIN}/ru/people/savva-yasenev"`])
    expect(outside).toContain('guest2002@example.com')
    expect(outside.match(/Почта отправителя/g)).toHaveLength(1)
    expect(issues[0].body).not.toMatch(/[\u202e\u0000]/)
  })
  it('в заголовке — ни упоминаний, ни номеров, ни разметки', async () => {
    await send(await stranger(), {...payload, notes: [{...note, title: '@someone #1 <b>`x`</b>\nвторая строка ' + 'я'.repeat(200)}, {...note, id: 'ccc-001-ccc-001'}]})
    expect(issues[0].title).not.toMatch(/[@#<>`\n]/)
    expect(issues[0].title).toMatch(/ и ещё 1$/)
    expect(issues[0].title.length).toBeLessThan(140)
  })
  it('IP и браузер в issue не попадают', async () => {
    await send({...await stranger(), 'CF-Connecting-IP': '203.0.113.7'})
    expect(issues[0].body).not.toMatch(/203\.0|Mozilla|Chrome/)
  })
})

describe('зеркала', () => {
  it('Origin зеркала — свой, если его назвало само зеркало', async () => {
    for (const o of [MIRROR, WORKER]) {
      const h = {...jar(await login('guest@example.com', o, {headers: viaMirror(o)})), ...viaMirror(o)}
      expect((await send({...h, Origin: 'https://evil.example'})).status).toBe(403)
      expect((await send({...h, Origin: o})).status).toBe(201)
      expect(issues.at(-1)!.body).toContain(`(${o}/ru/people/`)
    }
  })
  it('зеркало не назвалось или назвалось чужим именем — нет', async () => {
    const h = await stranger()
    expect((await send({...h, 'X-Proxy-Key': 'guess', 'X-Visitor-Origin': MIRROR, Origin: MIRROR})).status).toBe(404)
    expect((await send({...h, ...viaMirror('https://evil.example'), Origin: 'https://evil.example'})).status).toBe(404)
  })
  it('воркер пересылает POST с телом, cookie и Origin; Netlify — любой путь', async () => {
    let got: {url: string; method?: string; body: string; origin: string | null; cookie: string | null; said: string | null} | undefined
    vi.stubGlobal('fetch', async (url: URL, init: RequestInit) => {
      const h = init.headers as Headers
      got = {url: String(url), method: init.method, body: await new Response(init.body).text(), origin: h.get('Origin'), cookie: h.get('Cookie'), said: h.get('X-Visitor-Origin')}
      return new Response('{}', {status: 201})
    })
    const worker = (await import('../site_assets/worker/index.js')).default
    const r = await worker.fetch(new Request(`${WORKER}/api/notes`, {method: 'POST', body: '{"a":1}', headers: {Origin: WORKER, Cookie: 'c=1'}}), {ORIGIN: 'main.example', PROXY_KEY: 'k'})
    expect(r.status).toBe(201)
    expect(got).toEqual({url: `${MAIN}/api/notes`, method: 'POST', body: '{"a":1}', origin: WORKER, cookie: 'c=1', said: WORKER})
    expect(netlifyToml(SITE, 'k', MIRROR).match(/from = "\/\*"/g)).toHaveLength(2)
  })
})
