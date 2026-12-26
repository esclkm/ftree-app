// Кружки и стрелки карты «Кто где был» при данном масштабе (без Leaflet — проверяют тесты). Места, чьи кружки налезли бы друг на друга, —
// один кружок с общим числом людей; стрелки идут от кружка к кружку, а путь внутри кружка остаётся знаком на нём и строкой в списке.
import type {Id} from '../../data/schema.gen'

type At = [lat: number, lng: number]
export interface Dot { id: Id; at: At; name: string; people: Id[]; guess: boolean; on: boolean }
export interface Arrow { key: string; a: Id; b: Id; temp: boolean; label: string; on: boolean }
export interface Circle { key: Id; at: At; dots: Dot[]; count: number; guess: boolean; on: boolean; inner: string[] }
export interface Line { key: string; a: At; b: At; temp: boolean; labels: string[]; on: boolean }

/** Ближе стольких точек экрана кружки сливаются: между краями остаётся место для стрелки */
export const APART = 54

export function gather(dots: Dot[], arrows: Arrow[], pixel: (at: At) => {x: number; y: number}): {circles: Circle[]; lines: Line[]} {
  const spots: (Circle & {x: number; y: number})[] = [], home = new Map<Id, Circle>()
  // сначала самые людные: кружок стоит на настоящем месте, а не между местами
  for (const d of [...dots].sort((a, b) => b.people.length - a.people.length)) {
    const p = pixel(d.at), far = (c: {x: number; y: number}) => Math.hypot(c.x - p.x, c.y - p.y)
    let c = spots.filter(s => far(s) < APART).sort((a, b) => far(a) - far(b))[0]
    if (!c) spots.push(c = {key: d.id, at: d.at, ...p, dots: [], count: 0, guess: true, on: false, inner: []})
    c.dots.push(d)
    home.set(d.id, c)
  }
  for (const c of spots) {  // человек, который был в двух местах кружка, — один человек
    c.count = new Set(c.dots.flatMap(d => d.people)).size
    c.guess = c.dots.every(d => d.guess)
    c.on = c.dots.some(d => d.on)
  }
  const lines = new Map<string, Line>()
  for (const x of arrows) {
    const a = home.get(x.a), b = home.get(x.b)
    if (!a || !b) continue
    if (a === b) { a.inner.push(x.label); continue }
    const key = `${a.key}|${b.key}`, old = lines.get(key)
    if (!old) lines.set(key, {key, a: a.at, b: b.at, temp: x.temp, labels: [x.label], on: x.on})
    else {
      old.temp = x.on === old.on ? old.temp && x.temp : x.on ? x.temp : old.temp  // путь выбранного человека важнее
      old.on ||= x.on
      if (!old.labels.includes(x.label)) old.labels.push(x.label)
    }
  }
  return {circles: spots.map(({x: _x, y: _y, ...c}) => c), lines: [...lines.values()].sort((a, b) => Number(a.on) - Number(b.on))}
}
