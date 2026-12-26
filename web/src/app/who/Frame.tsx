// Слой поверх снимка, пока отмечают человека: нажал и протянул — рамка своего размера; готовую тянут за углы и стороны или двигают целиком.
// Щелчок ставит рамку обычного размера, а готовую переносит. Мышь и палец — одни и те же события; страница под пальцем не едет (who.scss).
// С клавиатуры: стрелки двигают, со Shift — меняют размер, Enter — готово, Esc — отмена.
import {type KeyboardEvent, type PointerEvent, useEffect, useRef} from 'react'
import {useT} from '../i18n'
import type {WhoPhoto} from './answers'
import {type Box, boxAt, type Grip, HANDLES, pull, span} from './box'

const TAP = 8, LEAST = 24, HAND = 72  // точек экрана: ближе — щелчок, а не протяжка; наименьшая рамка; рамка по щелчку — не меньше
const STEP = 0.02
const pct = (v: number) => `${v * 100}%`

interface Drag {id: number; grip?: Grip; from: number[]; was: Box | null; moved: boolean}

export function Frame({p, box, onBox, onDone, onCancel}: {p: WhoPhoto; box: Box | null; onBox: (b: Box | null) => void; onDone: () => void; onCancel: () => void}) {
  const t = useT(), layer = useRef<HTMLDivElement>(null), drag = useRef<Drag | null>(null)
  useEffect(() => { layer.current?.focus({preventScroll: true}) }, [])
  const at = (e: PointerEvent) => {
    const r = layer.current!.getBoundingClientRect()
    return {xy: [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height], w: r.width, h: r.height, min: [Math.min(0.5, LEAST / r.width), Math.min(0.5, LEAST / r.height)]}
  }
  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (drag.current || e.button) return  // второй палец и правая кнопка — не наше
    const grip = (e.target as HTMLElement).dataset.grip as Grip | undefined
    drag.current = {id: e.pointerId, grip, from: at(e).xy, was: box, moved: false}
    e.currentTarget.setPointerCapture?.(e.pointerId)  // вышли за край снимка — рамка всё ещё тянется
  }
  const move = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current
    if (d?.id !== e.pointerId) return
    const {xy, w, h, min} = at(e), dx = xy[0] - d.from[0], dy = xy[1] - d.from[1]
    d.moved ||= Math.hypot(dx * w, dy * h) >= TAP
    if (d.moved) onBox(d.grip && d.was ? pull(d.was, d.grip, dx, dy, min) : span(d.from, xy, min))
  }
  const up = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current
    if (d?.id !== e.pointerId) return
    move(e)
    drag.current = null
    if (d.moved || d.grip) return
    const {xy: [x, y], w, min} = at(e)
    onBox(d.was ? pull(d.was, 'move', x - (d.was[0] + d.was[2]) / 2, y - (d.was[1] + d.was[3]) / 2, min) : boxAt(p, x, y, HAND / w))
  }
  const lost = (e: PointerEvent<HTMLDivElement>) => {  // систему отвлекло (звонок, жест) — рамка как была
    if (drag.current?.id !== e.pointerId) return
    onBox(drag.current.was)
    drag.current = null
  }
  const key = (e: KeyboardEvent<HTMLDivElement>) => {
    const by = ({ArrowLeft: [-STEP, 0], ArrowRight: [STEP, 0], ArrowUp: [0, -STEP], ArrowDown: [0, STEP]} as Record<string, number[]>)[e.key]
    if (e.key === 'Escape') onCancel()
    else if (e.key === 'Enter' && box) onDone()
    else if (e.key === 'Enter' || by && !box) onBox(boxAt(p, 0.5, 0.5))
    else if (by && box) onBox(pull(box, e.shiftKey ? 'se' : 'move', by[0], by[1], [STEP, STEP]))
    else return
    e.preventDefault()
  }
  return <div className="who-draw" ref={layer} tabIndex={0} role="application" aria-label={t('w_mark_keys')}
    onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={lost} onKeyDown={key}>
    {box && <div className="who-box" data-grip="move" style={{left: pct(box[0]), top: pct(box[1]), width: pct(box[2] - box[0]), height: pct(box[3] - box[1])}}>
      {HANDLES.map(g => <i key={g} className={`who-grip ${g.length > 1 ? 'corner' : 'edge'} ${g}`} data-grip={g} />)}</div>}
  </div>
}
