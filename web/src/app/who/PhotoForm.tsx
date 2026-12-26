// Один снимок «Кто на фото?»: снимок с номерами и строка на каждого — кто это, «Да / Нет / Это… / Не знаю». Пользуются и пожилые с
// телефона: кнопки крупные, лицо вырезано рядом с вопросом, ответ сразу сохранён.
import {type CSSProperties, type MouseEvent, type ReactNode, useCallback, useEffect, useRef, useState} from 'react'
import {Link} from 'react-router'
import {Icon} from '../../components/Icon'
import {PersonSearch} from '../../components/PersonSearch'
import {tree} from '../../data'
import {nameIn, useLang, useT} from '../i18n'
import {Md} from '../Md'
import {useAppDispatch} from '../store'
import {type Lookup, useLinks} from '../useIndex'
import type {WhoAsk} from '../notes/model'
import {boxAt, type PhotoAnswer, plainText, type Said, whoActions, type WhoFace, type WhoPhoto} from './answers'

// без увеличения снимок виден целиком: по ширине и по высоте экрана; прокрутка внутри рамки — только у увеличенного
const ZOOMS = [1, 1.6, 2.5, 4]
const pct = (v: number) => `${v * 100}%`
const place = (b: number[]): CSSProperties => ({left: pct(b[0]), top: pct(b[1]), width: pct(b[2] - b[0]), height: pct(b[3] - b[1])})

export function PhotoForm({p, a, ix}: {p: WhoPhoto; a?: PhotoAnswer; ix: Lookup}) {
  const t = useT(), dispatch = useAppDispatch()
  const [zoom, setZoom] = useState(0), [marking, setMarking] = useState(false), [cur, setCur] = useState<string | null>(null)
  const frame = useRef<HTMLDivElement>(null), rows = useRef<HTMLDivElement>(null)
  const added = a?.added ?? [], last = useRef(added.length)
  const go = useCallback((k: string) => {
    setCur(k)
    rows.current?.querySelector(`[data-n="${k}"]`)?.scrollIntoView({block: 'center', behavior: 'smooth'})
  }, [])
  const show = useCallback((k: string) => {
    setCur(k)
    frame.current?.querySelector(`[data-mark="${k}"]`)?.scrollIntoView({block: 'center', inline: 'center', behavior: 'smooth'})
  }, [])
  useEffect(() => {  // только что отметил лицо — к его строке
    if (added.length > last.current) go(`+${added.length - 1}`)
    last.current = added.length
  }, [added.length, go])
  const tap = useCallback((e: MouseEvent<HTMLDivElement>) => {
    if (!marking) return
    const r = e.currentTarget.getBoundingClientRect()
    dispatch(whoActions.mark({id: p.id, box: boxAt(p, (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height)}))
    setMarking(false)
  }, [marking, dispatch, p])
  const marks = [...p.people.map(f => ({k: String(f.n), label: String(f.n), box: f.box as number[], done: !!a?.people[f.n], known: f.status === 'known' || f.status === 'skip'})),
    ...added.map((x, i) => ({k: `+${i}`, label: '+', box: x.box, done: !!x.said, known: false}))]
  return <div className="who-form">
    <div className="who-view">
      <div className={`who-frame${zoom ? ' zoomed' : ''}`} ref={frame}>
        <div className={`who-pic${marking ? ' marking' : ''}`} style={{width: `calc(min(100%, (100vh - 190px) * ${p.w / p.h}) * ${ZOOMS[zoom]})`}} onClick={tap}>
          <img src={p.url} width={p.w} height={p.h} alt={plainText(p.title)} />
          {marks.map(m => <button key={m.k} type="button" data-mark={m.k} style={place(m.box)} tabIndex={marking ? -1 : 0}
            className={`who-mark${m.done ? ' done' : m.known ? ' known' : ''}${cur === m.k ? ' cur' : ''}`} onClick={marking ? undefined : () => go(m.k)}><b>{m.label}</b></button>)}
        </div>
      </div>
      <div className="who-tools">
        <button type="button" className="who-btn" disabled={!zoom} onClick={() => setZoom(zoom - 1)}>− {t('w_smaller')}</button>
        <button type="button" className="who-btn" disabled={zoom === ZOOMS.length - 1} onClick={() => setZoom(zoom + 1)}>+ {t('w_bigger')}</button>
        <button type="button" className="who-btn wide" aria-pressed={marking} onClick={() => setMarking(!marking)}>
          {marking ? <><Icon name="close" />{t('w_cancel')}</> : <><Icon name="add" />{t('w_mark')}</>}</button>
      </div>
      {marking && <p className="who-hint" role="status">{t('w_mark_on')}</p>}
    </div>
    <div className="who-rows" ref={rows}>
      {p.question && <p className="who-question"><b>{t('w_question')}:</b> <Md text={p.question} /></p>}
      {p.who && p.people.some(f => f.status !== 'known' && f.status !== 'skip') && <p className="who-text"><b>{t('w_known_text')}:</b> <Md text={p.who} /></p>}
      {p.people.map(f => <Row key={f.n} k={String(f.n)} p={p} face={f} said={a?.people[f.n]} ix={ix} on={cur === String(f.n)} onShow={show}
        onSay={said => dispatch(whoActions.say({id: p.id, n: f.n, said}))} />)}
      {added.map((x, i) => <Row key={`+${i}/${x.box.join()}`} k={`+${i}`} p={p} face={{box: x.box, status: 'unknown'}} said={x.said} ix={ix} on={cur === `+${i}`} onShow={show}
        onSay={said => dispatch(whoActions.sayAdded({id: p.id, i, said}))} onRemove={() => dispatch(whoActions.unmark({id: p.id, i}))} />)}
      <About p={p} a={a} />
    </div>
  </div>
}

/** Лицо, вырезанное из того же снимка: вокруг рамки — половина её размера, чтобы были видны волосы и воротник */
function Crop({p, box}: {p: WhoPhoto; box: number[]}) {
  const SIZE = 72, side = Math.max((box[2] - box[0]) * p.w, (box[3] - box[1]) * p.h) * 1.6, k = SIZE / side
  const x = (box[0] + box[2]) / 2 * p.w * k - SIZE / 2, y = (box[1] + box[3]) / 2 * p.h * k - SIZE / 2
  return <span className="who-crop" style={{width: SIZE, height: SIZE, backgroundImage: `url("${p.url}")`, backgroundSize: `${p.w * k}px ${p.h * k}px`,
    backgroundPosition: `${-x}px ${-y}px`}} />
}

interface RowProps {
  k: string; p: WhoPhoto; face: Omit<WhoFace, 'n' | 'box'> & {box: number[]}; said?: Said; ix: Lookup; on: boolean
  onShow: (k: string) => void; onSay: (said: Said | null) => void; onRemove?: () => void
}
function Row({k, p, face, said, ix, on, onShow, onSay, onRemove}: RowProps) {
  const t = useT(), lang = useLang(), href = useLinks()
  const [asking, setAsking] = useState(false)
  const card = face.person ? ix.people.get(face.person) : undefined
  const guess = card ? nameIn(card.names, lang) : plainText(face.name)
  // подпись в ответе — по-русски, как в карточке: её читает владелец дерева
  const guessed = {person: card?.id, label: card?.names.ru ?? (guess || undefined)}
  const say = (x: Said | null) => { setAsking(false); onSay(x) }
  const pick = (id: string) => say({answer: 'is', person: id, label: ix.people.get(id)?.names.ru})
  const maybe = (p.others ?? []).flatMap(id => ix.people.get(id) ?? [])
  const saidName = said && (said.person && ix.people.has(said.person) ? nameIn(ix.people.get(said.person)!.names, lang) : said.label ?? '')
  let body: ReactNode
  if (asking) body = <Ask maybe={maybe.map(x => ({id: x.id, name: nameIn(x.names, lang)}))} onPick={pick} onWords={label => say({answer: 'is', label})} onCancel={() => setAsking(false)} />
  else if (said) body = <>
    <p className="who-said"><Icon name="check" />{t(`w_out_${said.answer}`, saidName ?? '')}</p>
    <div className="who-btns">
      {said.answer === 'no' && <button type="button" className="who-btn" onClick={() => setAsking(true)}>{t('w_other')}</button>}
      <button type="button" className="who-btn" onClick={() => say(null)}>{t('w_change')}</button></div>
  </>
  else if (face.status === 'known') body = <>
    <p className="who-name">{card ? <Link to={href.person(card.slug)}>{guess}</Link> : guess}</p>
    <div className="who-btns"><button type="button" className="who-btn" onClick={() => say({answer: 'no', ...guessed})}>{t('w_wrong')}</button></div>
  </>
  else if (face.status === 'skip') body = <>
    <p className="who-basis">{t('w_out_skip')}</p>
    <div className="who-btns"><button type="button" className="who-btn" onClick={() => setAsking(true)}>{t('w_other')}</button></div>
  </>
  else body = <>
    <p className="who-name">{guess ? t('w_is_it', guess) : t('w_who')}</p>
    {guess && face.basis && <p className="who-basis"><b>{t('w_basis')}:</b> <Md text={face.basis} /></p>}
    <div className="who-btns">
      {guess && <><button type="button" className="who-btn yes" onClick={() => say({answer: 'yes', ...guessed})}>{t('w_yes')}</button>
        <button type="button" className="who-btn" onClick={() => say({answer: 'no', ...guessed})}>{t('w_no')}</button></>}
      <button type="button" className={`who-btn${guess ? '' : ' yes'}`} onClick={() => setAsking(true)}>{t('w_other')}</button>
      <button type="button" className="who-btn" onClick={() => say({answer: 'unknown'})}>{t('w_dunno')}</button>
      <button type="button" className="who-btn" onClick={() => say({answer: 'skip'})}>{t('w_skip')}</button>
    </div>
  </>
  return <section className={`who-row${on ? ' cur' : ''}`} data-n={k}>
    <button type="button" className="who-face" onClick={() => onShow(k)} aria-label={onRemove ? t('w_new') : `№ ${k}`}>
      <Crop p={p} box={face.box} /><b>{onRemove ? '+' : k}</b></button>
    <div>{body}{onRemove && !asking && <button type="button" className="linkbtn who-remove" onClick={onRemove}>{t('w_remove')}</button>}</div>
  </section>
}

/** «Это…»: кого уже назвали в описи — кнопками, остальных — поиском по дереву, а кого в дереве нет — словами */
function Ask({maybe, onPick, onWords, onCancel}: {maybe: {id: string; name: string}[]; onPick: (id: string) => void; onWords: (s: string) => void; onCancel: () => void}) {
  const t = useT(), people = tree(), [words, setWords] = useState('')
  const ok = () => { if (words.trim()) onWords(words.trim()) }
  return <div className="who-ask">
    {maybe.length > 0 && <><p>{t('w_maybe')}:</p>
      <div className="who-btns">{maybe.map(x => <button key={x.id} type="button" className="who-btn" onClick={() => onPick(x.id)}>{x.name}</button>)}</div></>}
    {people && <PersonSearch people={people} placeholder={t('w_find')} onPick={onPick} autoFocus={!maybe.length} />}
    <label><span>{t('w_words')}</span>
      <input type="text" value={words} maxLength={120} placeholder={t('w_words_ph')} onChange={e => setWords(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') ok() }} /></label>
    <div className="who-btns"><button type="button" className="who-btn yes" disabled={!words.trim()} onClick={ok}>{t('w_ok')}</button>
      <button type="button" className="who-btn" onClick={onCancel}>{t('w_cancel')}</button></div>
  </div>
}

/** Что, когда, где: поле уже заполнено тем, что записано, вместе с рабочими пометками, — его правят. Не меняли или стёрли — не ответ. */
function Fix({p, a, f}: {p: WhoPhoto; a?: PhotoAnswer; f: WhoAsk}) {
  const t = useT(), dispatch = useAppDispatch()
  const now = plainText(f === 'what' ? p.title : p[f]), lost = !!a?.lost.includes(f)
  const [text, setText] = useState(a?.[f] || now), shown = lost ? '' : text
  const change = (v: string) => { setText(v); dispatch(whoActions.write({id: p.id, field: f, text: v.trim() === now.trim() ? '' : v})) }
  const lose = () => { setText(now); dispatch(whoActions.lose({id: p.id, ask: f})) }
  return <div><label><span>{t(f === 'when' && p.both ? 'w_both' : `w_${f}`)}</span>
    <textarea rows={Math.min(8, Math.max(1, Math.ceil(shown.length / 36)))} maxLength={1000} value={shown} placeholder={t(`w_${f}_ph`)} onChange={e => change(e.target.value)} /></label>
    {p.ask?.includes(f) && <button type="button" className="who-btn" aria-pressed={lost} onClick={lose}>{t('w_lost')}</button>}</div>
}

function About({p, a}: {p: WhoPhoto; a?: PhotoAnswer}) {
  const t = useT(), dispatch = useAppDispatch()
  return <section className="who-about">
    {(p.title || p.when || p.where) && <p className="who-basis">{t('w_fix')}</p>}
    {(p.both ? ['what', 'when'] as const : ['what', 'when', 'where'] as const).map(f => <Fix key={`${p.id}/${f}`} p={p} a={a} f={f} />)}
    <label><span>{t('w_note')}</span>
      <textarea rows={3} maxLength={4000} value={a?.comment ?? ''} onChange={e => dispatch(whoActions.write({id: p.id, field: 'comment', text: e.target.value}))} /></label>
  </section>
}
