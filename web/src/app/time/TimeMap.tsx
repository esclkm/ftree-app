// Карта «Кто где был»: кружок — места рядом и сколько там людей, линия со стрелкой — откуда и куда (пунктир — временный отъезд).
// Подгружается отдельно, когда до неё долистали (WherePart.tsx). Что на ней — решают where.ts и mapGroups.ts.
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import {useEffect, useRef} from 'react'
import {mapTiles} from '../mapTiles'
import {type Arrow, type Circle, type Dot, gather} from './mapGroups'

type At = [lat: number, lng: number]
/** Дуга, а не прямая: туда и обратно — две разные линии. Счёт — в точках карты на нулевом масштабе, угол стрелки от масштаба не зависит */
function arc(map: L.Map, a: At, b: At): {line: L.LatLng[]; tip: L.LatLng; angle: number} {
  const p = map.project(a, 0), q = map.project(b, 0), mid = p.add(q).divideBy(2).add(L.point(p.y - q.y, q.x - p.x).multiplyBy(.18))
  const at = (t: number) => p.multiplyBy((1 - t) ** 2).add(mid.multiplyBy(2 * t * (1 - t))).add(q.multiplyBy(t * t))
  const line = Array.from({length: 25}, (_, i) => map.unproject(at(i / 24), 0)), dir = at(.62).subtract(at(.58))
  return {line, tip: map.unproject(at(.6), 0), angle: Math.atan2(dir.y, dir.x) * 180 / Math.PI}
}

/** Название может прийти из карточки — в подсказку только текстом */
const words = (lines: string[]) => { const box = document.createElement('div'); for (const s of lines) box.append(Object.assign(document.createElement('div'), {textContent: s})); return box }

export default function TimeMap({dots, arrows, focus, onPick}: {dots: Dot[]; arrows: Arrow[]; focus?: string; onPick: (id: string) => void}) {
  const box = useRef<HTMLDivElement>(null), map = useRef<L.Map | null>(null), layer = useRef<L.LayerGroup | null>(null), draw = useRef(() => {})
  const pick = useRef(onPick)
  useEffect(() => { pick.current = onPick })
  useEffect(() => {
    const m = L.map(box.current!, {scrollWheelZoom: false, zoomSnap: .25})
    mapTiles().addTo(m)
    m.setView([53.9, 27.56], 5)
    map.current = m
    layer.current = L.layerGroup().addTo(m)
    m.on('zoomend', () => draw.current())  // ближе — кружки распадаются, дальше — собираются
    return () => { m.remove(); map.current = null }
  }, [])
  const near = focus !== undefined && dots.some(d => d.on), spots = dots.filter(d => !near || d.on).map(d => d.at), where = JSON.stringify(spots)
  const drawn = JSON.stringify([dots, arrows])
  useEffect(() => {
    const m = map.current!, g = layer.current!
    const press = (c: Circle) => c.dots.length > 1
      ? m.fitBounds(L.latLngBounds(c.dots.map(d => d.at)), {padding: [60, 60], maxZoom: Math.max(m.getZoom() + 2, 12)}) : pick.current(c.key)
    draw.current = () => {
      g.clearLayers()
      const {circles, lines} = gather(dots, arrows, at => m.project(at))
      for (const x of lines) {
        const {line, tip, angle} = arc(m, x.a, x.b), cls = `tm-arrow${x.temp ? ' temp' : ''}${x.on ? ' on' : ''}`
        L.polyline(line, {className: 'tm-arrow-back', weight: 7, interactive: false}).addTo(g)
        L.polyline(line, {className: cls, weight: x.on ? 4 : 3, ...(x.temp && {dashArray: '6 7'})}).bindTooltip(words(x.labels), {sticky: true}).addTo(g)
        L.marker(tip, {interactive: false, keyboard: false, icon: L.divIcon({className: `${cls} tip`, iconSize: [18, 18], html: `<i style="transform:rotate(${angle}deg)"></i>`})}).addTo(g)
      }
      for (const c of circles) {
        const size = 24 + Math.min(c.count, 12), names = c.dots.map(d => d.name)
        const mk = L.marker(c.at, {alt: `${names.join(', ')}: ${c.count}`, zIndexOffset: c.on ? 1000 : 0, riseOnHover: true,
          icon: L.divIcon({className: `tm-dot${c.dots.length > 1 ? ' many' : ''}${c.guess ? ' guess' : ''}${c.on ? ' on' : ''}`, iconSize: [size, size],
            html: `${c.count}${c.inner.length ? '<i>⇄</i>' : ''}`})})
        mk.on('click', () => press(c)).addTo(g)
        const lit = c.dots.filter(d => d.on).map(d => d.name)
        if (lit.length) mk.bindTooltip(words([lit.join(', ')]), {permanent: true, direction: 'top', offset: [0, -size / 2]})
        else mk.bindTooltip(words([names.join(', '), ...c.inner]), {direction: 'top', offset: [0, -size / 2]})
      }
    }
    draw.current()
    const on = dots.filter(d => d.on)
    if (on.length && !on.some(d => m.getBounds().contains(d.at))) m.panTo(on[0].at)
  }, [drawn])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {  // сменились годы или род — показать всё; выбран человек (focus) — его места; выбор места масштаб не трогает
    if (spots.length) map.current?.fitBounds(L.latLngBounds(spots), {paddingTopLeft: [30, near ? 54 : 24], paddingBottomRight: [30, 24], maxZoom: 9, animate: false})
  }, [where])  // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="tm-map" ref={box} />
}
