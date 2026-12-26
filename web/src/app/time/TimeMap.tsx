// Карта «Кто где был»: кружок — место и сколько там людей, линия со стрелкой — переезд (сплошная) или временный отъезд (пунктир).
// Подгружается отдельно, когда до неё долистали (WherePart.tsx). Что на ней — решает where.ts.
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import {useEffect, useRef} from 'react'
import {mapTiles} from '../mapTiles'

type At = [lat: number, lng: number]
export interface Dot { id: string; at: At; name: string; count: number; guess: boolean; on: boolean }
export interface Arrow { key: string; a: At; b: At; temp: boolean; label: string; on: boolean }

/** Дуга, а не прямая: туда и обратно — две разные линии. Счёт — в точках карты на нулевом масштабе, угол стрелки от масштаба не зависит */
function arc(map: L.Map, a: At, b: At): {line: L.LatLng[]; tip: L.LatLng; angle: number} {
  const p = map.project(a, 0), q = map.project(b, 0), mid = p.add(q).divideBy(2).add(L.point(p.y - q.y, q.x - p.x).multiplyBy(.18))
  const at = (t: number) => p.multiplyBy((1 - t) ** 2).add(mid.multiplyBy(2 * t * (1 - t))).add(q.multiplyBy(t * t))
  const line = Array.from({length: 25}, (_, i) => map.unproject(at(i / 24), 0)), dir = at(.62).subtract(at(.58))
  return {line, tip: map.unproject(at(.6), 0), angle: Math.atan2(dir.y, dir.x) * 180 / Math.PI}
}

export default function TimeMap({dots, arrows, focus, onPick}: {dots: Dot[]; arrows: Arrow[]; focus?: string; onPick: (id: string) => void}) {
  const box = useRef<HTMLDivElement>(null), map = useRef<L.Map | null>(null), layer = useRef<L.LayerGroup | null>(null), pick = useRef(onPick)
  useEffect(() => { pick.current = onPick })
  useEffect(() => {
    const m = L.map(box.current!, {scrollWheelZoom: false, zoomSnap: .25})
    mapTiles().addTo(m)
    m.setView([53.9, 27.56], 5)
    map.current = m
    layer.current = L.layerGroup().addTo(m)
    return () => { m.remove(); map.current = null }
  }, [])
  const near = focus !== undefined && dots.some(d => d.on)
  const spots = [...dots.filter(d => !near || d.on).map(d => d.at), ...arrows.filter(x => !near || x.on).flatMap(x => [x.a, x.b])], where = JSON.stringify(spots)
  useEffect(() => {  // сменились годы или род — показать всё; выбран человек (focus) — его места; выбор места масштаб не трогает
    if (spots.length) map.current?.fitBounds(L.latLngBounds(spots), {paddingTopLeft: [30, near ? 54 : 24], paddingBottomRight: [30, 24], maxZoom: 9, animate: false})
  }, [where])  // eslint-disable-line react-hooks/exhaustive-deps
  const drawn = JSON.stringify([dots, arrows])
  useEffect(() => {
    const m = map.current!, g = layer.current!
    g.clearLayers()
    for (const x of arrows) {
      const {line, tip, angle} = arc(m, x.a, x.b), cls = `tm-arrow${x.temp ? ' temp' : ''}${x.on ? ' on' : ''}`
      L.polyline(line, {className: cls, weight: x.on ? 4 : 2.5, ...(x.temp && {dashArray: '6 7'})}).bindTooltip(x.label, {sticky: true}).addTo(g)
      L.marker(tip, {interactive: false, keyboard: false, icon: L.divIcon({className: `${cls} tip`, iconSize: [16, 16], html: `<i style="transform:rotate(${angle}deg)"></i>`})}).addTo(g)
    }
    for (const d of dots) {
      const size = 22 + Math.min(d.count, 12) * 1.5
      const mk = L.marker(d.at, {title: d.name, alt: `${d.name}: ${d.count}`, zIndexOffset: d.on ? 1000 : 0, riseOnHover: true,
        icon: L.divIcon({className: `tm-dot${d.guess ? ' guess' : ''}${d.on ? ' on' : ''}`, iconSize: [size, size], html: String(d.count)})})
      mk.on('click', () => pick.current(d.id)).addTo(g)
      if (d.on) mk.bindTooltip(d.name, {permanent: true, direction: 'top', offset: [0, -size / 2]})
    }
    const on = dots.filter(d => d.on)
    if (on.length && !on.some(d => m.getBounds().contains(d.at))) m.panTo(on[0].at)
  }, [drawn])  // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="tm-map" ref={box} />
}
