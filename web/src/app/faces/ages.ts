// «Лица в одном возрасте»: расчёт без страницы — чью родню показать, в каком возрасте есть что сравнивать, какой снимок ближе, как вырезать
// лицо. Возраст на каждом снимке — промежуток «от — до» — уже посчитан при выгрузке (time_machine.py, _age). Проверяют тесты (test/sameAge.test.tsx).
import type {Id, TimePhoto} from '../../data/schema.gen'
import type {Blood, Kinship} from '../../kin/graph'

/** Снимок подходит, если на нём человек старше или младше выбранного возраста не больше чем на столько лет */
export const PAD = 5
/** Сколько лет на снимке, от и до; точный возраст — оба числа одинаковы */
export type Ages = readonly number[]

/** Сколько лет от снимка до выбранного возраста. У промежутка («1960-е» — от 16 до 25 лет) считаем от середины */
export const away = ([from, to]: Ages, age: number): number => Math.abs((from + to) / 2 - age)
const fits = (rows: readonly Ages[], age: number) => rows.some(a => away(a, age) <= PAD)

// ---------- родня ----------

export type Group = 'parents' | 'siblings' | 'children' | 'grandparents' | 'grandchildren' | 'aunts' | 'nephews' | 'cousins' | 'far'
/** По порядку близости: a — шагов вверх до общего предка, b — вниз до человека */
const GROUPS: [Group, a: number, b: number][] = [['parents', 1, 0], ['siblings', 1, 1], ['children', 0, 1], ['grandparents', 2, 0], ['grandchildren', 0, 2],
  ['aunts', 2, 1], ['nephews', 1, 2], ['cousins', 2, 2]]
/** Дальше — прадеды, правнуки и родня до троюродных: те же границы, что у «Ближайших дат» (upcoming.ts) */
const close = ({a, b}: Blood) => !a || !b || (a <= 3 && b <= 3)

export interface Relative { id: Id; group: Group }
/** Кровная родня из people, ближние первыми. Мужа, жены и их родни здесь нет: ищем семейное сходство; doubtful — чьё родство под сомнением */
export function relatives(kin: Kinship, me: Id, people: Iterable<Id>, doubtful: (id: Id) => boolean = () => false): Relative[] {
  if (!kin.P[me]) return []
  const rows: (Relative & {place: number; steps: number})[] = []
  for (const id of people) {
    const r = id !== me && kin.P[id] && !doubtful(id) ? kin.blood(me, id) : null
    if (!r || !close(r)) continue
    const i = GROUPS.findIndex(([, a, b]) => a === r.a && b === r.b)
    rows.push({id, group: GROUPS[i]?.[0] ?? 'far', place: i < 0 ? GROUPS.length : i, steps: r.a + r.b})
  }
  return rows.sort((x, y) => x.place - y.place || x.steps - y.steps).map(({id, group}) => ({id, group}))
}

// ---------- возраст ----------

export interface Choice { ages: number[]; start: number }
/** ages — возрасты, где рядом есть хотя бы два лица; start — возраст самого человека, где родни больше всего (поровну — где он старше).
 *  Ни на одном снимке человека рядом с ним никого нет — null: сравнить не с кем */
export function choices(own: readonly Ages[], kin: readonly (readonly Ages[])[]): Choice | null {
  const ages: number[] = [], top = Math.max(-1, ...[own, ...kin].flat().map(a => a[1])) + PAD
  const count = (age: number) => kin.filter(rows => fits(rows, age)).length
  for (let age = 0; age <= top; age++) if (count(age) + (fits(own, age) ? 1 : 0) > 1) ages.push(age)
  const mine = own.map(([from, to]) => Math.round((from + to) / 2)).filter(age => count(age) > 0).sort((a, b) => count(b) - count(a) || b - a)
  return mine.length ? {ages, start: mine[0]} : null
}

export type AgedPhoto = TimePhoto & {age: [number, number]}
/** Снимки человека в этом возрасте: сначала точные, потом с примерным годом, потом те, чей год оценила программа. Среди них ближайший первым,
 *  поровну — тот, где промежуток у́же */
export function photosAt(photos: readonly TimePhoto[] | undefined, age: number): AgedPhoto[] {
  const width = (x: AgedPhoto) => x.age[1] - x.age[0], rough = (x: AgedPhoto) => (x.guess ? 2 : Number(!!x.approx || width(x) > 0))
  return (photos ?? []).filter((x): x is AgedPhoto => x.age !== undefined && away(x.age, age) <= PAD)
    .sort((a, b) => rough(a) - rough(b) || away(a.age, age) - away(b.age, age) || width(a) - width(b))
}

// ---------- вырезка ----------

/** Во сколько раз вырезка больше лица: голова, плечи и немного фона. Столько же берёт avatar.py для кружка у имени */
const ROOM = 2.2
const inside = (v: number, max: number) => Math.min(Math.max(v, 0), max)
/** Квадрат вокруг лица, в точках снимка w×h: {x, y, side}. За край не выходит: лицо у края — квадрат сдвинут, снимок мал — квадрат меньше */
export function cropBox(box: readonly number[], w: number, h: number): {x: number; y: number; side: number} {
  const [x0, y0, x1, y1] = [box[0] * w, box[1] * h, box[2] * w, box[3] * h]
  const side = Math.min(Math.max(x1 - x0, y1 - y0) * ROOM, w, h)
  return {x: inside((x0 + x1) / 2 - side / 2, w - side), y: inside(y0 + (y1 - y0) * .6 - side / 2, h - side), side}
}
