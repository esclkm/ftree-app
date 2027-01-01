// Плитка видео в сетке рядом со снимками: заставка, ▶ и длина «6:23»; нажатие открывает окно просмотра (Lightbox.tsx).
// Большая (big) — единственное или главное видео: во всю колонку, форма — по кадру, чтобы вертикальное не обрезать.
import {type CSSProperties, useState} from 'react'
import {Icon} from '../components/Icon'
import type {PersonFile} from '../data/schema.gen'
import {useLang, useT} from './i18n'
import type {Shot} from './Lightbox'
import {clock} from './video'

export type Media = NonNullable<PersonFile['media']>[number]
/** Снимки, которые показываем в сетке: не видео и не закрытые */
export const photosOf = (media: Media[] | undefined): Media[] => (media ?? []).filter(m => m.kind !== 'video' && !m.private)
/** Видео — и закрытые: по нажатию плеер скажет, что нужен вход */
export const videosOf = (media: Media[] | undefined): Media[] => (media ?? []).filter(m => m.kind === 'video')

/** Заставка со значком ▶. Закрытую посетителю без входа не отдают (403) — тогда вместо битой картинки тёмное поле. */
export function Poster({src, seconds}: {src?: string; seconds?: number}) {
  const [ok, setOk] = useState(!!src)
  return <span className="vt-poster">{ok && <img loading="lazy" src={src} alt="" onError={() => setOk(false)} />}
    <span className="vt-play"><Icon name="play" /></span>{!!seconds && <span className="vt-len">{clock(seconds)}</span>}</span>
}

export function useVideoText() {
  const lang = useLang(), t = useT()
  return (m: Media) => [m.caption && (m.caption[lang] ?? m.caption.ru), m.private && t('doc_private')].filter(Boolean).join(' · ')
}
/** Видео → запись окна просмотра */
export const videoShot = (m: Media, caption: string): Shot => ({src: m.url, thumb: m.thumb, caption, video: {seconds: m.seconds}})

export function VideoTile({m, big, onOpen}: {m: Media; big?: boolean; onOpen: () => void}) {
  const t = useT(), text = useVideoText()(m)
  const label = [t('video_play'), text, m.seconds && clock(m.seconds)].filter(Boolean).join(' · ')
  return <figure className={big ? 'vt big' : 'vt'} style={big ? {'--frame': (m.width ?? 16) / (m.height ?? 9)} as CSSProperties : undefined}>
    <button type="button" aria-label={label} title={big ? undefined : text} onClick={onOpen}><Poster src={m.thumb} seconds={m.seconds} /></button>
    {text && <figcaption>{text}</figcaption>}
  </figure>
}
