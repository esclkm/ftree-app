// Подставной Google и посетители для test_site_google.py: настоящая проверка входа (_middleware.js, собранная site.mjs)
// без сети. node google_visit.mjs <site.mjs> <куда записать проверку> → JSON {название: что вышло}. Люди вымышленные.
import {createHash} from 'node:crypto'
import {pathToFileURL} from 'node:url'
const [siteMjs, out] = process.argv.slice(2)
const {writeFunctions} = await import(pathToFileURL(siteMjs))
const MAIN = 'https://main.example', MIRROR = 'https://mirror.example', SOCIAL = '/data/private/profiles.json', DOC = '/files/passport.pdf'
const print = mail => createHash('sha256').update('ftree:' + mail).digest('hex')
let n = 0
const make = async (extra = {}) => {
  const dir = `${out}.${n++}`
  writeFunctions({private_files: [DOC], social_files: [SOCIAL], open_until: '2999-01-01', open_countries: ['PL'], owner_login: 'boss',
    linked: {[print('anna@example.com')]: 'p-1'},
    deploy: {targets: [{kind: 'cloudflare-pages', role: 'main', name: 'x', url: MAIN}, {kind: 'netlify', role: 'mirror', name: 'y', url: MIRROR + '/'},
      {kind: 'folder', role: 'main', name: '/z', url: 'https://folder.example'}]}, ...extra}, dir)
  return (await import(pathToFileURL(`${dir}/_middleware.js`))).onRequest
}
const ENV = {GOOGLE_CLIENT_ID: 'client-1', GOOGLE_CLIENT_SECRET: 'hush', SESSION_SECRET: 'x'.repeat(40), PROXY_KEY: 'proxy', USER_MARIA: 'pw', SITE_PASSWORD: 'top'}
const site = await make(), closed = await make({open_until: ''}), unlinked = await make({linked: {}})
const PAGE = {Accept: 'text/html,*/*'}
const basic = (name, pass) => ({Authorization: 'Basic ' + btoa(`${name}:${pass}`)})
async function visit(path, {on = site, env = ENV, headers = {}, at = MAIN, country = 'PL', ua = 'Mozilla/5.0 Chrome/143'} = {}) {
  const request = new Request(at + path, {headers: {'User-Agent': ua, ...headers}})
  Object.defineProperty(request, 'cf', {value: {country}})
  const r = await on({request, env, next: async () => new Response('file')})
  return {status: r.status, to: r.headers.get('Location'), window: r.headers.has('WWW-Authenticate'), cookies: r.headers.getSetCookie(), headers: r.headers, text: await r.text()}
}
const jar = r => ({Cookie: r.cookies.filter(c => !/Max-Age=0/.test(c)).map(c => c.split(';')[0]).join('; ')})
const part = x => Buffer.from(JSON.stringify(x)).toString('base64url')
let asked = null  // что проверка входа отправила Google
/** Вход целиком. claims — чем испортить ответ Google; opts.state — подменить state; opts.start — как открыта страница. */
async function login(claims = {}, opts = {}) {
  const start = await visit(`/login/google?back=${encodeURIComponent(opts.back ?? '/ru/people/x')}`, opts.start)
  if (start.status !== 302) return {start}
  const q = new URL(start.to).searchParams
  globalThis.fetch = async (url, init) => {
    asked = {url, body: init.body}
    const verifier = createHash('sha256').update(init.body.get('code_verifier')).digest('base64url')
    if (init.body.get('code') !== 'good' || verifier !== q.get('code_challenge') || init.body.get('redirect_uri') !== q.get('redirect_uri')) return new Response('{}', {status: 400})
    if (opts.google) return opts.google()
    return Response.json({id_token: `${part({alg: 'RS256'})}.${part({iss: 'https://accounts.google.com', aud: 'client-1', exp: Date.now() / 1000 + 600,
      nonce: q.get('nonce'), sub: '1001', email: 'Anna@Example.com', email_verified: true, ...claims})}.sig`})
  }
  const answer = opts.answer ?? `code=${opts.code ?? 'good'}`
  const end = await visit(`/login/google/return?state=${encodeURIComponent(opts.state ?? q.get('state'))}&${answer}`,
    {...opts.start, headers: {...opts.start?.headers, ...(opts.cookie ?? jar(start))}})
  return {start, q, end}
}
const seen = async (headers, more = {}) => { const s = []; for (const p of [SOCIAL, DOC, '/data/index.json']) s.push((await visit(p, {headers, ...more})).status); return s }
const res = {}

// --- кто что видит, пока сайт открыт: [соцсети, закрытый документ, открытые данные]
const good = await login(), session = jar(good.end), token = /__Host-ftree=([^;]+)/.exec(session.Cookie)[1]
res.guest = await seen({}); res.password = await seen(basic('maria', 'pw')); res.owner = await seen(basic('Boss', 'top')); res.linked = await seen(session)
res.password_and_linked = await seen({...basic('maria', 'pw'), ...session}); res.wrong_password = await seen(basic('boss', 'pw'))
res.owner_from_guest_name = await seen(basic('maria', 'top'))
res.tricks = []
for (const p of ['/data//private/profiles.json', '/DATA/private/profiles.json', '/books/..%2Fdata%2Fprivate%2Fprofiles.json']) res.tricks.push([(await visit(p, {headers: basic('maria', 'pw')})).status, (await visit(p, {headers: session})).status])
// --- запрос к Google и ответ
res.ask = {...Object.fromEntries(good.q), at: good.start.to.split('?')[0]}
res.token_request = {url: asked.url, secret: asked.body.get('client_secret'), grant: asked.body.get('grant_type')}
res.after_login = {status: good.end.status, to: good.end.to, cookies: good.end.cookies}
res.cookie_has_mail = /anna|example\.com/i.test(decodeURIComponent(session.Cookie) + session.Cookie.split(/[=.;]/).map(x => Buffer.from(x, 'base64url')).join())
// --- доступ пропал вместе со строкой в карточке
res.removed = await seen(session, {on: unlinked})
// --- отказы: [код ответа, выдан ли вход]
const bad = async (claims, opts) => { const {end} = await login(claims, opts); return [end.status, end.cookies.some(c => c.startsWith('__Host-ftree=') && !/Max-Age=0/.test(c))] }
const other = await login()
res.refused = {
  aud: await bad({aud: 'client-2'}), iss: await bad({iss: 'https://evil.example'}), exp: await bad({exp: Date.now() / 1000 - 5}), no_exp: await bad({exp: undefined}),
  nonce: await bad({nonce: 'x'}), unverified: await bad({email_verified: false}), verified_text: await bad({email_verified: 'false'}), no_mail: await bad({email: undefined}), no_account: await bad({sub: undefined}),
  state: await bad({}, {state: 'чужой'}), other_attempt: await bad({}, {cookie: jar(other.start)}), no_attempt: await bad({}, {cookie: {}}),
  session_as_attempt: await bad({}, {cookie: {Cookie: `__Host-ftree-try=${token}`}}),
  code: await bad({}, {code: 'bad'}), google_down: await bad({}, {google: () => { throw new Error('нет связи') }}), google_nonsense: await bad({}, {google: () => new Response('<html>')}),
  stranger: await bad({email: 'stranger@example.com'}),
}
const later = Date.now
{ const l = await visit('/login/google'); Date.now = () => later() + 11 * 60e3
  res.old_attempt = (await visit(`/login/google/return?code=good&state=${new URL(l.to).searchParams.get('state')}`, {headers: jar(l)})).status
  Date.now = () => later() + 91 * 86400e3; res.old_session = await seen(session); Date.now = later }
{ const [body, sign] = token.split('.')
  const forged = part({mail: print('anna@example.com'), exp: 9e9})
  const cases = {forged: `${forged}.${sign}`, no_sign: forged, empty_sign: `${forged}.`, cut: `${body}.${sign.slice(0, -4)}`, extra: `${body}.${sign}.x`, junk: '%%%.%%%',
    attempt_as_session: good.start.cookies[0].split(';')[0].split('=')[1]}
  res.bad_cookie = {}
  for (const [k, v] of Object.entries(cases)) res.bad_cookie[k] = (await seen({Cookie: `__Host-ftree=${v}`})).slice(0, 2)
  res.other_secret = await seen(session, {env: {...ENV, SESSION_SECRET: 'y'.repeat(40)}}) }
const cancelled = await login({}, {answer: 'error=access_denied'})
res.cancelled = [cancelled.end.status, cancelled.end.text.includes('Вход через Google отменён')]
const stranger = await login({email: '<b>x@example.com'}, {start: {headers: session}})
res.stranger_page = {status: stranger.end.status, unlinked: stranger.end.text.includes('Эта почта пока не привязана'), escaped: !stranger.end.text.includes('<b>x@'),
  old_session_removed: stranger.end.cookies.some(c => /^__Host-ftree=;.*Max-Age=0/.test(c))}
// --- возврат после входа — только на свой сайт
res.back = {}
for (const b of ['/pl/people/x?a=1', 'https://evil.example/', '//evil.example', '/\\evil.example', '/..//evil.example', '/%2e%2e//evil.example', '/\t/evil.example', 'javascript:alert(1)', '/logout', '/login?by=password', ''])
{ res.back[b] = (await login({}, {back: b})).end.to
  res.back['по паролю: ' + b] = (await visit(`/login?by=password&back=${encodeURIComponent(b)}`, {headers: basic('maria', 'pw')})).to }
// --- адреса сайта: зеркало, подделанный заголовок, чужой адрес, старое зеркало без нового заголовка
const via = async (headers, at) => { const r = await visit('/login/google', {headers, at}); return r.status === 302 ? new URL(r.to).searchParams.get('redirect_uri') : null }
res.sites = {main: await via({}), mirror: await via({'X-Proxy-Key': 'proxy', 'X-Visitor-Origin': MIRROR, 'X-Visitor-Country': 'PL'}),
  fake_header: await via({'X-Visitor-Origin': 'https://evil.example', 'X-Forwarded-Host': 'evil.example', Host: 'evil.example'}),
  fake_key: await via({'X-Proxy-Key': 'guess', 'X-Visitor-Origin': MIRROR}), evil_with_key: await via({'X-Proxy-Key': 'proxy', 'X-Visitor-Origin': 'https://evil.example'}),
  old_mirror: await via({'X-Proxy-Key': 'proxy', 'X-Visitor-Country': 'PL'}), preview: await via({}, 'https://abc.main.example'), folder: await via({}, 'https://folder.example')}
const throughMirror = await login({}, {start: {headers: {'X-Proxy-Key': 'proxy', 'X-Visitor-Origin': MIRROR, 'X-Visitor-Country': 'PL'}}})
res.mirror_login = [throughMirror.end.status, throughMirror.end.to]
// --- робот с настоящим входом, и роботу нет пути к Google
res.bot = {seen: await seen(session, {ua: 'GPTBot/1.0'}), google: (await visit('/login/google', {ua: 'GPTBot/1.0'})).status}
// --- без настроек Google всё как раньше
res.unset = {}
for (const [k, env] of Object.entries({nothing: {USER_MARIA: 'pw'}, no_id: {...ENV, GOOGLE_CLIENT_ID: ''}, no_secret: {...ENV, GOOGLE_CLIENT_SECRET: undefined}, short: {...ENV, SESSION_SECRET: 'short'}, no_session: {...ENV, SESSION_SECRET: undefined}})) {
  const l = await visit('/login', {env}), c = await visit('/ru/', {env, on: closed, headers: PAGE}), g = await visit('/login/google', {env, on: closed})
  res.unset[k] = {login: [l.status, l.window], closed_page: [c.status, c.window], google: g.status, session: (await seen(session, {env})).slice(0, 2), password: (await visit('/login', {env, headers: basic('maria', 'pw')})).to}
}
// --- страница входа и вход по паролю
const page = await visit('/login?back=/pl/x', {headers: PAGE}), ask = await visit('/login?by=password&back=/pl/x'), entered = await visit('/login?by=password&back=/pl/x', {headers: basic('maria', 'pw')})
res.page = {status: page.status, window: page.window, google: page.text.includes('/login/google?back=%2Fpl%2Fx'), password: page.text.includes('/login?by=password&amp;back=%2Fpl%2Fx'), hint: /Chrome albo Safari/.test(page.text), cache: page.headers.get('Cache-Control')}
res.password_login = {ask: [ask.status, ask.window], entered: [entered.status, entered.to], cookies: entered.cookies, wrong: (await visit('/login?by=password', {headers: basic('maria', 'no')})).status}
res.languages = {}
for (const l of ['ru', 'pl', 'es', 'en', 'de']) res.languages[l] = /<html lang="(..)"/.exec((await visit('/login', {headers: {'Accept-Language': `${l}-XX,${l};q=0.9`}})).text)[1]
// --- открытый вход закончился: [код, окно пароля?, куда]
const short = r => [r.status, r.window, r.to]
res.closed = {
  guest_page: short(await visit('/ru/people/x?a=1', {on: closed, headers: PAGE})), guest_data: short(await visit('/data/index.json', {on: closed})), login: short(await visit('/login', {on: closed})),
  linked_page: short(await visit('/ru/', {on: closed, headers: {...PAGE, ...session}})), linked: await seen(session, {on: closed}), linked_abroad: await seen(session, {country: 'XX'}),
  expired_data: short(await visit('/data/index.json', {on: closed, headers: {Cookie: '__Host-ftree=x.y'}})),
  password_user: short(await visit('/ru/', {on: closed, headers: {...PAGE, ...jar(entered)}})), password: await seen(basic('maria', 'pw'), {on: closed}),
}
const outAgain = await visit('/logout', {headers: session})
res.logout = [outAgain.status, outAgain.to, outAgain.cookies.every(c => /Max-Age=0/.test(c))]
console.log(JSON.stringify(res))
