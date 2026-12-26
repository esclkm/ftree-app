// Один снимок «Кто на фото?»: снимок с номерами и строка на каждого — кто это, «Да / Нет», имена, поиск, «Не знаю». Пользуются и пожилые с
// телефона: кнопки крупные, лицо вырезано рядом с вопросом, ответ сразу сохранён.
import {type CSSProperties, type ReactNode, useCallback, useEffect, useMemo, useRef, useState} from 'react'
import {Link} from 'react-router'
import {Icon} from '../../components/Icon'
import {PersonSearch} from '../../components/PersonSearch'
import {tree, type TreePerson} from '../../data'
import type {Lang} from '../../data/schema.gen'
import {nameIn, useLang, useT} from '../i18n'
import {Md} from '../Md'
import {useAppDispatch} from '../store'
import {type Lookup, useLinks} from '../useIndex'
import type {WhoAsk} from '../notes/model'
import {type PhotoAnswer, plainText, type Said, sentMarks, whoActions, withSent, type WhoFace, type WhoPhoto} from './answers'
import {type Box, round} from './box'
import {Frame} from './Frame'

// без увеличения снимок виден целиком: по ширине и по высоте экрана; прокрутка внутри рамки — только у увеличенного
const ZOOMS = [1, 1.6, 2.5, 4]
const pct = (v: number) => `${v * 100}%`
const place = (b: number[]): CSSProperties => ({left: pct(b[0]), top: pct(b[1]), width: pct(b[2] - b[0]), height: pct(b[3] - b[1])})

export function PhotoForm({p, a, sent, ix, marking, onMarking}: {p: WhoPhoto; a?: PhotoAnswer; sent?: PhotoAnswer; ix: Lookup; marking: boolean; onMarking: (on: boolean) => void}) {
  const t = useT(), lang = useLang(), dispatch = useAppDispatch()
  const [zoom, setZoom] = useState(0), [box, setBox] = useState<Box | null>(null), [cur, setCur] = useState<string | null>(null)
  const frame = useRef<HTMLDivElement>(null), rows = useRef<HTMLDivElement>(null)
  const added = a?.added ?? [], gone = sentMarks(p, sent), last = useRef(added.length)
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
  useEffect(() => () => onMarking(false), [onMarking])  // ушли со снимка посреди рамки
  const stop = () => { onMarking(false); setBox(null) }
  const done = () => { if (box) dispatch(whoActions.mark({id: p.id, box: round(box)})); stop() }
  const names = useMemo(() => namesOn(p, withSent(p, a, sent), ix, lang), [p, a, sent, ix, lang])
  const marks = [...p.people.map(f => ({k: String(f.n), label: String(f.n), box: f.box as number[], done: !!(a?.people[f.n] ?? sent?.people[f.n]), known: f.status === 'known' || f.status === 'skip'})),
    ...gone.map((x, i) => ({k: `s${i}`, label: '+', box: x.box, done: true, known: false})),
    ...added.map((x, i) => ({k: `+${i}`, label: '+', box: x.box, done: !!x.said, known: false}))]
  return <div className="who-form">
    <div className="who-view">
      <div className={`who-frame${zoom ? ' zoomed' : ''}`} ref={frame}>
        <div className={`who-pic${marking ? ' marking' : ''}`} style={{width: `calc(min(100%, (100vh - var(--who-free)) * ${p.w / p.h}) * ${ZOOMS[zoom]})`}}>
          <img src={p.url} width={p.w} height={p.h} alt={plainText(p.title)} draggable={false} />
          {marks.map(m => <button key={m.k} type="button" data-mark={m.k} style={place(m.box)} tabIndex={marking ? -1 : 0}
            className={`who-mark${m.done ? ' done' : m.known ? ' known' : ''}${cur === m.k ? ' cur' : ''}`} onClick={marking ? undefined : () => go(m.k)}><b>{m.label}</b></button>)}
          {marking && <Frame p={p} box={box} onBox={setBox} onDone={done} onCancel={stop} />}
        </div>
      </div>
      {marking && <p className="who-hint" role="status">{t(box ? 'w_mark_fit' : 'w_mark_on')}</p>}
      <div className="who-tools">
        <button type="button" className="who-btn" disabled={!zoom} onClick={() => setZoom(zoom - 1)}>− {t('w_smaller')}</button>
        <button type="button" className="who-btn" disabled={zoom === ZOOMS.length - 1} onClick={() => setZoom(zoom + 1)}>+ {t('w_bigger')}</button>
        {marking ? <><button type="button" className="who-btn" onClick={stop}><Icon name="close" />{t('w_cancel')}</button>
          <button type="button" className="who-btn yes" disabled={!box} onClick={done}><Icon name="check" />{t('w_ok')}</button></>
          : <button type="button" className="who-btn wide" onClick={() => onMarking(true)}><Icon name="add" />{t('w_mark')}</button>}
      </div>
    </div>
    <div className="who-rows" ref={rows}>
      {p.question && <p className="who-question"><b>{t('w_question')}:</b> <Md text={p.question} /></p>}
      {p.who && p.people.some(f => f.status !== 'known' && f.status !== 'skip') && <p className="who-text"><b>{t('w_known_text')}:</b> <Md text={p.who} /></p>}
      {p.people.map(f => <Row key={f.n} k={String(f.n)} p={p} face={f} said={a?.people[f.n]} sent={sent?.people[f.n]} ix={ix} names={names} on={cur === String(f.n)} onShow={show}
        onSay={said => dispatch(whoActions.say({id: p.id, n: f.n, said}))} />)}
      {gone.map((x, i) => <Row key={`s${i}`} k={`s${i}`} p={p} face={{box: x.box, status: 'unknown'}} sent={x.said} own ix={ix} names={names} on={cur === `s${i}`} onShow={show} />)}
      {added.map((x, i) => <Row key={`+${i}/${x.box.join()}`} k={`+${i}`} p={p} face={{box: x.box, status: 'unknown'}} said={x.said} ix={ix} names={names} on={cur === `+${i}`} onShow={show}
        onSay={said => dispatch(whoActions.sayAdded({id: p.id, i, said}))} onRemove={() => dispatch(whoActions.unmark({id: p.id, i}))} />)}
      <About p={p} a={a} sent={sent} />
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

interface Name {id?: string; label: string; ru: string}
const keyOf = (x: {id?: string; ru: string}) => x.id ?? x.ru
/** Кого предложить кнопками: люди из описи и догадки о соседях. Кого на этом снимке уже назвали — нет. */
function namesOn(p: WhoPhoto, a: PhotoAnswer | undefined, ix: Lookup, lang: Lang): Name[] {
  const card = (id?: string): Name[] => { const x = id && ix.people.get(id); return x ? [{id, label: nameIn(x.names, lang), ru: x.names.ru}] : [] }
  const words = (s?: string): Name[] => s ? [{label: plainText(s), ru: plainText(s)}] : []
  const said = [...Object.values(a?.people ?? {}), ...(a?.added ?? []).flatMap(x => x.said ?? [])].filter(x => x.answer === 'yes' || x.answer === 'is')
  const taken = new Set([...said.map(x => x.person ?? x.label), ...p.people.flatMap(f => f.status === 'known' && !a?.people[f.n] ? [f.person ?? plainText(f.name)] : [])])
  const all = [...p.people.filter(f => f.status === 'guess').flatMap(f => f.person ? card(f.person) : words(f.name)), ...(p.others ?? []).flatMap(id => card(id))]
  return all.filter((x, i) => !taken.has(keyOf(x)) && all.findIndex(y => keyOf(y) === keyOf(x)) === i)
}

interface RowProps {
  k: string; p: WhoPhoto; face: Omit<WhoFace, 'n' | 'box'> & {box: number[]}; said?: Said; ix: Lookup; names: Name[]; on: boolean
  sent?: Said    // уже ушло владельцу
  own?: boolean  // своя отметка, уже отправленная: менять её нечем, номера у лица ещё нет
  onShow: (k: string) => void; onSay?: (said: Said | null) => void; onRemove?: () => void
}
function Row({k, p, face, said, sent, own: mine, ix, names, on, onShow, onSay, onRemove}: RowProps) {
  const t = useT(), lang = useLang(), href = useLinks()
  const [asking, setAsking] = useState(false)  // «случайный человек» уже решено: имена — только если нажали «Это…»
  const [again, setAgain] = useState(false)    // «Изменить» у отправленного — снова вопрос
  const card = face.person ? ix.people.get(face.person) : undefined
  const guess = card ? nameIn(card.names, lang) : plainText(face.name)
  // подпись в ответе — по-русски, как в карточке: её читает владелец дерева
  const guessed = {person: card?.id, label: card?.names.ru ?? (guess || undefined)}
  const say = (x: Said | null) => { setAsking(false); setAgain(!x && !!sent); onSay?.(x) }
  const words = (x: Said) => {
    const name = x.person && ix.people.has(x.person) ? nameIn(ix.people.get(x.person)!.names, lang) : x.label ?? ''
    return (x.answer === 'yes' || x.answer === 'is') && name ? name : t(`w_out_${x.answer}`, name)
  }
  // владелец уже внёс этот ответ — показываем саму запись
  const entered = face.status === 'known' && !!sent && sent.answer !== 'no' && (sent.person ? sent.person === face.person : sent.label === plainText(face.name))
  const own = card?.id ?? guess
  const ask = (before?: ReactNode, after?: ReactNode) => <Ask before={before} after={after} names={names.filter(x => keyOf(x) !== own)} onPick={x => say({answer: 'is', person: x.id, label: x.ru})}
    onFind={id => say({answer: 'is', person: id, label: ix.people.get(id)?.names.ru})} />
  const nobody = <><button type="button" className="who-btn" onClick={() => say({answer: 'unknown'})}>{t('w_dunno')}</button>
    <button type="button" className="who-btn" onClick={() => say({answer: 'skip'})}>{t('w_skip')}</button></>
  let body: ReactNode
  if (said) body = <>
    <div className="who-taken"><p className="who-ok"><Icon name="check" />{words(said)}</p>
      <button type="button" className="who-btn" onClick={() => say(null)}>{t('w_change')}</button></div>
    {said.answer === 'no' && ask()}
  </>
  else if (sent && !again && !entered) body = <div className="who-taken">
    <p className="who-ok"><Icon name="check" /><span>{words(sent)}<small>{t('w_sent_mark')}</small></span></p>
    {!mine && <button type="button" className="who-btn" onClick={() => setAgain(true)}>{t('w_change')}</button>}</div>
  else if (face.status === 'known') body = <>
    <p className="who-name">{card ? <Link to={href.person(card.slug)}>{guess}</Link> : guess}</p>
    <div className="who-btns"><button type="button" className="who-btn" onClick={() => say({answer: 'no', ...guessed})}>{t('w_wrong')}</button></div>
  </>
  else if (face.status === 'skip') body = <>
    <p className="who-basis">{t('w_out_skip')}</p>
    {asking ? ask() : <div className="who-btns"><button type="button" className="who-btn" onClick={() => setAsking(true)}>{t('w_other')}</button></div>}
  </>
  else body = <>
    <p className="who-name">{guess ? t('w_is_it', guess) : t('w_who')}</p>
    {guess && face.basis && <p className="who-basis"><b>{t('w_basis')}:</b> <Md text={face.basis} /></p>}
    {ask(guess && <><button type="button" className="who-btn yes" onClick={() => say({answer: 'yes', ...guessed})}>{t('w_yes')}</button>
      <button type="button" className="who-btn" onClick={() => say({answer: 'no', ...guessed})}>{t('w_no')}</button></>, nobody)}
  </>
  return <section className={`who-row${on ? ' cur' : ''}`} data-n={k}>
    <button type="button" className="who-face" onClick={() => onShow(k)} aria-label={onRemove || mine ? t('w_new') : `№ ${k}`}>
      <Crop p={p} box={face.box} /><b>{onRemove || mine ? '+' : k}</b></button>
    <div className="who-say">{body}{onRemove && <button type="button" className="linkbtn who-remove" onClick={onRemove}>{t('w_remove')}</button>}</div>
  </section>
}

const FEW = 4  // имён сразу; остальные — по кнопке: на групповом снимке строк много
/** Кто это: имена — кнопками, одно нажатие — ответ; остальные — одно поле: найти в дереве или записать своими словами */
function Ask({names, before, after, onPick, onFind}: {names: Name[]; before?: ReactNode; after?: ReactNode; onPick: (x: Name) => void; onFind: (id: string) => void}) {
  const t = useT(), [all, setAll] = useState(false), shown = all || names.length <= FEW + 1 ? names : names.slice(0, FEW)
  return <div className="who-ask">
    {!!(before || after || shown.length) && <div className="who-btns">{before}{shown.map(x => <button key={keyOf(x)} type="button" className="who-btn name" onClick={() => onPick(x)}>{x.label}</button>)}
      {shown.length < names.length && <button type="button" className="who-btn" onClick={() => setAll(true)}>{t('w_more', names.length - shown.length)}</button>}{after}</div>}
    <PersonSearch people={tree() ?? NOBODY} placeholder={t('w_find')} onPick={onFind} onWords={label => onPick({label, ru: label})} wordsLabel={s => t('w_words', s)} />
  </div>
}
const NOBODY: TreePerson[] = []

/** Что, когда, где: поле уже заполнено тем, что записано, вместе с рабочими пометками, — его правят. Не меняли или стёрли — не ответ. */
function Fix({p, a, sent, f}: {p: WhoPhoto; a?: PhotoAnswer; sent?: PhotoAnswer; f: WhoAsk}) {
  const t = useT(), dispatch = useAppDispatch()
  const now = plainText(f === 'what' ? p.title : p[f]), lost = !!a?.lost.includes(f)
  const told = sent?.lost.includes(f) ? t('w_lost') : sent?.[f].trim() !== now.trim() && sent?.[f].trim()
  const [text, setText] = useState(a?.[f] || now), shown = lost ? '' : text
  const change = (v: string) => { setText(v); dispatch(whoActions.write({id: p.id, field: f, text: v.trim() === now.trim() ? '' : v})) }
  const lose = () => { setText(now); dispatch(whoActions.lose({id: p.id, ask: f})) }
  return <div><label><span>{t(f === 'when' && p.both ? 'w_both' : `w_${f}`)}</span>
    <textarea rows={Math.min(8, Math.max(1, Math.ceil(shown.length / 36)))} maxLength={1000} value={shown} placeholder={t(`w_${f}_ph`)} onChange={e => change(e.target.value)} /></label>
    {told && <Told text={told} />}
    {p.ask?.includes(f) && <button type="button" className="who-btn" aria-pressed={lost} onClick={lose}>{t('w_lost')}</button>}</div>
}

const Told = ({text}: {text: string}) => <p className="who-told"><Icon name="check" />{useT()('w_sent_was', text)}</p>

function About({p, a, sent}: {p: WhoPhoto; a?: PhotoAnswer; sent?: PhotoAnswer}) {
  const t = useT(), dispatch = useAppDispatch()
  return <section className="who-about">
    {(p.title || p.when || p.where) && <p className="who-basis">{t('w_fix')}</p>}
    {(p.both ? ['what', 'when'] as const : ['what', 'when', 'where'] as const).map(f => <Fix key={`${p.id}/${f}`} p={p} a={a} sent={sent} f={f} />)}
    <label><span>{t('w_note')}</span>
      <textarea rows={3} maxLength={4000} value={a?.comment ?? ''} onChange={e => dispatch(whoActions.write({id: p.id, field: 'comment', text: e.target.value}))} /></label>
    {sent?.comment.trim() && <Told text={sent.comment} />}
  </section>
}
