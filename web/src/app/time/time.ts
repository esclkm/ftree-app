// «Машина времени»: расчёт без страницы — кто на экране в выбранные годы, какой снимок ему подходит, кто с кем семья, что тогда было.
// Правило одно на всё: ничего из более позднего, чем конец выбранных лет. Проверяют тесты (test/time.test.ts).
import type {Id, TimeEvent, TimeFile, TimePair, TimePerson, TimePhoto, TimeShot} from '../../data/schema.gen'
import type {Kinship} from '../../kin/graph'
import type {Taken} from '../shotYear'

/** Сколько лет на экране: чем дальше в прошлое, тем реже записи. Границы отрезков считаем от 1850: 1830–1849, 1850–1859, 1920–1924 */
const EPOCH = 1850
const stepAt = (y: number): number => (y >= 1920 ? 5 : y >= EPOCH ? 10 : 20)
/** Младше — ребёнок: взрослое фото ему не ставим */
export const ADULT = 16
/** Снимок дальше от выбранных лет, чем столько, — с подписью года */
export const FAR = 10
/** Не показываем «когда жил, неизвестно» дальше этого от лет, когда о человеке что-то известно */
const LIFE = 90

export interface Years { from: number; to: number }
export const yearsAt = (y: number): Years => ({from: y, to: y + stepAt(y) - 1})
/** Отрезок, в который попадает год */
export const periodAt = (y: number): Years => yearsAt(EPOCH + Math.floor((y - EPOCH) / stepAt(y)) * stepAt(y))
/** Все отрезки подряд, от года до года, — деления шкалы */
export function periods(first: number, last: number): Years[] {
  const out = [periodAt(first)]
  while (out.at(-1)!.to < last) out.push(yearsAt(out.at(-1)!.to + 1))
  return out
}

// ---------- чей род ----------

/** Главный супруг — первый, с кем не разведены; разведены со всеми — первый */
export function mainSpouse(kin: Kinship, me: Id): Id | null {
  const all = (kin.P[me]?.s ?? []).filter(id => kin.P[id])
  return all.find(id => !kin.divorced(me, id)) ?? all[0] ?? null
}

/** Человек, его предки и — с галочкой — братья и сёстры каждого из них (его дети сюда не входят) */
export function lineage(kin: Kinship, root: Id, siblings = false): Set<Id> {
  const out = new Set<Id>([root])
  for (const id of out) for (const p of kin.P[id]?.p ?? []) if (kin.P[p]) out.add(p)
  const direct = [...out]  // предки; братья и сёстры дальше добавляют себя, но не свою родню
  if (siblings) for (const id of direct) for (const p of kin.P[id].p) for (const c of kin.P[p]?.c ?? []) out.add(c)
  return out
}

const WORDS = ['me', 'spouse', 'both']
/** of — человек (адрес страницы или номер), а не слово me, spouse, both */
export const personOf = (kin: Kinship, of: string): Id | undefined => (WORDS.includes(of) ? undefined : kin.P[of] ? of : kin.bySlug[of])

export interface Chosen { roots: Id[]; note?: 'no_spouse' | 'who' }
/** of из адреса: me | spouse | both | <адрес или номер человека>. who — «я» не выбран, спросить; no_spouse — супруга в дереве нет */
export function rootsOf(kin: Kinship, me: Id | null, of: string): Chosen {
  const other = personOf(kin, of)
  if (other) return {roots: [other]}
  if (!me) return {roots: [], note: 'who'}
  if (of !== 'spouse' && of !== 'both') return {roots: [me]}
  const spouse = mainSpouse(kin, me)
  if (!spouse) return {roots: of === 'both' ? [me] : [], note: 'no_spouse'}
  return {roots: of === 'both' ? [me, spouse] : [spouse]}
}

// ---------- жив ли ----------

/** alive — жив; likely — точных записей уже нет, но предположительно ещё жив (likely в time.json); unknown — родился, но дальше last о нём ничего нет; nodate — когда жил, неизвестно; hidden — не родился, умер раньше
 *  или ему было бы больше 90 */
export type State = 'alive' | 'likely' | 'unknown' | 'nodate' | 'hidden'
export function stateIn(p: TimePerson, w: Years): State {
  if (p.born && p.born.year > w.to) return 'hidden'
  if (p.died && p.died.year < w.from) return 'hidden'
  if (p.until !== undefined && p.until < w.from) return 'hidden'
  if (p.born) return p.last === undefined || p.last >= w.from ? 'alive' : (p.likely ?? 0) >= w.from ? 'likely' : 'unknown'
  const known = p.seen ?? (p.died && [p.died.year, p.died.year])
  if (!known) return 'nodate'
  if (known[0] > w.to) return known[0] - w.to > LIFE ? 'hidden' : 'nodate'  // раньше первого упоминания: родился ли уже — не знаем
  return p.seen && known[1] >= w.from ? 'alive' : p.died ? 'alive' : 'unknown'
}

/** Возраст за эти годы — от и до, по годам рождения и смерти; года рождения нет — null */
export function ageIn(p: TimePerson, w: Years): [number, number] | null {
  if (!p.born) return null
  const end = p.died ? Math.min(p.died.year, w.to) : w.to
  return [Math.max(w.from - p.born.year, 0), end - p.born.year]
}
/** Ребёнок в середине выбранных лет */
export const isChild = (p: TimePerson, w: Years): boolean => p.born !== undefined && (w.from + w.to) / 2 - p.born.year < ADULT
export const isApprox = (p: TimePerson): boolean => !p.born || p.born.basis !== 'card' || p.born.approx === true

// ---------- портрет ----------

/** Сколько лет от снимка до выбранных лет. Год не точный («1960-е», «≈ 1976–1980») — от ближнего края промежутка */
const gap = (x: Taken, w: Years) => Math.max(w.from - (x.to ?? x.year!), (x.from ?? x.year!) - w.to, 0)
const width = (x: Taken) => (x.to ?? 0) - (x.from ?? x.to ?? 0)
/** Ближайший по году снимок; far — год дальше 10 лет, нужна подпись. Взрослое фото ребёнку не годится, детское взрослому — тоже. Нет снимка с годом — null, рисуем
 *  инициалы: на снимке без года человек может быть старше на полвека */
export function portrait(p: TimePerson, w: Years): {photo: TimePhoto; far?: true} | null {
  const child = isChild(p, w)
  const [best] = (p.photos ?? []).filter(x => x.year !== undefined && (!p.born || child === x.year - p.born.year < ADULT))
    .sort((a, b) => gap(a, w) - gap(b, w) || width(a) - width(b) || a.year! - b.year!)   // при равных — тот, чей год известен точнее
  return best ? {photo: best, ...(gap(best, w) > FAR && {far: true as const})} : null
}
/** Снимок без года — только внутри карточки и с подписью; есть портрет с годом или человек ещё ребёнок — не нужен */
export const undated = (p: TimePerson, w: Years): TimePhoto | undefined =>
  (portrait(p, w) || isChild(p, w) ? undefined : p.photos?.find(x => x.year === undefined))

/** Снимок и кто на нём из этих людей; near — лет до выбранных (0 — из этих лет) */
export interface Shown { shot: TimeShot; ids: Id[]; near: number }
/** Снимки этих лет, общий снимок — один раз. Нет ни одного — до трёх ближайших, не дальше FAR лет */
export function shotsIn(people: TimePerson[], w: Years): Shown[] {
  const all = new Map<string, Shown>()
  for (const p of people) for (const shot of p.shots ?? []) {
    const old = all.get(shot.url)
    if (old) { old.ids.push(p.id); if (!shot.unsure) old.shot = shot } else all.set(shot.url, {shot, ids: [p.id], near: gap(shot, w)})
  }
  const rows = [...all.values()].sort((a, b) => a.shot.year - b.shot.year), now = rows.filter(x => x.near === 0)
  return now.length ? now : rows.filter(x => x.near <= FAR).sort((a, b) => a.near - b.near).slice(0, 3)
}

// ---------- семьи ----------

/** Семья на экране: пара или один взрослый (adults; пусто — братья и сёстры без родителей) и их дети без своей семьи */
export interface Family { key: string; adults: Id[]; pair?: TimePair; children: Id[] }

/** Женаты ли уже: год свадьбы наступил; года нет — пара, если оба взрослые (на экране — пунктир) */
export function together(pair: TimePair, w: Years, by: Map<Id, TimePerson>): boolean {
  if (pair.to !== undefined && pair.to < w.from) return false
  if (pair.year !== undefined) return pair.year <= w.to
  return [pair.a, pair.b].every(id => !isChild(by.get(id)!, w))
}

export function families(ids: Id[], file: TimeFile, by: Map<Id, TimePerson>, w: Years, parents: (id: Id) => Id[]): Family[] {
  const shown = new Set(ids), out = new Map<Id, Family>(), taken = new Set<Id>()
  const started = file.pairs.filter(x => together(x, w, by))
  for (const x of started.filter(m => shown.has(m.a) && shown.has(m.b)).sort((a, b) => (b.year ?? 0) - (a.year ?? 0))) {  // второй брак — поздний
    if (taken.has(x.a) || taken.has(x.b)) continue
    const f: Family = {key: `${x.a}|${x.b}`, adults: [x.a, x.b], pair: x, children: []}
    for (const id of f.adults) { out.set(id, f); taken.add(id) }
  }
  const married = new Set(started.filter(x => x.year !== undefined).flatMap(x => [x.a, x.b]))  // супруг не на экране
  const kids = ids.filter(id => !taken.has(id) && !married.has(id))
  // сначала — кто сам родитель на экране: его семью заводим раньше, чем раскладываем детей
  const isParent = new Set(kids.flatMap(id => parents(id)))
  const alone = (id: Id) => { const f: Family = {key: id, adults: [id], children: []}; out.set(id, f); return f }
  for (const id of ids) if (!out.has(id) && (married.has(id) || isParent.has(id))) alone(id)
  const orphans = new Map<string, Id[]>()
  for (const id of kids) {
    if (out.has(id)) continue
    const home = parents(id).map(p => out.get(p)).find(Boolean)
    if (home) home.children.push(id)
    else { const k = [...parents(id)].sort().join('|') || id; orphans.set(k, [...(orphans.get(k) ?? []), id]) }
  }
  const age = (id: Id) => by.get(id)?.born?.year ?? 9999
  const list = [...new Set(out.values())]
  for (const [k, xs] of orphans) list.push(xs.length > 1 ? {key: k, adults: [], children: xs} : {key: xs[0], adults: xs, children: []})
  for (const f of list) f.children.sort((a, b) => age(a) - age(b))
  const oldest = (f: Family) => Math.min(...[...f.adults, ...f.children].map(age))
  return list.sort((a, b) => oldest(a) - oldest(b))
}

// ---------- ветки ----------

/** Семьи одной ветки; head — человек, от которого она идёт вверх: дед или бабушка, ближе — отец, мать или тот, чей это род */
export interface Branch { head: Id; homes: {family: Family; path: Id[]; beside?: Id}[] }
/** Почему семья на экране: path — через кого она ведёт к тому, чей это род (по порядку вниз); beside — предка в семье нет, это брат или
 *  сестра предка beside. Ветки — по порядку: сначала отцовские */
export function branches(list: Family[], kin: Kinship, roots: Id[]): Branch[] {
  const down = new Map<Id, Id | null>(roots.map(r => [r, null]))
  for (const [id] of down) for (const p of kin.P[id]?.p ?? []) if (kin.P[p] && !down.has(p)) down.set(p, id)
  const path = (id: Id | null | undefined): Id[] => { const out: Id[] = []; for (let x = id; x; x = down.get(x)) out.push(x); return out }
  const out = new Map<Id, Branch>()
  for (const family of list) {
    const adult = family.adults.find(id => down.has(id)), child = family.children.find(id => down.has(id))
    const near = [...family.adults, ...family.children].flatMap(id => kin.P[id].p).find(p => down.has(p))
    const beside = adult || child ? undefined : near && down.get(near) || undefined
    const parent = adult && down.get(adult) && (family.adults.length > 1 || family.children.length > 0)
    const line = path(parent ? down.get(adult) : adult ?? child ?? beside), head = line.at(-3) ?? line[0] ?? family.adults[0] ?? family.children[0]
    if (!out.has(head)) out.set(head, {head, homes: []})
    out.get(head)!.homes.push({family, path: adult ? path(down.get(adult)) : line.slice(1), ...(beside && {beside})})
  }
  const order: Id[] = []
  const walk = (id: Id, deep: number) => { order.push(id); if (deep) for (const p of kin.P[id]?.p ?? []) walk(p, deep - 1) }
  roots.forEach(r => walk(r, 2))
  for (const b of out.values()) b.homes.sort((x, y) => y.path.length - x.path.length)  // старшие поколения — выше
  const place = (b: Branch) => { const i = order.indexOf(b.head); return i < 0 ? order.length : i }
  return [...out.values()].sort((a, b) => place(a) - place(b))
}

// ---------- что было ----------

export const overlaps = (x: {from: number; to?: number}, w: Years): boolean => x.from <= w.to && (x.to ?? x.from) >= w.from
/** Текст события на языке: чем кончился промежуток — только если он уже кончился. Перевод есть только у текста без конца */
export const eventText = (e: TimeEvent, w: Years, lang: string): string =>
  (lang !== 'ru' && e.tr?.[lang as 'pl' | 'es' | 'en']) || ((e.to ?? e.from) <= w.to && e.whole) || e.text
/** Промежуток ещё идёт: вместо даты — «с … года», чтобы не выдать его конец */
export const ongoing = (e: TimeEvent, w: Years): boolean => (e.to ?? e.from) > w.to

export interface Told { year: number; id: Id; kind: 'born' | 'died' | 'wedding' | 'event'; event?: TimeEvent; pair?: TimePair; date?: string; approx?: true }
/** Рождения, смерти и свадьбы из карточек — отдельно от рассказов; год-оценка сюда не идёт */
function milestones(ids: Set<Id>, file: TimeFile, w: Years, born: (id: Id) => boolean): Told[] {
  const inside = (y?: number) => y !== undefined && y >= w.from && y <= w.to
  const out: Told[] = []
  for (const p of file.people) {
    if (p.born?.basis === 'card' && inside(p.born.year) && born(p.id))
      out.push({year: p.born.year, id: p.id, kind: 'born', date: p.born.date, approx: p.born.approx})
    if (p.died && inside(p.died.year) && ids.has(p.id)) out.push({year: p.died.year, id: p.id, kind: 'died', date: p.died.date, approx: p.died.approx})
  }
  for (const x of file.pairs)
    if (x.basis === 'card' && inside(x.year) && (ids.has(x.a) || ids.has(x.b)))
      out.push({year: x.year!, id: ids.has(x.a) ? x.a : x.b, kind: 'wedding', pair: x, date: x.date, approx: x.approx})
  return out
}

const ORDER = {born: 0, wedding: 1, event: 2, died: 3}
const byYear = (a: Told, b: Told) => a.year - b.year || ORDER[a.kind] - ORDER[b.kind]
/** События семьи за эти годы: родились (и дети тех, кто на экране), поженились, умерли — и что ещё случилось. Одно и то же не повторяем:
 *  «родился сын» и «брак» из рассказов заменяют строки из карточек, если они есть */
export function familyEvents(ids: Iterable<Id>, file: TimeFile, w: Years, parents: (id: Id) => Id[]): Told[] {
  const set = new Set(ids), rows = milestones(set, file, w, id => set.has(id) || parents(id).some(p => set.has(p)))
  const wed = new Set(rows.flatMap(r => (r.pair ? [r.pair.a, r.pair.b] : [])))
  const births = new Set(rows.filter(r => r.kind === 'born').flatMap(r => parents(r.id).map(p => `${p} ${r.year}`)))
  const said = new Set<string>()
  for (const p of file.people) {
    if (!set.has(p.id)) continue
    for (const e of p.events ?? []) {
      if (e.from < w.from || e.from > w.to) continue
      if (e.kind === 'wedding' && wed.has(p.id)) continue
      if (e.kind === 'child' && births.has(`${p.id} ${e.from}`)) continue
      const same = `${e.from} ${e.text.toLowerCase()}`  // одна и та же строка у мужа и жены
      if (said.has(same)) continue
      said.add(same)
      rows.push({year: e.from, id: p.id, kind: 'event', event: e})
    }
  }
  return rows.sort(byYear)
}

/** Карточка человека: чем занимался, что случилось за эти годы, что было раньше. Позднего нет нигде */
export function personEvents(p: TimePerson, file: TimeFile, w: Years, parents: (id: Id) => Id[]): {work: TimeEvent[]; now: Told[]; before: TimeEvent[]} {
  const past = (p.events ?? []).filter(e => e.from < w.from)
  const jobs = past.filter(e => e.kind === 'work'), still = jobs.filter(e => overlaps(e, w))
  const work = still.length ? still : jobs.slice(-1)
  return {work, now: familyEvents([p.id], file, w, parents), before: past.filter(e => !work.includes(e))}
}
