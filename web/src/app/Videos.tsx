// Короткие семейные видео из media карточки человека, места, источника или заметки: заставка с кнопкой, по нажатию —
// плеер. Видео с живыми закрыто паролем (site_export.open_videos): посетителю без входа хостинг отвечает 403 и на
// заставку, и на само видео — тогда вместо картинки пустое поле, а по нажатию — объяснение и ссылка на вход.
// Сначала просим первый байт: ответ сразу говорит, пустили ли и отдаёт ли адрес файл кусками. Кусками (206) — плеер играет
// сам, не дожидаясь конца файла, и мотает. Целиком (адрес-пересыльщик выбросил Range) — скачиваем весь и играем из памяти:
// иначе iPhone не играет вовсе, а другие не мотают.
import {useEffect, useRef, useState} from 'react'
import {Icon} from '../components/Icon'
import type {PersonFile} from '../data/schema.gen'
import {useLang, useT} from './i18n'

export type Media = NonNullable<PersonFile['media']>[number]
/** Снимки, которые показываем в сетке фото: не видео и не закрытые */
export const photosOf = (media: Media[] | undefined): Media[] => (media ?? []).filter(m => m.kind !== 'video' && !m.private)

type State = 'idle' | 'loading' | 'locked' | 'failed' | {play: string}

/** Чем играть: адрес для плеера, или «закрыто» (401, 403), или «не вышло» (нет сети; хостинг вместо файла дал страницу) */
export async function loadVideo(url: string, whole = false): Promise<State> {
  try {
    const r = await fetch(url, {credentials: 'same-origin', headers: whole ? {} : {Range: 'bytes=0-0'}})
    if (r.status === 401 || r.status === 403) return 'locked'
    if (!r.ok || !(r.headers.get('content-type') ?? '').startsWith('video/')) return 'failed'
    return {play: r.status === 206 ? url : URL.createObjectURL(await r.blob())}
  } catch { return 'failed' }
}
const release = (src: string) => { if (src.startsWith('blob:')) URL.revokeObjectURL(src) }

export function Videos({media}: {media: Media[] | undefined}) {
  const t = useT(), list = (media ?? []).filter(m => m.kind === 'video')
  if (!list.length) return null
  return <section className="card">
    <h2><Icon name="play" />{t('videos')}</h2>
    <div className="videos">{list.map(m => <Video key={m.url} m={m} />)}</div>
  </section>
}

function Video({m}: {m: Media}) {
  const t = useT(), lang = useLang()
  const [state, setState] = useState<State>('idle'), [poster, setPoster] = useState(!!m.thumb)
  const alive = useRef(true)
  const src = typeof state === 'object' ? state.play : undefined
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  useEffect(() => () => { if (src) release(src) }, [src])
  const start = async (whole = false) => {
    setState('loading')
    const next = await loadVideo(m.url, whole)
    if (alive.current) setState(next)
    else if (typeof next === 'object') release(next.play)  // со страницы уже ушли
  }
  return <figure className="video">
    {src ? <div className="video-box"><video src={src} poster={poster ? m.thumb : undefined} controls autoPlay playsInline
        onError={() => { if (src === m.url) void start(true); else setState('failed') }} /></div>
      : state === 'locked' ? <div className="video-box"><div className="video-note">{t('video_locked')}
        <a className="btn tonal" href={`/login?back=${encodeURIComponent(location.pathname)}`}>{t('video_login')}</a></div></div>
      : <button type="button" className="video-box" aria-label={t('video_play')} aria-busy={state === 'loading'} onClick={() => { if (state !== 'loading') void start() }}>
        {poster && <img src={m.thumb} alt="" onError={() => setPoster(false)} />}
        {state === 'failed' ? <span className="video-note">{t('video_failed')}</span>
          : state === 'loading' ? <span className="video-note video-wait">{t('loading')}</span> : <span className="video-play"><Icon name="play" /></span>}
      </button>}
    <figcaption>{m.caption ? m.caption[lang] ?? m.caption.ru : ''}{m.private && ` · ${t('doc_private')}`}</figcaption>
  </figure>
}
