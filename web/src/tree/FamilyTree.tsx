// Схема дерева. Рисует библиотека family-chart (на d3); этот компонент создаёт её один раз и передаёт ей изменения:
// кто в центре, сколько поколений, от кого считать родство и какой путь подсветить.
import {select, zoomIdentity, zoomTransform, type ZoomBehavior, type ZoomTransform} from 'd3'
import {createChart, type Chart, type TreeDatum} from 'family-chart'
import {useEffect, useRef} from 'react'
import type {TreePerson} from '../data'
import {Icon} from '../components/Icon'
import {t} from '../i18n'
import {backOnScreen, MAX_SCALE, minScale, rebuild, type Size} from './camera'
import {cardHtml} from './card'
import {colorLinks, highlightPath, roundLinks} from './links'
import {birthOrder} from './order'
import {pathEdges} from './path'

const ALL = 99  // «все поколения»
// карточки переезжают коротко и плавно (раньше 0,7 с — тянулось); линии на это время прячутся и проявляются, когда
// карточки уже на месте: иначе новые линии видны раньше карточек, к которым они ведут
const ANIM = 350, LINKS_IN = 180
type Zoomable = Element & {__zoomObj: ZoomBehavior<Element, unknown>}  // масштаб висит на svg или его родителе

export interface TreeView {
  mainId: string; ancestry: number; progeny: number
  /** от кого считаем родство и путь к человеку в центре (пусто — не подсвечиваем) */
  from: string | null; fromIsMe: boolean; path: string[]
}

export function FamilyTree({people, view, onCardClick}: {people: TreePerson[]; view: TreeView; onCardClick: (id: string) => void}) {
  const box = useRef<HTMLDivElement>(null)
  const chart = useRef<Chart | null>(null)
  const card = useRef<HtmlCard | null>(null)
  const mobNow = useRef(false)  // в каком размере схема построена сейчас: телефон или компьютер
  const prev = useRef<TreeView | null>(null)
  const screen = useRef<Size>({w: 0, h: 0})  // размер схемы, под который стоит камера; 0 — страница была скрыта
  const aim = useRef<ZoomTransform | null>(null)  // куда камера ещё едет; стоит на месте — null
  const moving = useRef(false)  // эта перестройка двигает карточки (другой человек в центре, другие поколения, размер)
  // библиотека вызывает наши функции позже, сама — берём из ref самые свежие значения, а не те, что были при создании
  const live = useRef({view, onCardClick})
  live.current = {view, onCardClick}

  useEffect(() => {
    const c = chart.current ?? (chart.current = create())
    const p = prev.current
    prev.current = view
    c.setAncestryDepth(view.ancestry || ALL).setProgenyDepth(view.progeny || ALL)
    if (!p) {  // первая отрисовка: сразу всё, без «вырастания» по поколениям, и приблизить к человеку в центре
      c.setTransitionTime(0); c.updateMainId(view.mainId); rebuild(c, box.current!, {initial: true}); c.setTransitionTime(ANIM)
      focusMain(0)
      return
    }
    const move = p.mainId !== view.mainId || p.ancestry !== view.ancestry || p.progeny !== view.progeny
    if (p.mainId !== view.mainId) c.updateMainId(view.mainId)
    moving.current = move
    rebuild(c, box.current!, {tree_position: 'inherit'})
    if (move) focusMain()
  }, [view.mainId, view.ancestry, view.progeny, view.from, view.path.join('|')])

  // Размер схемы поменялся (окно, поворот телефона, панель заметок). Перешли границу «телефон» — шаг между карточками
  // пересчитать, иначе крупные карточки компьютера стоят с телефонным шагом и наезжают друг на друга (и наоборот); место у
  // карточек новое — снова к человеку в центре. Туда же — если схема строилась скрытой: размер был нулевой, и дерево вставало
  // в угол, — и если камера ещё ехала к человеку. Иначе — что было посередине, посередине и остаётся. Срабатывает и сразу после запуска.
  useEffect(() => {
    const check = () => {
      const c = chart.current, was = screen.current, now = sizeOf(box.current!)
      if (!c || !card.current || !now.w || !now.h) return
      const mob = matchMedia(MOB_Q).matches, relaid = mob !== mobNow.current
      if (relaid) {
        sizeFor(c, card.current, mob); mobNow.current = mob
        moving.current = true
        rebuild(c, box.current!, {tree_position: 'inherit'})
      }
      if (relaid || !was.w || !was.h || aim.current) return focusMain(relaid ? ANIM : 0)
      if (was.w === now.w && was.h === now.h) return
      screen.current = now
      limit()
      const z = zoomEl(c), v = zoomTransform(z)
      setCamera(zoomIdentity.translate(v.x + (now.w - was.w) / 2, v.y + (now.h - was.h) / 2).scale(v.k), 0)
    }
    const ro = new ResizeObserver(check)  // следим за самой схемой: срабатывает и при первом показе
    ro.observe(box.current!)
    return () => ro.disconnect()
  }, [])

  function create(): Chart {
    const c = createChart(box.current!, people).setTransitionTime(ANIM).setShowSiblingsOfMain(true)
      .setSortChildrenFunction(birthOrder(people))
    card.current = c.setCardHtml()
    mobNow.current = matchMedia(MOB_Q).matches
    sizeFor(c, card.current, mobNow.current)
    card.current
      .setCardInnerHtmlCreator((d: TreeDatum) => {
        const v = live.current.view
        return cardHtml(d, {mainId: v.mainId, from: v.from, fromIsMe: v.fromIsMe, onPath: new Set(v.path)})
      })
      .setOnCardClick((_e: MouseEvent, d: TreeDatum) => live.current.onCardClick(d.data.id))
    c.setAfterUpdate(after)
    // отдалили — остаются только имя и фамилия, крупно: мелкие подробности всё равно не читаются
    const z = zoomEl(c)
    const lod = (k: number) => { box.current!.classList.toggle('far', k < .62); box.current!.classList.toggle('very-far', k < .38) }
    z.__zoomObj.on('zoom.lod', e => lod(e.transform.k))
    lod(zoomTransform(z).k)
    // утащили дерево за край или увеличили пустое место — подвинуть обратно до ближайшей карточки, когда отпустили.
    // Без sourceEvent — наше собственное движение камеры, его не трогаем
    z.__zoomObj.on('end.keep', e => {
      if (!e.sourceEvent) return
      const lines = select(c.svg).selectAll<SVGPathElement, {d: [number, number][]}>('path.link').data().map(l => l.d)
      const v = e.transform, by = backOnScreen(v, c.store.getTree()!.data, lines, cardSize(mobNow.current), sizeOf(box.current!))
      if (by) setCamera(zoomIdentity.translate(v.x + by[0], v.y + by[1]).scale(v.k), ANIM)
    })
    return c
  }
  function after() {
    const c = chart.current!
    roundLinks(c.svg, 0)  // скруглённые углы вместо размытых кривых библиотеки — сразу на новых местах, пока спрятаны
    colorLinks(c.svg)
    highlightPath(c.svg, pathEdges(live.current.view.path))
    const links = select(c.svg).select<SVGGElement>('.links_view').interrupt('show')
    if (moving.current) links.style('opacity', 0).transition('show').delay(ANIM).duration(LINKS_IN).style('opacity', 1)
    else links.style('opacity', 1)
    moving.current = false
  }
  function setCamera(to: ZoomTransform, ms: number) {
    const z = zoomEl(chart.current!), el = select<Element, unknown>(z)
    aim.current = ms ? to : null
    if (!ms) { el.call(z.__zoomObj.transform, to); return }  // сразу, а не «за 0 мс»: переход d3 начался бы только в следующем кадре
    el.transition().duration(ms).on('end interrupt cancel', () => { if (aim.current === to) aim.current = null }).call(z.__zoomObj.transform, to)
  }
  // пределы масштаба — по дереву, которое сейчас на экране: библиотека их не ставит, и дерево сжималось в невидимую точку
  function limit() {
    const c = chart.current!
    zoomEl(c).__zoomObj.scaleExtent([minScale(c.store.getTree()!.data, cardSize(mobNow.current), screen.current), MAX_SCALE])
  }
  // человек в центре — не строго посередине, а по высоте пропорционально предкам и потомкам:
  // у кого много предков и мало потомков — ниже, чтобы предкам хватило места сверху
  function focusMain(ms = ANIM) {
    const c = chart.current!, data = c.store.getTree()!.data, d = c.store.getTreeMainDatum()
    const ys = data.map(x => x.y), minY = Math.min(...ys), maxY = Math.max(...ys)
    const frac = maxY > minY ? (d.y - minY) / (maxY - minY) : .5
    const {w, h} = screen.current = sizeOf(box.current!), k = .9
    limit()
    setCamera(zoomIdentity.translate(w / 2 - d.x * k, h * (.12 + .76 * frac) - d.y * k).scale(k), ms)
  }

  // кнопка не только двигает камеру, но и рисует схему заново — выручит, что бы с ней ни случилось
  const back = () => { rebuild(chart.current!, box.current!, {tree_position: 'inherit'}); focusMain() }

  return <div className="tree-screen">
    <div id="FamilyChart" className="f3" ref={box} />
    <button type="button" className="tree-back" onClick={back}><Icon name="center" />{t('tree_back')}</button>
  </div>
}

// телефон: карточки теснее (размеры — те же, что в стилях для телефона, _tree.scss); шаг 94 при ширине 84 — между
// карточками 10 px (2 px слипаются); по вертикали — место под линии
const MOB_Q = '(max-width:700px)'
type HtmlCard = ReturnType<Chart['setCardHtml']>
const cardSize = (mob: boolean): Size => mob ? {w: 84, h: 106} : {w: 132, h: 168}
function sizeFor(c: Chart, card: HtmlCard, mob: boolean) {
  const {w, h} = cardSize(mob)
  c.setCardXSpacing(mob ? 94 : 158).setCardYSpacing(mob ? 124 : 196)
  card.setCardDim({w, h, text_x: 0, text_y: 0, img_w: 0, img_h: 0, img_x: 0, img_y: 0})
}

const sizeOf = (el: Element): Size => ({w: el.clientWidth, h: el.clientHeight})  // без масштаба страницы, скрыт — нули
const zoomEl = (c: Chart) => ((c.svg as unknown as Zoomable).__zoomObj ? c.svg : c.svg.parentNode) as unknown as Zoomable
