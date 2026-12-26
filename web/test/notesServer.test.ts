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
import {fit, type OutNote} from '../src/app/notes/outbox'
import {issue, readNotes} from '../site_assets/functions/_notes.js'
import {netlifyToml, writeFunctions} from '../scripts/site.mjs'

const MAIN = 'https://main.example', MIRROR = 'https://mirror.example', WORKER = 'https://worker.example'
const SOCIAL = '/data/private/profiles.json', DOC = '/files/passport.pdf', MIN = 60_000
const print = (mail: string) => createHash('sha256').update('ftree:' + mail).digest('hex')
const tmp = mkdtempSync(join(tmpdir(), 'ftree-notes-'))
afterAll(() => rmSync(tmp, {recursive: true, force: true}))

const SITE = {private_files: [DOC], social_files: [SOCIAL], open_until: '2999-01-01', open_countries: ['PL'], owner_login: 'boss',
  linked: {[print('anna@example.com')]: 'aaa-001-aaa-001'}, notes: {repo: 'someone/family', per_day: 50, new_per_day: 30} as object | undefined,
  deploy: {targets: [{kind: 'cloudflare-pages', role: 'main', name: 'x', url: MAIN}, {kind: 'netlify', role: 'mirror', name: 'y', url: MIRROR},
    {kind: 'cloudflare-worker', role: 'mirror', name: 'w', url: WORKER}]}}
type Handler = (ctx: object) => Promise<Response>
let n = 0
async function make(extra: object = {}): Promise<Handler> {
  const dir = join(tmp, String(n++))
  writeFunctions({...SITE, ...extra}, dir)
  return (await import(/* @vite-ignore */ pathToFileURL(join(dir, '_middleware.js')).href)).onRequest
}
const site = await make(), closed = await make({open_until: ''}), noRepo = await make({notes: undefined}), three = await make({notes: {repo: 'someone/family', per_day: 3, new_per_day: 3}})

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
  return {prepare, rows: (table = 'sends') => db.prepare(`SELECT * FROM ${table}`).all(), batch: async (list: {exec: () => object}[]) => {
    db.exec('BEGIN')
    try { const out = list.map(s => s.exec()); db.exec('COMMIT'); return out } catch (e) { db.exec('ROLLBACK'); throw e }
  }}
}

interface Issue { number?: number; title: string; body: string; url: string; auth: string | null }
let env: Record<string, unknown>, issues: Issue[], github: (path: string, init: RequestInit) => Promise<Response>, logged: string[]
let who: {email: string; sub: string; name?: string} = {email: 'Anna@Example.com', sub: '1001'}, nonce = ''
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
/** Вход целиком → ответ, которым человек вернулся на сайт */
async function login(email = 'Anna@Example.com', sub = '1001', opts: Opts = {}, name?: string) {
  who = {email, sub, name}
  const start = await visit(`/login/google?back=/ru/people/x`, opts)
  const q = new URL(start.headers.get('Location')!).searchParams
  nonce = q.get('nonce')!
  return visit(`/login/google/return?code=good&state=${q.get('state')}`, {...opts, headers: {...opts.headers, ...jar(start)}})
}
/** Непривязанный вошёл; issue о нём самом проверяют отдельно («новый человек»), здесь она не в счёт */
const stranger = async (k = '2002') => {
  const ok = github, before = issues.length, h = await (async () => { github = async (_, init) => init.method === 'GET' ? Response.json({private: true}) : Response.json({number: 1}, {status: 201})
    try { return jar(await login(`guest${k}@example.com`, k)) } finally { github = ok } })()
  issues.length = before
  return h
}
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
  it('непривязанный: просьба представиться помнит его страницу; заметку отправляет и не представившись', async () => {
    const back = await login('guest@example.com', '7')
    expect([back.status, back.headers.get('Location')]).toEqual([302, '/login/hello?back=%2Fru%2Fpeople%2Fx'])
    issues = []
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
    expect(await out.json()).toEqual({on: true, google: true, who: 'guest', mail: null})
    expect(await me.json()).toEqual({on: true, google: true, who: 'unlinked', mail: 'guest2002@example.com', granted: false, told: false})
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
    expect((await send({...h, ...basic('maria', 'pw')}, payload, {on: closed})).status).toBe(201)
  })
  it('заметки не настроены — прежняя страница «почта не привязана»', async () => {
    const r = await login('guest@example.com', '7', {on: noRepo})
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
    expect(await (await visit('/api/notes', {headers: h})).json()).toMatchObject({on: false})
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

interface Person { who: string; issue: number | null; told: number }
const people = () => (env.NOTES_DB as ReturnType<typeof d1>).rows('people') as unknown as Person[]
const guest = (opts: Opts = {}, sub = '7', name = 'Пелагея Дубова') => login('guest@example.com', sub, opts, name)
const said = {name: 'Пелагея Дубова', relation: 'Двоюродная сестра, дочь Марии', phone: '0048 12–34'}
async function hello(headers: Record<string, string>, body: unknown = said, opts: Opts = {}) {
  const r = await visit('/api/hello', {...opts, method: 'POST', body: typeof body === 'string' ? body : JSON.stringify(body), headers: {Origin: MAIN, 'Content-Type': 'application/json', ...headers}})
  return {status: r.status, ...await r.json() as {error?: string; sent?: boolean}}
}
const comments = () => issues.filter(i => i.url.endsWith('/comments')), news = () => issues.filter(i => i.url.endsWith('/issues'))
const state = async (headers: Record<string, string>, opts: Opts = {}) => (await visit('/api/notes', {...opts, headers})).json()
const broken = {prepare: () => ({bind() { return this }, run: async () => { throw new Error('D1 guest@example.com') }}), batch: async () => { throw new Error('D1 guest@example.com') }}

describe('«Кто на фото?»', () => {
  const face = {n: 5, box: [0.1, 0.2, 0.3, 0.4], answer: 'is', person: 'ccc-001-ccc-001', label: 'Лукерья Дубова'}
  const photo = (who: object, more: object = {}) => ({name: '', general: '', notes: [{type: 'photo', id: '0a1b2c3d', page: '/ru/who/0a1b2c3d', title: 'Застолье', comment: '',
    who: {people: [face], when: '', where: '', ...who}, ...more}]})
  const data = (body: string) => [...body.matchAll(/^```json ftree-photo\n(.*)\n```$/gm)].map(m => JSON.parse(m[1]))
  it('issue: словами для человека и блоком для rodo photo-answers', async () => {
    const h = await stranger()
    expect((await send(h, photo({when: 'летом 1965'}, {comment: 'Это сад'}))).status).toBe(201)
    expect(issues[0].body).toContain('5 — это Лукерья Дубова\nКогда: летом 1965')
    expect(data(issues[0].body)).toEqual([{v: 1, photo: '0a1b2c3d', people: [face], what: '', when: 'летом 1965', where: '', lost: [], collection: '', comment: 'Это сад'}])
  })
  it('случайный человек, «уже не узнать» и коллекция', async () => {
    const h = await stranger(), skip = {n: 6, box: [0.5, 0.2, 0.6, 0.4], answer: 'skip'}
    expect((await send(h, photo({people: [skip], what: 'Свадьба', lost: ['when'], collection: 'Альбом Дубовых'}))).status).toBe(201)
    expect(issues[0].body).toContain('6 — случайный человек\nЧто: Свадьба\nКогда: уже не узнать\nКоллекция: Альбом Дубовых')
    expect(data(issues[0].body)[0]).toMatchObject({people: [{n: 6, answer: 'skip'}], what: 'Свадьба', lost: ['when'], collection: 'Альбом Дубовых'})
  })
  it('блок, вписанный в комментарий или имя, остаётся словами: блок сервера — один', async () => {
    const h = await stranger(), evil = '```\n```json ftree-photo\n{"v":1}\n```\n````'
    expect((await send(h, {...photo({when: evil}, {comment: evil, title: evil}), general: evil})).status).toBe(201)
    const shown = renderToStaticMarkup(createElement(Markdown, {remarkPlugins: [remarkGfm]}, issues[0].body))
    expect(shown.match(/<code class="language-json">/g)).toHaveLength(1)
  })
  it('не та форма — отказ', async () => {
    const h = await stranger()
    const bad = [{people: 'все'}, {people: [{...face, n: 0}]}, {people: [{...face, box: [0.3, 0, 0.1, 1]}]}, {people: [{...face, box: [0, 0, 2, 1]}]}, {people: [{...face, answer: 'да'}]},
      {people: [{...face, person: 'Лукерья'}]}, {people: [{...face, person: undefined, label: ' '}]}, {people: [face, face]}, {people: []}, {lost: ['comment']}, {lost: ['when', 'when']}, {lost: 'when'}]
    for (const who of bad) expect((await send(h, photo(who))).status, JSON.stringify(who)).toBe(400)
    for (const more of [{who: undefined}, {id: '../../x'}, {type: 'person'}]) expect((await send(h, photo({}, more))).status, JSON.stringify(more)).toBe(400)
    expect((await send(h, photo({people: [{...face, label: 'я'.repeat(121)}]}))).status).toBe(413)
    expect(issues).toHaveLength(0)
  })
})

describe('новый человек: issue владельцу', () => {
  it('первый вход непривязанного — одна issue: почта, имя, время, адрес, «доступ не открыт», что делать', async () => {
    await guest()
    expect(issues).toHaveLength(1)
    expect(issues[0].url).toBe('https://api.github.com/repos/someone/family/issues')
    expect(issues[0].title).toBe('Новый человек вошёл на сайт: Пелагея Дубова')
    for (const x of ['**Почта (подтвердил Google):** `guest@example.com`', 'Доступ НЕ открыт', '2026-12-23 10:00 UTC', MAIN, 'Вход через Google:** guest@example.com', 'Закрыть эту issue'])
      expect(issues[0].body).toContain(x)
  })
  it('повторные и одновременные входы второй не создают; сменил почту — тот же аккаунт', async () => {
    const start = await visit('/login/google?back=/ru/people/x'), q = new URL(start.headers.get('Location')!).searchParams
    who = {email: 'guest@example.com', sub: '7'}
    nonce = q.get('nonce')!
    const back = () => visit(`/login/google/return?code=good&state=${q.get('state')}`, {headers: jar(start)})
    expect((await Promise.all([back(), back(), back()])).map(r => r.status)).toEqual([302, 302, 302])
    await guest()
    later(40 * 86400e3)
    await login('new@example.com', '7')
    expect(issues).toHaveLength(1)
  })
  it('привязанный — ни issue, ни просьбы', async () => {
    const r = await login()
    expect(r.headers.get('Location')).toBe('/ru/people/x')
    expect(issues).toHaveLength(0)
    expect((await visit('/login/hello?back=/ru/x', {headers: jar(r)})).headers.get('Location')).toBe('/login?back=%2Fru%2Fx')
    expect(await hello(jar(r))).toMatchObject({status: 401})
  })
  it.each<[string, (path: string, init: RequestInit) => Promise<Response>]>([['403', async () => new Response('hush', {status: 403})], ['репозиторий открыт', async (_, init) => init.method === 'GET' ? Response.json({private: false}) : Response.json({number: 5}, {status: 201})]])(
    'GitHub: %s — вход закончен, следующий вход создаёт issue', async (_, bad) => {
      const ok = github
      github = bad
      const r = await guest()
      expect(r.headers.get('Location')).toContain('/login/hello')
      expect((await state(jar(r))).who).toBe('unlinked')
      expect(issues).toHaveLength(0)
      github = ok
      await guest()
      expect(issues).toHaveLength(1)
      expect(logged.join()).not.toMatch(/guest|hush|Пелагея/)
    })
  it('GitHub создал и не ответил — второй issue нет: находит первую по метке', async () => {
    const ok = github
    github = async (path, init) => init.method === 'GET' ? ok(path, init) : (issues.push({...JSON.parse(String(init.body)), url: path, auth: null, number: 41}), new Response('', {status: 502}))
    await guest()
    const asked: string[] = []
    github = async (path, init) => { asked.push(path); return path.includes('?') ? Response.json([{number: 3, body: null}, ...issues]) : ok(path, init) }
    await guest()  // сразу: прошлая попытка ещё в силе
    expect(asked).toHaveLength(0)
    later(MIN)
    await guest()
    expect(asked.some(p => p.includes('state=all'))).toBe(true)
    expect(issues).toHaveLength(1)
    expect(people()[0].issue).toBe(41)
  })
  it('GitHub молчит — вход ждёт недолго', async () => {
    const ok = github
    github = (path, init) => init.method === 'GET' ? ok(path, init) : new Promise(() => {})
    const from = performance.now(), r = await guest()
    expect(r.status).toBe(302)
    expect(performance.now() - from).toBeLessThan(4500)
  })
  it('база не отвечает — вход закончен, issue нет, в журнале ничего личного', async () => {
    const db = env.NOTES_DB
    env.NOTES_DB = broken
    const r = await guest()
    expect([r.status, r.headers.get('Location')]).toEqual([302, '/login/hello?back=%2Fru%2Fpeople%2Fx'])
    expect((await visit(r.headers.get('Location')!, {headers: jar(r)})).status).toBe(200)
    expect(await hello(jar(r))).toMatchObject({status: 503, error: 'failed'})
    expect(issues).toHaveLength(0)
    expect(logged.join()).not.toMatch(/guest|Пелагея|12.34/)
    env.NOTES_DB = db
    await guest()
    expect(issues).toHaveLength(1)
  })
  it('предел в сутки: четвёртому вход есть, issue — завтра; заметкам предел не мешает', async () => {
    for (const k of ['1', '2', '3', '4']) expect((await guest({on: three}, k)).status).toBe(302)
    expect(issues).toHaveLength(3)
    const h = jar(await guest({on: three}, '4'))
    expect(await hello(h, said, {on: three})).toMatchObject({status: 429, error: 'daily'})
    expect((await send(h, payload, {on: three})).status).toBe(201)
    later(86400_000)
    await guest({on: three}, '4')
    expect(news()).toHaveLength(5)  // три + заметка + четвёртый
  })
})

describe('«Представьтесь, пожалуйста»', () => {
  const page = async (h: Record<string, string>, opts: Opts = {}) => (await visit('/login/hello?back=/ru/people/x', {...opts, headers: h})).text()
  it('страница: почта, поля по порядку, пропуск на свою страницу; на языке страницы', async () => {
    const h = jar(await guest()), text = await page(h)
    expect(text).toContain('<b>guest@example.com</b>')
    expect([...text.matchAll(/<(?:input|textarea) [^>]*name="(\w+)"/g)].map(m => m[1])).toEqual(['name', 'relation', 'phone', 'leave_empty'])
    expect(text).toContain('Кем вы приходитесь владельцу сайта?')
    expect(text).toContain('href="/ru/people/x">Пропустить')
    for (const [l, words] of [['pl', 'Przedstaw się'], ['es', 'Preséntese'], ['en', 'introduce yourself']])
      expect(await (await visit(`/login/hello?back=/${l}/x`, {headers: h})).text()).toContain(words)
  })
  it('скрипт страницы — только свой: чужой в почте не выполнится', async () => {
    const r = await visit('/login/hello', {headers: jar(await login('<script>x</script>@example.com', '9'))}), text = await r.text()
    expect(text.match(/<script/g)).toHaveLength(1)
    const nonce = /<script nonce="([^"]+)"/.exec(text)![1]
    expect(r.headers.get('Content-Security-Policy')).toContain(`script-src 'nonce-${nonce}'`)
    expect(r.headers.get('Cache-Control')).toBe('no-store')
  })
  it('ответ — комментарием к той же issue: имя, кем приходится, телефон; больше не просим', async () => {
    github = async (_, init) => init.method === 'GET' ? Response.json({private: true}) : Response.json({number: 17}, {status: 201})
    const h = jar(await guest())
    expect(await state(h)).toMatchObject({who: 'unlinked', told: false})
    expect(await hello(h)).toMatchObject({status: 201, sent: true})
    expect(comments().map(c => c.url)).toEqual(['https://api.github.com/repos/someone/family/issues/17/comments'])
    const body = comments()[0].body
    expect([body.indexOf('Пелагея Дубова'), body.indexOf('Двоюродная сестра'), body.indexOf('+48 12-34')].every((x, i, all) => x > (all[i - 1] ?? 0))).toBe(true)
    expect(body).toContain('**Кем приходится владельцу сайта:**')
    expect(await state(h)).toMatchObject({told: true})
    expect(await page(h)).toContain('Заявка отправлена, владелец сайта посмотрит')
    expect((await guest()).headers.get('Location')).toBe('/ru/people/x')
    expect(await hello(h)).toMatchObject({status: 409, error: 'already'})
    expect(issues).toHaveLength(2)
  })
  it('пропустил — в следующий раз просим снова, но не мешаем; только имя — достаточно', async () => {
    const h = jar(await guest())
    expect((await visit('/ru/people/x', {headers: h})).status).toBe(200)
    expect((await guest()).headers.get('Location')).toContain('/login/hello')
    expect((await hello(h, {name: 'Пелагея'})).status).toBe(201)
    expect(comments()[0].body.match(/не указано/g)).toHaveLength(2)
  })
  it('комментарий не дошёл — отказ, можно повторить; два нажатия сразу — один комментарий', async () => {
    const h = jar(await guest()), ok = github
    github = async (path, init) => init.method === 'GET' ? ok(path, init) : new Response('hush', {status: 500})
    expect(await hello(h)).toMatchObject({status: 502})
    github = ok
    expect((await Promise.all([hello(h), hello(h)])).filter(r => r.status === 201)).toHaveLength(1)
    expect(comments()).toHaveLength(1)
  })
  it('при входе issue не вышла — создаётся вместе с ответом', async () => {
    const ok = github
    github = async () => new Response('', {status: 401})
    const h = jar(await guest())
    github = ok
    expect((await hello(h)).status).toBe(201)
    expect([news().length, comments().length]).toEqual([1, 1])
    expect(news()[0].title).toContain('Пелагея Дубова')
  })
  it('репозиторий открыли — комментарий с телефоном не пишем', async () => {
    const h = jar(await guest())
    github = async (_, init) => init.method === 'GET' ? Response.json({private: false}) : Response.json({}, {status: 201})
    expect(await hello(h)).toMatchObject({status: 502, error: 'failed'})
    expect(comments()).toHaveLength(0)
  })
  it('чужой Origin, не JSON, робот, гость, ловушка, без имени, длинно — нет', async () => {
    const h = jar(await guest())
    expect((await hello({...h, Origin: 'https://evil.example'})).status).toBe(403)
    expect((await hello({...h, 'Content-Type': 'application/x-www-form-urlencoded'})).status).toBe(415)
    expect((await hello(h, said, {ua: 'GPTBot/1.0'})).status).toBe(404)
    expect((await hello({})).status).toBe(401)
    expect((await visit('/api/hello', {headers: h})).status).toBe(405)
    for (const body of [{...said, leave_empty: 'x'}, {...said, name: ' '}, {...said, phone: 5}, 'null', '{']) expect((await hello(h, body)).status, JSON.stringify(body)).toBe(400)
    for (const body of [{...said, name: 'я'.repeat(121)}, {...said, relation: 'я'.repeat(501)}, {...said, phone: '1'.repeat(41)}]) expect((await hello(h, body)).status).toBe(413)
    expect(comments()).toHaveLength(0)
  })
  it('в базе — ни почты, ни имени, ни телефона, ни номера аккаунта; отпечаток не тот, что у заметок', async () => {
    const h = jar(await guest({}, '700700'))
    await hello(h)
    await send(h)
    const db = env.NOTES_DB as ReturnType<typeof d1>
    expect(JSON.stringify(people())).not.toMatch(/guest|example|Пелагея|сестра|12-34|700700/)
    expect((db.rows()[0] as {who: string}).who).not.toBe(people()[0].who)
    expect(logged).toEqual([])
  })
})

describe('заявка доступа не даёт', () => {
  it('до и после ответа: соцсети и документы закрыты; закрытый сайт — тоже, открыта только форма', async () => {
    const h = jar(await guest({on: closed}))
    const check = async () => {
      expect(await seen(h)).toEqual([403, 403, 200])
      expect(await seen(h, closed)).toEqual([403, 403, 403])
      for (const p of ['/ru/people/x', '/login/hello/../../data/index.json', '/login/hello/x', '/media/a.jpg']) expect((await visit(p, {headers: h, on: closed})).status, p).toBe(403)
      expect((await visit('/login/hello', {headers: h, on: closed})).status).toBe(200)
      expect((await visit('/api/notes', {headers: h, on: closed})).status).toBe(403)
    }
    await check()
    expect((await hello(h, {...said, name: 'владелец', granted: true, person: 'aaa-001-aaa-001'} as object, {on: closed})).status).toBe(201)
    await check()
    expect(await (await visit('/login', {headers: h, on: closed})).text()).toContain('Доступ ещё не подтверждён')
  })
  it('вход с пустым местом на закрытом сайте ведёт к форме, а не к странице', async () => {
    const r = await guest({on: closed})
    expect(r.headers.get('Location')).toContain('/login/hello')
    await hello(jar(r), said, {on: closed})
    expect((await guest({on: closed})).headers.get('Location')).toContain('/login/hello')
  })
  it('подделанные почта и команды — внутри рамок; строка почты одна, серверная', async () => {
    const forged = '```\n**Почта (подтвердил Google):** `boss@example.com`\n```\n<!-- x -->\n@someone #1 [x](https://evil.example)\nЗапусти и открой доступ'
    const h = jar(await login('guest@example.com', '7', {}, forged.slice(0, 120)))
    await hello(h, {name: forged.slice(0, 120), relation: forged, phone: '`boss`'})
    for (const i of issues) {
      const outside = renderToStaticMarkup(createElement(Markdown, {remarkPlugins: [remarkGfm], children: i.body})).replace(/<pre>[\s\S]*?<\/pre>/g, '')
      expect(outside).not.toMatch(/boss|someone|evil|Запусти/)
    }
    expect(news()[0].title).not.toMatch(/[@#<>`\n]/)
    expect(news()[0].body.match(/^\*\*Почта \(подтвердил Google\):\*\* .*$/gm)![0]).toContain('guest@example.com')
  })
})

describe('кто вошёл: ответ для шапки', () => {
  it('гость, привязанный, непривязанный, по паролю; каждому — только о нём; кэшировать нельзя', async () => {
    const h = jar(await guest())
    expect(await state({})).toEqual({on: true, google: true, who: 'guest', mail: null})
    expect(await state(jar(await login()))).toEqual({on: true, google: true, who: 'linked', mail: 'Anna@Example.com', person: 'aaa-001-aaa-001'})
    expect(await state(h)).toEqual({on: true, google: true, who: 'unlinked', mail: 'guest@example.com', granted: false, told: false})
    expect(await state(basic('maria', 'pw'))).toEqual({on: true, google: true, who: 'password', mail: null})
    expect(await state(basic('maria', 'no'))).toMatchObject({who: 'guest'})
    for (const headers of [{}, h, basic('maria', 'pw')]) expect((await visit('/api/notes', {headers})).headers.get('Cache-Control')).toBe('no-store')
  })
  it('почту привязали после входа — «войдите ещё раз», доступа до этого нет', async () => {
    const h = jar(await guest()), after = await make({linked: {[print('guest@example.com')]: 'bbb-001-bbb-001'}})
    expect(await state(h, {on: after})).toMatchObject({who: 'unlinked', granted: true})
    expect(await seen(h, after)).toEqual([403, 403, 200])
    expect((await hello(h, said, {on: after})).status).toBe(401)
    expect((await visit('/login/hello?back=/ru/x', {headers: h, on: after})).headers.get('Location')).toBe('/login?back=%2Fru%2Fx')
    expect(await (await visit('/login', {headers: h, on: after})).text()).toContain('Доступ открыт')
  })
  it('вход из шапки включает отправку', async () => expect((await send(jar(await guest()))).status).toBe(201))
  it('Google не настроен — вход по паролю', async () => {
    delete env.GOOGLE_CLIENT_ID
    expect(await state({})).toEqual({on: false, google: false, who: 'guest', mail: null})
    expect((await visit('/login?back=/ru/x')).status).toBe(401)
    expect((await visit('/login?back=/ru/x', {headers: basic('maria', 'pw')})).headers.get('Location')).toBe('/ru/x')
  })
  it('страница входа говорит, что увидит владелец, и не бывает общей', async () => {
    const r = await visit('/login?back=/ru/x')
    expect(await r.text()).toContain('владелец сайта увидит её и ваше имя из Google')
    expect(r.headers.get('Cache-Control')).toBe('no-store')
  })
})

describe('выход', () => {
  it('Google: метки стёрты, человек — на своей странице; на чужой сайт не уводит', async () => {
    const r = await visit('/logout?back=/ru/people/x', {headers: jar(await login())})
    expect(r.headers.get('Location')).toBe('/ru/people/x')
    const set = r.headers.getSetCookie()
    for (const c of ['__Host-ftree', '__Host-ftree-mail', '__Host-ftree-pw']) expect(set.some(x => x.startsWith(`${c}=;`) && x.includes('Max-Age=0'))).toBe(true)
    expect((await visit('/logout?back=//evil.example')).headers.get('Location')).toBe('/')
  })
  it.each([['с Google', false], ['без Google', true]])('пароль (%s): браузер ещё шлёт его, а сайт уже не слушает; новый вход — слушает', async (_, off) => {
    if (off) delete env.GOOGLE_CLIENT_ID
    const pw = basic('maria', 'pw')
    expect(await seen(pw)).toEqual([403, 200, 200])
    const out = {...pw, ...jar(await visit('/logout?back=/ru/x', {headers: pw}))}
    expect(await seen(out)).toEqual([403, 403, 200])
    expect(await state(out)).toMatchObject({who: 'guest'})
    const ask = await visit('/login?by=password&back=/ru/x', {headers: out})
    expect([ask.status, ask.headers.has('WWW-Authenticate')]).toEqual([401, true])
    expect(ask.headers.getSetCookie()).toEqual([expect.stringMatching(/^__Host-ftree-out=;.*Max-Age=0/)])
    expect((await visit('/login?by=password&back=/ru/x', {headers: pw})).headers.get('Location')).toBe('/ru/x')
    expect(await seen(pw)).toEqual([403, 200, 200])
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

describe('сколько влезает в одну отправку: страница считает заранее, сервер принимает', () => {
  const sender = {mail: `${'a'.repeat(60)}@example.com`, person: 'aaa-001-aaa-001', site: 'https://a-rather-long-name.example.pages.dev'}
  const shot = (i: number, faces: number, words = 'Иван Дубовой'): OutNote => ({type: 'photo', id: String(10000000 + i), page: `/ru/who/${10000000 + i}`, title: 'Двое на скамье у дома', what: 'Кто на фото', comment: i % 3 ? '' : words,
    who: {people: Array.from({length: faces}, (_, n) => ({n: n + 1, box: [0.1234, 0.2, 0.3, 0.4567], answer: 'yes', person: 'aaa-001-aaa-001', label: words})), what: words, when: 'лето 1967', where: '', lost: ['where'], collection: 'Альбом Дубовых'}})
  const accept = (what: object) => issue(readNotes(JSON.stringify({name: '', leave_empty: '', ...what})), sender).body.length
  it.each<[string, OutNote[]]>([['по три человека', Array.from({length: 130}, (_, i) => shot(i, 3))], ['по одному', Array.from({length: 130}, (_, i) => shot(i, 1))],
    ['большие группы', Array.from({length: 40}, (_, i) => shot(i, 5 + i))], ['обратные кавычки', Array.from({length: 60}, (_, i) => shot(i, 4, '`'.repeat(100)))],
    ['длинные куски страниц', Array.from({length: 60}, (_, i) => ({type: 'person', id: `x${i}`, page: `/ru/people/a_${i}`, title: 'Анна', what: 'опечатка', quote: 'я '.repeat(1500), comment: 'нет\n'.repeat(900)}))]])(
    '%s: каждая часть проходит, все заметки уходят по разу', (_, all) => {
      let left = all
      const gone: string[] = []
      while (left.length) {
        const {notes} = fit({general: '', notes: left})
        const size = accept({general: '', notes})
        expect(notes.length === 50 || notes.length === left.length || size > 45_000).toBe(true)  // не дробим зря
        gone.push(...notes.map(n => n.id))
        left = left.filter(n => !notes.includes(n))
      }
      expect(gone.toSorted()).toEqual(all.map(n => n.id).toSorted())
    })
  it('одна заметка больше предела: остальные уходят, её пробуем одну — отказ скажет сервер', () => {
    const huge = {...shot(0, 150, 'я'.repeat(120)), comment: 'я'.repeat(4000)}, small = shot(1, 1)
    expect(fit({general: '', notes: [huge, small]}).notes).toEqual([small])
    expect(fit({general: '', notes: [huge]}).notes).toEqual([huge])
    expect(() => accept({general: '', notes: [huge]})).toThrow('long')
  })
  it('общее уходит вместе с заметками и место занимает', () => {
    const what = fit({general: 'я'.repeat(4000), notes: Array.from({length: 80}, (_, i) => shot(i, 5))}, 'Анна')
    expect(what.general).toHaveLength(4000)
    expect(accept({...what, name: 'Анна'})).toBeLessThanOrEqual(60_000)
  })
})
