// «Кто где был»: места и переезды за выбранные годы (без страницы и карты). Записи — time.json (places, moves), правила их сбора — в шапке
// tools/scripts/site_data/whereabouts.py. Здесь: повторы одного места — одна строка; нет записи за эти годы — последнее прежнее жильё с
// пометкой (carried); нет и его — место по родне, тоже с пометкой (kin).
import type {Id, TimeFile, TimeMove, TimePerson, TimePlace, TimeSpot} from '../../data/schema.gen'
import {isChild, overlaps, type Years} from './time'

/** Годы записи; open — конец ещё впереди, и его не называем */
export interface Span { from: number; to?: number; open?: true }
export interface Was { key: string; place?: Id; name?: string; at: Id[]; spans: Span[]; kind: TimePlace['kind']; basis: string; approx?: true; unsure?: true; carried?: true; kin?: true }

export const spotKey = (s: TimeSpot): string => s.place ?? `«${s.name}»`
const end = (s: {from: number; to?: number}) => s.to ?? s.from
const cut = (s: {from: number; to?: number}, w: Years): Span => ({from: s.from, ...(end(s) > w.to ? {open: true as const} : end(s) > s.from && {to: s.to!})})

function join(rows: TimePlace[], w: Years): Span[] {
  const out: {from: number; to?: number}[] = []
  for (const r of [...rows].sort((a, b) => a.from - b.from)) {
    const last = out.at(-1)
    if (last && r.from <= end(last)) last.to = Math.max(end(last), end(r))
    else out.push({from: r.from, to: r.to})
  }
  return out.map(s => cut(s, w))
}

const RANK = {home: 0, was: 1, temp: 2}
type Inside = (place: Id, up: Id) => boolean
/** Место внутри страны или области. Деревня, записанная внутри города, — своё место, город она не заменяет */
export const insideOf = (places: Map<Id, {parent?: Id; type?: string}>): Inside => (id, up) => {
  if (!['country', 'region'].includes(places.get(up)?.type ?? '')) return false
  for (let x = places.get(id)?.parent, n = 0; x && n < 9; x = places.get(x)?.parent, n++) if (x === up) return true
  return false
}
/** Где человек был за эти годы. inside — страна не нужна, если известен город в ней */
export function whereabouts(p: TimePerson, w: Years, inside: Inside = () => false): Was[] {
  const all = p.places ?? [], groups = new Map<string, TimePlace[]>()
  for (const r of all) if (overlaps(r, w)) groups.set(spotKey(r), [...(groups.get(spotKey(r)) ?? []), r])
  for (const k of [...groups.keys()]) if ([...groups.keys()].some(id => inside(id, k))) groups.delete(k)
  const make = (key: string, rows: TimePlace[]): Was => {
    const sure = rows.filter(r => !r.unsure), use = sure.length ? sure : rows
    const [best] = [...use].sort((a, b) => RANK[a.kind] - RANK[b.kind] || Number(a.approx ?? 0) - Number(b.approx ?? 0) || end(b) - b.from - end(a) + a.from)
    return {key, place: best.place, name: best.name, at: [...new Set(use.flatMap(r => r.at ?? []))], spans: join(use, w), kind: best.kind, basis: best.basis,
      ...(use.every(r => r.approx) && {approx: true as const}), ...(!sure.length && {unsure: true as const})}
  }
  const out = [...groups].map(([k, rows]) => make(k, rows))
  if (out.some(x => x.kind !== 'temp')) return out
  const last = all.filter(r => r.kind === 'home' && end(r) < w.from).sort((a, b) => end(b) - end(a) || b.from - a.from)[0]
  if (last && !out.some(x => x.key === spotKey(last)))
    out.unshift({...make(spotKey(last), [last]), spans: [{from: end(last)}], carried: true})
  return out
}

const FAR = 60  // запись родни дальше от этих лет ни о чём не говорит
/** Своей записи за эти годы и раньше нет: ближайшее по годам жильё — его самого позже, супруга или детей, у ребёнка — родителей; нет и там —
 *  дедов и внуков. Место рождения супруга не в счёт: до свадьбы он жил у своих. Года родни на странице не называем — он может быть поздним */
export function kinHome(p: TimePerson, w: Years, by: Map<Id, TimePerson>, near: (id: Id) => Near | undefined): Was[] {
  const at = (ids: Id[], mate = false) => ids.flatMap(id => (by.get(id)?.places ?? []).filter(r => r.kind === 'home' && r.place && !(mate && r.basis === 'ev_birth')))
  const me = near(p.id), up = me?.p ?? [], kids = me?.c ?? [], own = [...at([p.id]), ...at(me?.s ?? [], true), ...at(kids)]
  const rings = [...(isChild(p, w) ? [at(up), own] : [own, at(up)]), at([...kids.flatMap(id => near(id)?.c ?? []), ...up.flatMap(id => near(id)?.p ?? [])])]
  const gap = (r: TimePlace) => Math.max(r.from - w.to, w.from - end(r), 0)
  for (const ring of rings) {
    const [best] = ring.filter(r => gap(r) <= FAR).sort((a, b) => gap(a) - gap(b))
    if (best) return [{key: spotKey(best), place: best.place, at: [], spans: [], kind: 'home', basis: 'kin', unsure: true, kin: true}]
  }
  return []
}
export interface Near { p: Id[]; s: Id[]; c: Id[] }

export interface Here { id: Id; was: Was }
export interface PlaceGroup { key: string; place?: Id; name?: string; people: Here[] }
/** Места и кто в каждом был; сверху — где людей больше. unknown — о ком записи нет ни у него, ни у родни */
export function byPlace(people: TimePerson[], w: Years, where: (p: TimePerson, w: Years) => Was[] = whereabouts): {places: PlaceGroup[]; unknown: Id[]} {
  const out = new Map<string, PlaceGroup>(), unknown: Id[] = []
  for (const p of people) {
    const rows = where(p, w)
    if (!rows.length) unknown.push(p.id)
    for (const was of rows) {
      if (!out.has(was.key)) out.set(was.key, {key: was.key, place: was.place, name: was.name, people: []})
      out.get(was.key)!.people.push({id: p.id, was})
    }
  }
  return {places: [...out.values()].sort((a, b) => b.people.length - a.people.length), unknown}
}

export interface Trip { key: string; a: TimeSpot; b: TimeSpot; kind?: TimeMove['kind']; when: Span; approx?: true; unsure?: true; people: Id[] }
/** Переезды за эти годы; ехали вместе (те же места и год) — одной строкой. Вид пути у двоих записан по-разному — не называем никакой */
export function trips(people: TimePerson[], w: Years): Trip[] {
  const out = new Map<string, Trip>()
  for (const p of people) for (const m of p.moves ?? []) {
    if (!overlaps(m, w)) continue
    const key = [spotKey(m.a), spotKey(m.b), m.from, m.to].join('|'), old = out.get(key)
    if (!old) out.set(key, {key, a: m.a, b: m.b, kind: m.kind, when: cut(m, w), approx: m.approx, unsure: m.unsure, people: [p.id]})
    else {
      if (!old.people.includes(p.id)) old.people.push(p.id)
      if (old.kind !== m.kind) delete old.kind
      if (!m.approx) delete old.approx
      if (!m.unsure) delete old.unsure
    }
  }
  return [...out.values()].sort((a, b) => a.when.from - b.when.from)
}

/** Чьё было место за эти годы — номера в file.states, по порядку */
export function statesIn(file: TimeFile, place: Id, w: Years): number[] {
  const all = file.eras[place] ?? []
  return all.filter(([y], i) => y <= w.to && (y >= w.from || (all[i + 1]?.[0] ?? Infinity) > w.from)).map(([, n]) => n)
}
