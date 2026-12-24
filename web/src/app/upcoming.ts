// «Ближайшие даты»: кто входит в мою семью и что у неё впереди в ближайший год. Чистый расчёт, без страницы: его проверяет
// test/upcoming.test.tsx. Сами дни — data/dates.json (там только точные и не сомнительные), показ — FamilyDates.tsx.
// Считаем календарными днями («2026-12-24»), а не моментами времени: в Аргентине (UTC−3) полночь по Гринвичу — ещё вчера.
import type {DatesFile} from '../data/schema.gen'
import type {Kinship} from '../kin/graph'

/** turns — живому исполняется; born — годовщина рождения умершего предка; died — годовщина смерти; day9, day40 — после недавней смерти */
export type DateKind = 'turns' | 'born' | 'died' | 'day9' | 'day40' | 'wedding'
/** ids — один человек, у свадьбы — двое; on — день «2027-01-05»; days — через сколько дней (0 — сегодня) */
export interface FamilyDate { kind: DateKind; ids: string[]; on: string; days: number; years: number }

const DAY = 86_400_000
const num = (iso: string): number => Date.parse(`${iso}T00:00:00Z`) / DAY
const iso = (n: number): string => new Date(n * DAY).toISOString().slice(0, 10)

/** Сегодня — по часам посетителя */
export function localToday(now = new Date()): string {
  const two = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`
}

/** Тот же день в другом году; 29 февраля в обычный год — 28-е */
const inYear = (day: string, year: number): string => {
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  return `${year}${day.endsWith('-02-29') && !leap ? '-02-28' : day.slice(4)}`
}

/** Ближайшая годовщина, начиная с сегодня; сам день события (0 лет) — не годовщина */
function anniversary(day: string, today: string): {on: string; years: number} {
  const from = +day.slice(0, 4)
  for (let year = Math.max(+today.slice(0, 4), from + 1); ; year++) {
    const on = inYear(day, year)
    if (on >= today) return {on, years: year - from}
  }
}

/** Моя семья: номер → прямой ли это предок. Входят:
 *  — я, все прямые предки и потомки, и кровная родня до троюродных: общий предок не дальше прадеда, от него вниз не больше трёх шагов;
 *  — их мужья и жены, кроме бывших;
 *  — родители, деды, бабушки, братья и сёстры моего мужа или жены.
 *  doubtful — чьё родство под сомнением: таких и их супругов через них не берём (кроме меня самого). */
export function familyOf(kin: Kinship, me: string, doubtful: (id: string) => boolean = () => false): Map<string, boolean> {
  const out = new Map<string, boolean>()
  if (!kin.P[me]) return out
  const add = (id: string, direct = false) => { if (kin.P[id] && !out.has(id) && (id === me || !doubtful(id))) out.set(id, direct) }
  const spouses = (id: string) => kin.P[id].s.filter(s => kin.P[s] && !kin.divorced(id, s))
  const everyone = Object.keys(kin.P)
  add(me)
  for (const id of everyone) {
    const r = kin.blood(me, id)
    if (r && (!r.a || !r.b || (r.a <= 3 && r.b <= 3))) add(id, r.b === 0 && r.a > 0)
  }
  for (const id of [...out.keys()]) spouses(id).forEach(s => add(s))
  for (const mate of spouses(me).filter(s => out.has(s))) for (const id of everyone) {
    const r = kin.blood(mate, id)
    if (r && ((r.b === 0 && r.a <= 2) || (r.a === 1 && r.b === 1))) add(id)
  }
  return out
}

/** Даты семьи на год вперёд, ближние первыми. */
export function upcoming(file: Pick<DatesFile, 'people' | 'weddings'>, family: Map<string, boolean>, today: string): FamilyDate[] {
  const out: FamilyDate[] = [], now = num(today)
  const add = (kind: DateKind, ids: string[], on: string, years: number) => out.push({kind, ids, on, days: num(on) - now, years})
  const yearly = (kind: DateKind, ids: string[], day: string) => { const {on, years} = anniversary(day, today); add(kind, ids, on, years) }
  for (const p of file.people) {
    if (!family.has(p.id)) continue
    if (p.born && (p.living || family.get(p.id))) yearly(p.living ? 'turns' : 'born', [p.id], p.born)
    if (!p.died) continue
    yearly('died', [p.id], p.died)
    for (const [kind, n] of [['day9', 9], ['day40', 40]] as const) {  // день смерти — первый
      const on = num(p.died) + n - 1
      if (on >= now) add(kind, [p.id], iso(on), 0)
    }
  }
  for (const {a, b, date} of file.weddings) if (family.has(a) && family.has(b)) yearly('wedding', [a, b], date)
  return out.sort((x, y) => x.days - y.days)
}
