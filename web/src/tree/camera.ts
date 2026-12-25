// «Камера» дерева: насколько его можно уменьшить и увеличить, осталось ли что-нибудь от него на экране и как без потерь
// перестроить схему. Всё, из-за чего дерево раньше пропадало с экрана (25.12.2026), — здесь и в FamilyTree.tsx.
import {select} from 'd3'
import type {Chart} from 'family-chart'

export interface Size { w: number; h: number }
type Pt = {x: number; y: number}
type View = {x: number; y: number; k: number}  // сдвиг и масштаб, как у d3: точка дерева p видна на экране в p·k + сдвиг

export const MAX_SCALE = 3     // карточка компьютера — около 400 px в ширину: дальше увеличивать нечего
const SMALL_TREE = .5          // дерево из нескольких карточек и так видно целиком, но немного отдалить его можно
const EDGE = 40                // px от края экрана: выглядывающая на пару точек карточка — ещё не «дерево на экране»

/** Самый мелкий масштаб — тот, при котором дерево как раз целиком помещается на экран (с полями 5 %). Предел считается по
 *  дереву, а не взят числом: у одного человека 3 карточки, у другого ряд предков в сотню карточек. */
export function minScale(cards: Pt[], card: Size, screen: Size): number {
  if (!cards.length || !screen.w || !screen.h) return SMALL_TREE
  const side = (v: number[], own: number) => Math.max(...v) - Math.min(...v) + own
  const fit = Math.min(screen.w / side(cards.map(c => c.x), card.w), screen.h / side(cards.map(c => c.y), card.h))
  return Math.min(SMALL_TREE, fit * .9)
}

/** Видна хоть одна карточка или линия — null. Пусто — на сколько px сдвинуть дерево, чтобы показалась ближайшая карточка.
 *  Линия считается: вдоль длинной линии к родителям ведут пальцем, и дерево не должно вырываться. */
export function backOnScreen(v: View, cards: Pt[], lines: [number, number][][], card: Size, screen: Size): [number, number] | null {
  if (!cards.length || !screen.w || !screen.h) return null
  const edge = Math.min(EDGE, screen.w / 4, screen.h / 4)
  const x0 = edge, x1 = screen.w - edge, y0 = edge, y1 = screen.h - edge
  const at = (p: Pt) => ({x: p.x * v.k + v.x, y: p.y * v.k + v.y})
  const meets = (a: Pt, b: Pt) => Math.max(a.x, b.x) >= x0 && Math.min(a.x, b.x) <= x1 && Math.max(a.y, b.y) >= y0 && Math.min(a.y, b.y) <= y1
  const w = card.w * v.k / 2, h = card.h * v.k / 2
  const centres = cards.map(at)
  if (centres.some(c => meets({x: c.x - w, y: c.y - h}, {x: c.x + w, y: c.y + h}))) return null
  if (lines.some(l => l.some((p, i) => i > 0 && meets(at({x: l[i - 1][0], y: l[i - 1][1]}), at({x: p[0], y: p[1]}))))) return null
  // сдвиг по одной оси, чтобы карточка вошла целиком; не помещается — её серединой в середину экрана
  const shift = (c: number, half: number, lo: number, hi: number) =>
    2 * half > hi - lo ? (lo + hi) / 2 - c : c - half < lo ? lo + half - c : c + half > hi ? hi - half - c : 0
  const moves = centres.map((c): [number, number] => [shift(c.x, w, x0, x1), shift(c.y, h, y0, y1)])
  return moves.reduce((a, b) => Math.hypot(...b) < Math.hypot(...a) ? b : a)
}

/** Перестроить схему. Сначала остановить всё, что ещё едет: уходящую карточку библиотека удаляет в конце её движения, и если
 *  человек успел вернуться (быстрые нажатия), она брала ту же карточку снова, а старое удаление всё равно срабатывало —
 *  карточки пропадали насовсем, оставались одни линии. У линий то же: 'path' — форма и удаление, 'op' — исчезание. */
export function rebuild(c: Chart, root: Element, props: {initial?: boolean; tree_position?: 'inherit'}): void {
  select(root).selectAll('.card_cont').interrupt()
  select(root).selectAll('path.link').interrupt('path').interrupt('op')
  c.updateTree(props)
}
