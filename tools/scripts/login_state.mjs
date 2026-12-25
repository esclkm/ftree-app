/**
 * Вошёл ли Павел — по странице, которая уже открыта в своей вкладке, без лишних загрузок сайта.
 *
 * Раньше каждая проверка открывала новую вкладку, заново грузила сайт и закрывала её; FamilySearch от частых
 * заходов отвечает 429. Теперь: своя вкладка уже на сайте и там виден вход — ни одной загрузки.
 *
 *   loginState(tab, site, {fresh, wait}) → {in, why} | {stop, why}
 *   tab = { evaluate(js), navigate(url) }; site — запись SITES из browser_cdp.mjs.
 *   fresh — всё равно загрузить заново (сайт ответил 401, а на странице «вошёл»; вошли в другой вкладке).
 *   wait  — Павел сейчас входит в этой вкладке: не перезагружать то, что у него перед глазами.
 */
const STOP_SIGNS = /are you a robot|unusual activity|captcha|подтвердите, что вы не робот|too many requests|слишком много запросов/i;
const LOOK = '({href:location.href,password:!!document.querySelector("input[type=password]"),text:document.body?document.body.innerText.slice(0,5000):""})';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const parse = (u) => { try { return new URL(u); } catch { return null; } };
const same = (a, b) => !!a && !!b && a.origin === b.origin && a.pathname.replace(/\/$/, '') === b.pathname.replace(/\/$/, '');

// страница, по которой признаку входа можно верить: ровно страница проверки или любая из site.here
export function canJudge(site, href) {
  const u = parse(href);
  return same(u, parse(site.check)) || !!(u && site.here?.(u));
}

// страница ушла посреди проверки (переадресация на вход) — дождаться и спросить снова
async function retry(fn, pause) {
  for (let i = 0; ; i++) {
    try { return await fn(); } catch (e) {
      if (i >= 3 || !/navigated or closed|context was destroyed/i.test(e.message)) throw e;
      await sleep(pause);
    }
  }
}

export async function loginState(tab, site, { fresh = false, wait = false, pause = 2500 } = {}) {
  const look = () => retry(() => tab.evaluate(LOOK), pause);
  const judge = (page) => STOP_SIGNS.test(page.text)
    ? { stop: true, why: 'сайт просит доказать, что не робот, или ограничил запросы' }
    : retry(() => tab.evaluate(site.js), pause);
  if (!fresh) {
    const page = await look();
    const u = parse(page.href);
    const known = canJudge(site, page.href);
    const s = known ? await judge(page) : null;
    if (s && (s.stop || s.in)) return s;
    // форма входа: Павел может вводить пароль или код — не перезагружаем
    if (page.password || (u && u.hostname === site.authHost)) return s || { in: false, why: 'открыта форма входа' };
    // пока ждём входа, грузим только после того, как вход увёл на другую страницу того же сайта
    if (wait && (known || !u || u.origin !== new URL(site.check).origin || same(u, new URL(site.login)))) {
      return s || { in: false, why: 'ждём входа' };
    }
  }
  await tab.navigate(site.check);
  return judge(await look());
}
