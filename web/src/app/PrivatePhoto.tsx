// Закрытые снимки (private: дети из соцсетей, сканы документов живых): вошедшему — как обычные, остальным хостинг отвечает
// 403, и вместо битой картинки — плитка «Фото по паролю» со ссылкой на вход. Вошёл ли человек, приложение само не решает:
// спрашивает хостинг об этом самом файле (HEAD — без самой картинки), и пока ответа нет, снимок не просит.
import {useEffect, useState} from 'react'
import type {PersonFile} from '../data/schema.gen'
import {Icon} from '../components/Icon'
import {useT} from './i18n'
import type {Media} from './Videos'

/** open — показываем; locked — нужен вход; wait — ещё не знаем */
export type Access = 'open' | 'locked' | 'wait'

/** Отдаёт ли хостинг закрытый файл этому посетителю. Нет связи — не «закрыто»: снимок грузится как любой другой */
export async function askAccess(url: string): Promise<Access> {
  try {
    const {status} = await fetch(url, {method: 'HEAD', credentials: 'same-origin'})
    return status === 401 || status === 403 ? 'locked' : 'open'
  } catch { return 'open' }
}

/** Ответ на все закрытые файлы один (вошёл или нет), поэтому хватает одного адреса; закрытых нет — спрашивать нечего */
export function useAccess(url: string | undefined): Access {
  const [got, setGot] = useState<{url: string; access: Access}>()
  useEffect(() => {
    if (!url) return
    let alive = true
    void askAccess(url).then(access => { if (alive) setGot({url, access}) })
    return () => { alive = false }
  }, [url])
  return !url ? 'open' : got?.url === url ? got.access : 'wait'
}

/** Снимки сетки вместе с закрытыми (photosOf их отбрасывает) */
export const withPrivate = (media: Media[] | undefined): Media[] => (media ?? []).filter(m => m.kind !== 'video')

/** Лицо для кружка. Закрытое — только вырезка: снимок целиком (он есть и в media) может быть сканом документа */
export function faceOf(p: Pick<PersonFile, 'avatar' | 'media'>): Media | undefined {
  const a = p.avatar
  return a?.private && p.media?.some(m => m.url === a.url) ? undefined : a
}

/** Плитка на месте закрытого снимка; пока ответа нет — пустая, чтобы вошедшему не мелькало «Войти» */
export function LockedPhoto({access}: {access: Access}) {
  const t = useT()
  if (access === 'wait') return <div className="locked-photo" aria-busy="true" />
  return <div className="locked-photo">
    <Icon name="pics" />
    <span><b>{t('photos')}</b> {t('doc_private')}</span>
    <a className="btn tonal small" href={`/login?back=${encodeURIComponent(location.pathname)}`}>{t('video_login')}</a>
  </div>
}
