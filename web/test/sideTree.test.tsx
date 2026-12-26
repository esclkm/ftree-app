// @vitest-environment happy-dom
// Дерево сбоку на странице человека — во всю высоту колонки. Раскладки в happy-dom нет, поэтому проверяем цепочку: колонка с
// заданной высотой, а каждый слой от неё до схемы тянется дальше. Новая обёртка без высоты сжимала схему в полоску (26.12.2026).
import {renderToStaticMarkup} from 'react-dom/server'
import {compile} from 'sass'
import {afterEach, describe, expect, inject, it} from 'vitest'
import {provide} from '../src/data'
import {FamilyTree} from '../src/tree/FamilyTree'

const css = compile('src/styles/_tree.scss').css + compile('src/app/charts/charts.scss').css
const view = {mainId: 'a', ancestry: 2, progeny: 2, from: null, fromIsMe: true, path: []}
afterEach(() => { document.head.innerHTML = document.body.innerHTML = '' })

function draw(width: number) {
  (window as unknown as {happyDOM: {setViewport: (v: object) => void}}).happyDOM.setViewport({width, height: 900})
  provide({dict: inject('sampleUi').i18n, icons: inject('sampleUi').icons})
  document.head.innerHTML = `<style>${css}</style>`
  document.body.innerHTML = `<aside class="side-tree card"><div class="st-head"></div>${renderToStaticMarkup(<FamilyTree people={[]} view={view} onCardClick={() => {}} />)}</aside>`
  return document.querySelector('.side-tree')!
}

describe('дерево сбоку', () => {
  it.each([1400, 2000])('%i точек: каждый слой от колонки до схемы тянется во всю высоту', width => {
    const column = draw(width)
    expect(getComputedStyle(column).height).not.toBe('auto')
    let x: Element = document.querySelector('#FamilyChart')!
    expect(x).toBeTruthy()
    for (; x !== column; x = x.parentElement!) {
      const s = getComputedStyle(x), parent = getComputedStyle(x.parentElement!)
      const grows = parent.display === 'flex' && parent.flexDirection === 'column' && Number(s.flexGrow) > 0
      expect(grows || s.height === '100%', `${x.id || x.className}: высота ${s.height}, растёт ${s.flexGrow}`).toBe(true)
    }
  })
  it('уже 1400 точек — дерева сбоку нет', () => { expect(getComputedStyle(draw(1300)).display).toBe('none') })
})
