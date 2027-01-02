// Одно окно для фото и видео: стрелки, свайп и миниатюры листают их подряд, Esc и клик мимо — закрыть.
// Открывает его любая сетка: const open = useLightbox(); open(list, i). Видео, на которое нажали, играет сразу;
// до которого долистали — ждёт нажатия (Player.tsx). Ушли с него — оно остановлено: плеера больше нет на странице.
// На общем фото — кто где (faces): навёл на человека или на имя под снимком — он подсвечен целиком, имя под лицом;
// на телефоне — тап по снимку показывает все лица с именами.
import {createContext, type ReactNode, type TouchEvent, useCallback, useContext, useEffect, useRef, useState} from 'react'
import {useT} from './i18n'
import {Player, type PlayerKeys} from './Player'
import {Poster} from './VideoTile'

/** Человек на снимке: имя, рамка лица и фигуры целиком в долях ширины и высоты [x0, y0, x1, y1] */
export interface ShotFace { name: string; box: number[]; body?: number[] }
const pct = (v: number) => `${v * 100}%`
// меньшие фигуры — поверх больших: ребёнок на руках ловит мышь раньше взрослого
const area = (f: ShotFace) => { const b = f.body ?? f.box; return (b[2] - b[0]) * (b[3] - b[1]) }
/** Снимок или видео (video): у видео src — сам файл, thumb — заставка */
export interface Shot { src: string; thumb?: string; caption?: ReactNode; info?: ReactNode; faces?: ShotFace[]; video?: {seconds?: number} }
type Open = (shots: Shot[], i: number) => void
const Ctx = createContext<Open>(() => {})
export const useLightbox = (): Open => useContext(Ctx)

export function LightboxProvider({children}: {children: ReactNode}) {
  const [state, setState] = useState<{shots: Shot[]; i: number; auto: boolean} | null>(null)
  const open = useCallback<Open>((shots, i) => setState({shots, i, auto: true}), [])
  return <Ctx.Provider value={open}>{children}{state && <Box {...state} go={i => setState({...state, i, auto: false})} close={() => setState(null)} />}</Ctx.Provider>
}

/** Пока окно открыто, Tab ходит только по нему; закрыли — выбрана снова та плитка, с которой открывали */
export function useFocusInside() {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const before = document.activeElement
    box.current?.focus({preventScroll: true})
    return () => { if (before instanceof HTMLElement) before.focus({preventScroll: true}) }
  }, [])
  const tab = (e: KeyboardEvent) => {
    const all = [...box.current?.querySelectorAll<HTMLElement>('a[href], button, input') ?? []].filter(x => getComputedStyle(x).display !== 'none')
    const first = all[0], last = all.at(-1), now = document.activeElement
    const out = !box.current?.contains(now) || now === box.current
    if (out || now === (e.shiftKey ? first : last)) { e.preventDefault(); (e.shiftKey ? last : first)?.focus() }
  }
  return {box, tab}
}

function Box({shots, i, auto, go, close}: {shots: Shot[]; i: number; auto: boolean; go: (i: number) => void; close: () => void}) {
  const t = useT(), n = shots.length, at = (k: number) => (k + n) % n
  const touch = useRef<{x: number; y: number} | null>(null), strip = useRef<HTMLDivElement>(null), player = useRef<PlayerKeys>(null)
  const {box, tab} = useFocusInside()
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'Tab') return tab(e)
      if (e.key === 'Escape') { if (!document.fullscreenElement) close(); return }  // на весь экран Esc сначала выходит из него
      if (player.current?.key(e)) return
      if (n > 1 && e.key === 'ArrowLeft') go(at(i - 1))
      if (n > 1 && e.key === 'ArrowRight') go(at(i + 1))
    }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  })
  // палец по кнопкам видео, по ленте миниатюр и по видео на весь экран не листает
  const touchStart = (e: TouchEvent) => {
    const own = e.touches.length > 1 || !!document.fullscreenElement || (e.target as Element).closest('.pl-bar, .lb-t')
    touch.current = own ? null : {x: e.touches[0].clientX, y: e.touches[0].clientY}
  }
  const touchEnd = (e: TouchEvent) => {
    const was = touch.current
    touch.current = null
    if (!was || n < 2) return
    const dx = e.changedTouches[0].clientX - was.x, dy = e.changedTouches[0].clientY - was.y
    if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy)) go(at(dx > 0 ? i - 1 : i + 1))
  }
  useEffect(() => { strip.current?.children[i]?.scrollIntoView({block: 'nearest', inline: 'center'}) }, [i])
  const s = shots[i], faces = s.faces ?? []
  const [hl, setHl] = useState<number | null>(null), [all, setAll] = useState(false)
  useEffect(() => { setHl(null); setAll(false) }, [i])
  return <div ref={box} role="dialog" aria-modal="true" aria-label={t('lb_window')} tabIndex={-1}
    className={`lb on${n < 2 ? ' single' : ''}${s.info ? ' info' : ''}${s.video ? ' film' : ''}`} onClick={e => { if (e.target === e.currentTarget) close() }}
    onTouchStart={touchStart} onTouchEnd={touchEnd}>
    {s.video ? <Player key={s.src} url={s.src} poster={s.thumb} seconds={s.video.seconds} auto={auto} single={n < 2} keys={player} />
    : <span className={`lb-ph${all ? ' all' : ''}${hl !== null ? ' hl' : ''}`} onClick={() => faces.length && setAll(!all)}>
      <img src={s.src} alt="" />
      {faces.map((f, k) => [f, k] as const).sort((a, b) => area(b[0]) - area(a[0])).map(([f, k]) => {
        const b = f.body ?? f.box, w = b[2] - b[0], h = b[3] - b[1]
        return <span key={k} className={`lb-f${hl === k ? ' on' : ''}`} onMouseEnter={() => setHl(k)} onMouseLeave={() => setHl(null)}
          style={{left: pct(b[0]), top: pct(b[1]), width: pct(w), height: pct(h)}}>
          <span className="lb-fc" style={{left: pct((f.box[0] - b[0]) / w), top: pct((f.box[1] - b[1]) / h),
            width: pct((f.box[2] - f.box[0]) / w), height: pct((f.box[3] - f.box[1]) / h)}}><span className="lb-fn">{f.name}</span></span>
        </span>
      })}
    </span>}
    <button type="button" className="lb-x" aria-label={t('lb_close')} onClick={close}>×</button>
    {n > 1 && <button type="button" className="lb-p" aria-label={t('lb_prev')} onClick={() => go(at(i - 1))}>‹</button>}
    {n > 1 && <button type="button" className="lb-n" aria-label={t('lb_next')} onClick={() => go(at(i + 1))}>›</button>}
    <div className="lb-cap" onClick={e => { if ((e.target as HTMLElement).closest('a')) close() }}>{s.caption}
      {faces.length > 0 && <div className="lb-who">{faces.map((f, k) =>
        <span key={k} className={hl === k ? 'on' : undefined} onMouseEnter={() => setHl(k)} onMouseLeave={() => setHl(null)}>{f.name}</span>)}</div>}
      {s.info && <div className="lb-info">{s.info}</div>}</div>
    {n > 1 && <div className="lb-t" ref={strip}>{shots.map((x, k) =>
      <button type="button" key={x.src} className={k === i ? 'cur' : undefined} aria-label={t('vp_time', k + 1, n)} aria-current={k === i || undefined} onClick={() => go(k)}>
        {x.video ? <Poster src={x.thumb} /> : <img src={x.thumb ?? x.src} loading="lazy" alt="" />}</button>)}</div>}
    <div className="lb-c">{n > 1 ? `${i + 1} / ${n}` : ''}</div>
  </div>
}
