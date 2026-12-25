// Дерево не пропадает с экрана: пределы масштаба, возврат к ближайшей карточке, быстрые нажатия (tree/camera.ts)
import {select, zoom} from 'd3'
import type {Chart} from 'family-chart'
import {describe, expect, it} from 'vitest'
import {backOnScreen, MAX_SCALE, minScale, rebuild} from '../src/tree/camera'

const card = {w: 132, h: 168}, screen = {w: 1280, h: 650}
const row = (n: number, y = 0) => Array.from({length: n}, (_, i) => ({x: i * 158, y}))

describe('насколько можно уменьшить', () => {
  it('большое дерево помещается целиком и не мельче: в ширину занимает 90 % экрана', () => {
    const cards = [...row(60), ...row(3, 196)], k = minScale(cards, card, screen)
    expect((59 * 158 + card.w) * k).toBeCloseTo(screen.w * .9)
  })
  it('высокое — по высоте', () => {
    const k = minScale(Array.from({length: 12}, (_, i) => ({x: 0, y: i * 196})), card, screen)
    expect((11 * 196 + card.h) * k).toBeCloseTo(screen.h * .9)
  })
  it('из нескольких карточек — всё равно можно отдалить до половины; пусто или экрана нет — тоже число', () => {
    expect(minScale(row(3), card, screen)).toBe(.5)
    expect(minScale([], card, screen)).toBe(.5)
    expect(minScale(row(60), card, {w: 0, h: 0})).toBe(.5)
  })
  it('с этими пределами d3 не сжимает дерево в точку и не раздувает', () => {
    const z = zoom().extent([[0, 0], [screen.w, screen.h]]).scaleExtent([minScale(row(60), card, screen), MAX_SCALE])
    const node = {} as Element & {__zoom: {k: number}}
    for (let i = 0; i < 200; i++) z.scaleBy(select<Element, unknown>(node), .87)
    expect(node.__zoom.k).toBeGreaterThan(.1)
    for (let i = 0; i < 200; i++) z.scaleBy(select<Element, unknown>(node), 1.15)
    expect(node.__zoom.k).toBe(3)
  })
})

describe('дерево утащили за край', () => {
  const back = (x: number, y: number, k = 1, lines: [number, number][][] = []) => backOnScreen({x, y, k}, row(3), lines, card, screen)
  it('карточка видна — не трогаем', () => { expect(back(600, 300)).toBeNull(); expect(back(-200, 300)).toBeNull() })
  it('ушло вправо, влево, вверх, вниз — вернётся ближайшая карточка целиком, и только настолько, насколько нужно', () => {
    expect(back(5000, 300)).toEqual([1280 - 40 - 66 - 5000, 0])
    expect(back(-5000, 300)).toEqual([40 + 66 + 5000 - 316, 0])
    expect(back(600, -4000)).toEqual([0, 40 + 84 + 4000])
    expect(back(600, 4000)).toEqual([0, 650 - 40 - 84 - 4000])
  })
  it('после возврата она и правда видна — при любом масштабе', () => {
    for (const k of [.1, .5, 1, 3, 9]) {
      const by = back(9000, -7000, k)!
      expect(back(9000 + by[0], -7000 + by[1], k), `масштаб ${k}`).toBeNull()
    }
  })
  it('карточек не видно, но идём вдоль линии к родителям — не трогаем', () => {
    const line: [number, number][] = [[0, -84], [0, -98], [4000, -98], [4000, -112]]
    expect(back(-2000, 300, 1, [line])).toBeNull()
    expect(back(-2000, 900, 1, [line])).not.toBeNull()
  })
})

it('быстро нажали туда и обратно: карточка и линия, которые успели вернуться, не удаляются', async () => {
  // настоящие переходы d3 на простых объектах: страницы в тестах нет
  const gone: string[] = [], calls: object[] = [], nodes: Record<string, object[]> = {'.card_cont': [{}], 'path.link': [{}]}
  const root = {querySelectorAll: (q: string) => nodes[q]} as unknown as Element
  const leave = (q: string, name?: string) =>
    select(nodes[q][0] as Element).transition(name).duration(30).on('end', () => gone.push(name ?? 'карточка'))
  leave('.card_cont'); leave('path.link', 'path'); leave('path.link', 'op')
  await new Promise(r => setTimeout(r, 15))
  rebuild({updateTree: (p: object) => { calls.push(p) }} as unknown as Chart, root, {tree_position: 'inherit'})
  await new Promise(r => setTimeout(r, 80))
  expect(gone).toEqual([])
  expect(calls).toEqual([{tree_position: 'inherit'}])
})
