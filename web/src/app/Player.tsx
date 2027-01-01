// Видео в окне просмотра (Lightbox.tsx): заставка, по нажатию — плеер со своими кнопками. Своими, а не браузера, чтобы на
// всех устройствах были одинаковые и не спорили с листанием: палец по полосе перемотки не перелистывает.
// Файл не грузим до нажатия. Ушли на другой снимок или закрыли окно — видео остановлено, память отдана, место запомнено.
// Видео с живыми закрыто паролем (site_export.open_videos): без входа хостинг отвечает 403 и на заставку, и на видео —
// тогда тёмное поле, а по нажатию — объяснение и ссылка на вход.
import {type CSSProperties, type PointerEvent, type RefObject, useCallback, useEffect, useImperativeHandle, useRef, useState} from 'react'
import {Icon} from '../components/Icon'
import {useT} from './i18n'
import {clock, type Loaded, loadVideo, release, savedPlace, savePlace} from './video'

/** Что окно просмотра передаёт плееру: нажатая клавиша. Ответ «да» — клавиша занята видео, листать не надо. */
export interface PlayerKeys { key: (e: KeyboardEvent) => boolean }

/** Шаг перемотки стрелками, через сколько прячутся кнопки, сколько видна подсказка «продолжаем с …» */
const STEP = 5, HIDE_MS = 3000, HINT_MS = 7000
const SPEEDS = [1, 1.25, 1.5, 2, 0.5, 0.75]
type AppleVideo = HTMLVideoElement & {webkitEnterFullscreen?: () => void}

export function Player({url, poster, seconds, auto, single, keys}: {url: string; poster?: string; seconds?: number
  /** открыли нажатием на само видео — играть сразу */ auto?: boolean
  /** в окне только оно — листать нечего, стрелки всегда мотают */ single?: boolean; keys: RefObject<PlayerKeys | null>}) {
  const t = useT()
  const [state, setState] = useState<'idle' | 'loading' | Loaded>('idle'), [hasPoster, setPoster] = useState(!!poster)
  const [playing, setPlaying] = useState(false), [waiting, setWaiting] = useState(false), [quiet, setQuiet] = useState(false)
  const [at, setAt] = useState(0), [length, setLength] = useState(seconds ?? 0), [buffered, setBuffered] = useState(0)
  const [muted, setMuted] = useState(false), [volume, setVolume] = useState(1), [speed, setSpeed] = useState(1)
  const [full, setFull] = useState(false), [resumed, setResumed] = useState(0), [saved] = useState(() => savedPlace(url))
  const box = useRef<HTMLDivElement>(null), video = useRef<AppleVideo>(null)
  const run = useRef(0)                        // номер загрузки: ответ от прежней (ушли, нажали ещё раз) уже не нужен
  const from = useRef(saved), stored = useRef(0)  // откуда начать; какую секунду запомнили последней
  const asleep = useRef(false), timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const src = typeof state === 'object' ? state.play : undefined

  const start = useCallback(async (whole = false) => {
    const mine = ++run.current
    setState('loading')
    const next = await loadVideo(url, whole)
    if (mine === run.current) setState(next)
    else if (typeof next === 'object') release(next.play)
  }, [url])
  useEffect(() => {
    if (auto) void start()
    return () => { run.current++ }
  }, [auto, start])

  // видео появилось — играть; исчезло (листнули, закрыли) — остановить вместе со звуком и маленьким окном, отдать память
  useEffect(() => {
    const v = video.current
    if (!src || !v) return
    v.play()?.catch(() => setPlaying(false))  // браузер не дал играть без нажатия — останется большая кнопка ▶
    return () => {
      if (v.currentTime > 0) savePlace(url, v.currentTime, v.duration)
      v.pause()
      if (document.pictureInPictureElement === v) void document.exitPictureInPicture().catch(() => {})
      v.removeAttribute('src')
      v.load()
      release(src)
    }
  }, [src, url])

  // кнопки прячутся, когда видео играет, а мышь, палец и клавиши молчат
  const wake = useCallback(() => {
    setQuiet(false)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setQuiet(true), HIDE_MS)
  }, [])
  useEffect(() => () => clearTimeout(timer.current), [])
  useEffect(() => { if (playing) wake() }, [playing, wake])
  const hidden = quiet && playing
  useEffect(() => {
    if (!resumed || !playing) return
    const id = setTimeout(() => setResumed(0), HINT_MS)
    return () => clearTimeout(id)
  }, [resumed, playing])
  useEffect(() => {
    const change = () => setFull(document.fullscreenElement === box.current && !!box.current)
    document.addEventListener('fullscreenchange', change)
    return () => document.removeEventListener('fullscreenchange', change)
  }, [])

  const toggle = () => {
    const v = video.current
    if (!v) { if (state !== 'loading' && state !== 'locked') void start(); return }
    if (v.paused) v.play()?.catch(() => setPlaying(false)); else v.pause()
  }
  const seek = (to: number) => {
    const v = video.current
    if (!v) return
    v.currentTime = Math.max(0, Math.min(to, v.duration || length))
    setAt(v.currentTime)
  }
  const mute = () => { const v = video.current; if (v) v.muted = !v.muted }
  const faster = () => { const v = video.current; if (v) v.playbackRate = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length] }
  const fullscreen = () => {
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => {})
    else if (box.current?.requestFullscreen) void box.current.requestFullscreen().catch(() => {})
    else video.current?.webkitEnterFullscreen?.()  // iPhone: во весь экран умеет только само видео
  }
  const pip = () => {
    if (document.pictureInPictureElement) void document.exitPictureInPicture().catch(() => {})
    else void video.current?.requestPictureInPicture().catch(() => {})
  }

  // ← и → мотают, пока видео играет, а на паузе листают, как у фото. На весь экран, на самой полосе и когда листать нечего —
  // мотают всегда; с Shift — всегда листают.
  useImperativeHandle(keys, () => ({key: e => {
    const on = e.target instanceof Element ? e.target : null
    const code = e.code
    if (e.key === ' ') {
      if (on?.closest('button, a')) return false  // выбранная кнопка нажимается сама
      toggle()
    } else if (!src) return false
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      if (on?.closest('.pl-vol')) return true
      if (e.shiftKey || !(playing || single || full || on?.closest('.pl-seek'))) return false
      seek((video.current?.currentTime ?? 0) + (e.key === 'ArrowLeft' ? -STEP : STEP))
    } else if (code === 'KeyM') mute()
    else if (code === 'KeyF') fullscreen()
    else return false
    e.preventDefault()
    wake()
    return true
  }}))

  const progress = (v: HTMLVideoElement) => {
    for (let i = v.buffered.length - 1; i >= 0; i--) if (v.buffered.start(i) <= v.currentTime + 1) { setBuffered(v.buffered.end(i)); return }
  }
  const store = (v: HTMLVideoElement) => { stored.current = v.currentTime; savePlace(url, v.currentTime, v.duration) }
  const pct = (v: number) => `${length ? Math.min(100, v / length * 100) : 0}%`
  const tap = (e: PointerEvent) => { asleep.current = e.pointerType !== 'mouse' && hidden; wake() }

  return <div ref={box} className={`pl${hidden ? ' quiet' : ''}`} onPointerMove={e => { if (e.pointerType === 'mouse') wake() }} onPointerDown={tap}
    onFocus={wake}>
    {src ? <video ref={video} src={src} poster={hasPoster ? poster : undefined} playsInline preload="auto"
        onClick={() => { if (!asleep.current) toggle() /* палец по спрятанным кнопкам сначала их показывает */ }}
        onLoadedMetadata={e => {
          const v = e.currentTarget
          if (Number.isFinite(v.duration)) setLength(v.duration)
          if (from.current > 0 && from.current < v.duration) { v.currentTime = from.current; setAt(from.current); setResumed(from.current) }
        }}
        onDurationChange={e => { if (Number.isFinite(e.currentTarget.duration)) setLength(e.currentTarget.duration) }}
        onPlay={() => setPlaying(true)} onPause={e => { setPlaying(false); store(e.currentTarget) }}
        onWaiting={() => setWaiting(true)} onPlaying={() => setWaiting(false)} onCanPlay={() => setWaiting(false)}
        onEnded={() => { setPlaying(false); savePlace(url, 0, 0) }}
        onTimeUpdate={e => { const v = e.currentTarget; setAt(v.currentTime); progress(v); if (Math.abs(v.currentTime - stored.current) >= STEP) store(v) }}
        onProgress={e => progress(e.currentTarget)} onRateChange={e => setSpeed(e.currentTarget.playbackRate)}
        onVolumeChange={e => { setMuted(e.currentTarget.muted || e.currentTarget.volume === 0); setVolume(e.currentTarget.volume) }}
        onError={e => {
          from.current = e.currentTarget.currentTime || from.current
          if (src === url) void start(true); else setState('failed')  // кусками не сыграло — берём файл целиком
        }} />
      : state === 'locked' ? <div className="pl-note" role="status">{t('video_locked')}
        <a className="btn tonal" href={`/login?back=${encodeURIComponent(location.pathname)}`}>{t('video_login')}</a></div>
      : <button type="button" className="pl-start" aria-label={t('video_play')} aria-busy={state === 'loading'} onClick={toggle}>
        {hasPoster && <img src={poster} alt="" onError={() => setPoster(false)} />}
        {state === 'failed' ? <span className="pl-note">{t('video_failed')}</span>
          : state === 'loading' ? <span className="pl-wait" />
          : <><span className="vt-play"><Icon name="play" /></span>{saved > 0 && <span className="pl-from">{t('vp_resume', clock(saved))}</span>}</>}
      </button>}
    {src && !playing && <span className="vt-play" aria-hidden="true"><Icon name="play" /></span>}
    {src && playing && waiting && <span className="pl-wait" />}
    {src && resumed > 0 && <div className="pl-hint" role="status">{t('vp_resumed', clock(resumed))}
      <button type="button" onClick={() => { seek(0); setResumed(0) }}>{t('vp_restart')}</button></div>}
    {src && <div className="pl-bar" onMouseDown={e => { if (!(e.target instanceof HTMLInputElement)) e.preventDefault() /* мышь не уводит пробел на кнопку */ }}>
      <input type="range" className="pl-seek" min={0} max={length || 1} step="any" value={Math.min(at, length || 1)} aria-label={t('vp_seek')}
        aria-valuetext={t('vp_time', clock(at), clock(length))} style={{'--at': pct(at), '--buf': pct(buffered)} as CSSProperties}
        onChange={e => seek(Number(e.currentTarget.value))} />
      <div className="pl-row">
        <PlayerButton icon={playing ? 'pause' : 'play'} label={t(playing ? 'vp_pause' : 'vp_play')} onClick={toggle} />
        <PlayerButton icon={muted ? 'sound_off' : 'sound'} label={t(muted ? 'vp_unmute' : 'vp_mute')} hot="M" onClick={mute} />
        <input type="range" className="pl-vol" min={0} max={1} step={0.05} value={muted ? 0 : volume} aria-label={t('vp_volume')}
          style={{'--at': `${(muted ? 0 : volume) * 100}%`} as CSSProperties}
          onChange={e => { const v = video.current; if (v) { v.volume = Number(e.currentTarget.value); v.muted = false } }} />
        <span className="pl-time">{clock(at)} / {clock(length)}</span>
        <button type="button" className="pl-b pl-speed" aria-label={t('vp_speed', speed)} title={t('vp_speed', speed)} onClick={faster}>{speed}×</button>
        {document.pictureInPictureEnabled && <PlayerButton icon="pip" label={t('vp_pip')} onClick={pip} />}
        <PlayerButton icon={full ? 'full_off' : 'full'} label={t(full ? 'vp_full_off' : 'vp_full')} hot="F" onClick={fullscreen} />
      </div>
    </div>}
  </div>
}

function PlayerButton({icon, label, hot, onClick}: {icon: string; label: string; hot?: string; onClick: () => void}) {
  return <button type="button" className="pl-b" aria-label={label} title={hot ? `${label} (${hot})` : label} onClick={onClick}><Icon name={icon} /></button>
}
