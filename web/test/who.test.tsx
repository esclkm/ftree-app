// @vitest-environment happy-dom
// «Кто на фото?» — настоящими нажатиями: ответы, отметка пропущенного лица, память после закрытия страницы, предпросмотр и отправка
// подставному серверу. Люди вымышленные.
import {act} from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {Provider} from 'react-redux'
import {MemoryRouter, Route, Routes} from 'react-router'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import type {WhoFile} from '../src/data/schema.gen'
import type {Payload} from '../src/app/notes/outbox'
import {FamilyPhotos, WhoList, WhoPage} from '../src/app/pages/Who'
import {type AppStore, makeStore} from '../src/app/store'
import {isSent, toNote} from '../src/app/who/answers'
import {boxAt, HANDLES, pull, span} from '../src/app/who/box'
import {provide} from '../src/data'
import {treeFromIndex} from '../src/app/fromIndex'
import {newStore} from './store'

const index = inject('sampleIndex'), [anna, ivan, maria] = index.people.filter(p => !p.unknown)
const pair: WhoFile['photos'][number] = {id: '0a1b2c3d', old: ['77777777'], url: '/media/l/a.jpg', thumb: '/media/s/a.jpg', w: 1000, h: 500, title: 'Двое на скамье', when: 'около 1968', state: 'guess', collection: 'aaaaaaaa', ask: ['where'],
  people: [{n: 1, box: [0.1, 0.2, 0.2, 0.4], status: 'guess', person: anna.id, basis: 'по платью'}, {n: 2, box: [0.6, 0.2, 0.7, 0.4], status: 'unknown'}], others: [ivan.id]}
const crowd: WhoFile['photos'][number] = {id: '11111111', url: '/media/l/b.jpg', thumb: '/media/s/b.jpg', w: 800, h: 600, state: 'todo', people: [{n: 1, box: [0.1, 0.1, 0.2, 0.2], status: 'unknown'}]}

const solved: WhoFile['photos'][number] = {id: '22222222', url: '/media/c.jpg', thumb: '/media/s/c.jpg', w: 800, h: 600, state: 'done', title: 'Свадьба', when: '1970', collection: 'bbbbbbbb',
  people: [{n: 1, box: [0.1, 0.1, 0.2, 0.2], status: 'known', person: anna.id}, {n: 2, box: [0.5, 0.1, 0.6, 0.2], status: 'skip'}]}
const collections = [{id: 'aaaaaaaa', title: 'Альбом Дубовых'}, {id: 'bbbbbbbb', title: 'Альбом Ясеневых'}]

let photos: WhoFile['photos'], root: Root, posted: Payload[], me: object, store: AppStore, reply: () => Response | Promise<Response>
const json = (x: object, status = 200) => new Response(JSON.stringify(x), {status, headers: {'content-type': 'application/json'}})
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  Element.prototype.scrollIntoView = () => {}
  localStorage.clear()
  sessionStorage.clear()
  provide({dict: inject('sampleUi').i18n, icons: inject('sampleUi').icons})
  posted = []
  photos = [pair, crowd]
  reply = () => json({sent: true}, 201)
  me = {on: true, google: true, who: 'linked', mail: 'anna@example.com'}
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url.startsWith('/data/index.json')) return json(index)
    if (url.startsWith('/data/who.json')) return json({schema: 'who/1', collections, photos, done: [solved]})
    if (url !== '/api/notes') return json({}, 404)
    if (init?.method !== 'POST') return json(me)
    posted.push(JSON.parse(String(init.body)))
    return reply()
  }))
})
afterEach(() => { act(() => root.unmount()); document.body.innerHTML = ''; vi.unstubAllGlobals(); vi.restoreAllMocks() })

async function mount(at: string) {
  localStorage.setItem('lang', 'ru')
  store = newStore(makeStore)
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root.render(<Provider store={store}><MemoryRouter initialEntries={[at]}><Routes>
    <Route path="/ru/who" element={<WhoList />} /><Route path="/ru/who/:id" element={<WhoPage />} /><Route path="/ru/gallery/family" element={<FamilyPhotos />} /></Routes></MemoryRouter></Provider>))
  await vi.waitFor(() => expect(document.querySelector('.who')).toBeTruthy())
}
const reopen = async (at: string) => { act(() => root.unmount()); document.body.innerHTML = ''; await mount(at) }
const row = (k: string) => document.querySelector<HTMLElement>(`.who-row[data-n="${k}"]`)!
const press = async (where: ParentNode, text: string) => {
  const b = [...where.querySelectorAll<HTMLElement>('button, a')].find(x => x.textContent === text)
  expect(b, text).toBeTruthy()
  await act(async () => b!.click())
}
async function type(x: Element | null, text: string) {
  const proto = x instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(x, text)
    x!.dispatchEvent(new Event('input', {bubbles: true}))
  })
}
const PAGE = '/ru/who/0a1b2c3d'
const layer = () => document.querySelector<HTMLElement>('.who-draw')!
/** Включить отметку; снимок на экране — width × width/2 точек от левого верхнего угла (left, top) */
async function marking(width = 1000, left = 0, top = 0) {
  await press(document, 'Отметить ещё одного человека')
  vi.spyOn(layer(), 'getBoundingClientRect').mockReturnValue({left, top, width, height: width / 2} as DOMRect)
}
const pointer = (type: string, [clientX, clientY]: number[], on: Element = layer(), more: PointerEventInit = {}) =>
  act(async () => { on.dispatchEvent(new PointerEvent(type, {bubbles: true, cancelable: true, clientX, clientY, pointerId: 1, pointerType: 'mouse', ...more})) })
async function drag(from: number[], to: number[], on?: Element, more?: PointerEventInit) {
  await pointer('pointerdown', from, on, more)
  await pointer('pointermove', to, layer(), more)
  await pointer('pointerup', to, layer(), more)
}
const drawn = () => { const s = document.querySelector<HTMLElement>('.who-box')?.style; return s && [s.left, s.top, s.width, s.height].map(v => Math.round(parseFloat(v) * 100) / 100) }
const grip = (g: string) => document.querySelector(`.who-grip.${g}`)!
/** Снимки с ответами, которые ещё не ушли */
const unsent = () => Object.entries(store.getState().who).filter(([, a]) => !isSent(a)).map(([id]) => id)
const added = () => store.getState().who[pair.id]?.added.map(x => x.box)

describe('страница снимка', () => {
  it('догадка с опорой; «Да», «может быть, это», слова — и всё помнится после закрытия', async () => {
    await mount(PAGE)
    expect(row('1').textContent).toContain(`Это ${anna.names.ru}?`)
    expect(row('1').textContent).toContain('по платью')
    await press(row('1'), 'Да')
    await press(row('2'), ivan.names.ru)
    await reopen(PAGE)
    expect(row('1').querySelector('.who-ok')!.textContent).toBe(anna.names.ru)
    expect(row('2').querySelector('.who-ok')!.textContent).toBe(ivan.names.ru)
    await press(row('2'), 'Изменить')
    await type(row('2').querySelector('.psearch input'), 'Зина, соседка')
    const words = [...row('2').querySelectorAll('.psearch-list li')].at(-1)!
    expect(words.textContent).toBe('Записать словами: «Зина, соседка»')
    await act(async () => { words.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, cancelable: true})) })
    expect(store.getState().who[pair.id].people[2]).toEqual({answer: 'is', label: 'Зина, соседка'})
  })
  it('«Нет» — и сразу можно сказать, кто это', async () => {
    await mount(PAGE)
    await press(row('1'), 'Нет')
    expect(row('1').textContent).toContain(`нет, это не ${anna.names.ru}`)
    await press(row('1'), ivan.names.ru)
    expect(store.getState().who[pair.id].people[1]).toEqual({answer: 'is', person: ivan.id, label: ivan.names.ru})
  })
  it('отметить пропущенное лицо; снимок без ответов из памяти уходит', async () => {
    await mount(PAGE)
    await marking()
    await drag([400, 250], [402, 251])
    await press(document, 'Готово')
    const [added] = store.getState().who[pair.id].added
    expect(added.box[0]).toBeLessThan(0.4)
    expect(added.box[2]).toBeGreaterThan(0.4)
    expect(toNote(pair, store.getState().who[pair.id], 'ru')).toBeNull()  // отметка без ответа — отправлять нечего
    await press(row('+0'), 'Не знаю')
    expect(toNote(pair, store.getState().who[pair.id], 'ru')!.who!.people).toEqual([{n: null, box: added.box, answer: 'unknown', person: undefined, label: undefined}])
    await press(row('+0'), 'Убрать отметку')
    expect(store.getState().who).toEqual({})
  })
  it('случайный человек и «уже не узнать»: слова вместо «не узнать» снимают его', async () => {
    await mount(PAGE)
    await press(row('2'), 'Случайный человек')
    const lost = [...document.querySelectorAll('.who-about button')]
    expect(lost.map(x => x.textContent)).toEqual(['Уже не узнать'])  // спрашиваем только «где»: «когда» известно
    await press(document.querySelector('.who-about')!, 'Уже не узнать')
    const out = () => toNote(pair, store.getState().who[pair.id], 'ru', 'Альбом Дубовых')!.who!
    expect(out()).toMatchObject({people: [{n: 2, answer: 'skip'}], lost: ['where'], where: '', collection: 'Альбом Дубовых'})
    // поле заполнено тем, что записано: пока не поправили — это не ответ
    const [, when, where] = document.querySelectorAll<HTMLTextAreaElement>('.who-about textarea')
    expect(when.value).toBe('около 1968')
    await type(when, 'лето 1968')
    expect(out()).toMatchObject({when: 'лето 1968', what: ''})
    await type(when, 'около 1968')
    expect(out().when).toBe('')
    await type(where, 'в саду')
    expect(out()).toMatchObject({lost: [], where: 'в саду'})
  })
  it('разобранный снимок: ссылка не ведёт в пустоту — кто на нём и дорога в галерею', async () => {
    await mount('/ru/who/22222222')
    expect(document.querySelector('.who-form')).toBeNull()
    expect(document.querySelector('.who')!.textContent).toContain('Снимок распознан')
    expect(document.querySelector('.who-solved ul')!.textContent).toBe(anna.names.ru)
    expect(document.querySelector('.who-solved a.btn')!.getAttribute('href')).toBe('/ru/gallery/family?c=bbbbbbbb')
  })
  it('без имени: одно нажатие на имя — ответ; названного больше не предлагаем; поле само клавиатуру не открывает', async () => {
    await mount(PAGE)
    const names = (k: string) => [...row(k).querySelectorAll('.who-btn.name')].map(x => x.textContent)
    expect(names('2')).toEqual([anna.names.ru, ivan.names.ru])  // догадка о соседе — тоже имя: их могли перепутать
    expect(names('1')).toEqual([ivan.names.ru])  // о ней самой уже спрашиваем «Да / Нет»
    expect(document.activeElement).toBe(document.body)
    expect(row('2').textContent).not.toContain('Это…')
    await press(row('2'), ivan.names.ru)
    expect(store.getState().who[pair.id].people).toEqual({2: {answer: 'is', person: ivan.id, label: ivan.names.ru}})
    expect(names('1')).toEqual([])
    await press(row('1'), 'Нет')
    await press(row('2'), 'Изменить')
    expect(names('2')).toEqual([anna.names.ru, ivan.names.ru])
  })
  it('поиск по дереву: Enter — найденный человек, стрелка вниз до конца — свои слова', async () => {
    provide({tree: treeFromIndex(index)})
    await mount(PAGE)
    const find = () => row('2').querySelector<HTMLInputElement>('.psearch input')!
    const key = (k: string) => act(async () => { find().dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true})) })
    await type(find(), maria.names.ru)
    await key('Enter')
    expect(store.getState().who[pair.id].people[2]).toMatchObject({answer: 'is', person: maria.id})
    await press(row('2'), 'Изменить')
    await type(find(), maria.names.ru)
    for (let i = 0; i < 10; i++) await key('ArrowDown')
    await key('Enter')
    expect(store.getState().who[pair.id].people[2]).toEqual({answer: 'is', label: maria.names.ru})
    provide({tree: undefined})
  })
  it('рамка: протянул — видна, пока тянешь; тянется за угол и сторону, двигается целиком; «Готово» — отметка', async () => {
    await mount(PAGE)
    await marking()
    await pointer('pointerdown', [500, 300])
    await pointer('pointermove', [400, 100])  // вверх и влево — тоже можно
    expect(drawn()).toEqual([40, 20, 10, 40])
    await pointer('pointerup', [400, 100])
    expect(added()).toBeUndefined()  // ещё не отметка
    await drag([500, 300], [600, 350], grip('se'))
    expect(drawn()).toEqual([40, 20, 20, 50])
    await drag([400, 200], [300, 480], grip('edge.w'))  // сторона двигается только поперёк себя
    expect(drawn()).toEqual([30, 20, 30, 50])
    await drag([450, 200], [500, 250], document.querySelector('.who-box')!)
    expect(drawn()).toEqual([35, 30, 30, 50])
    await press(document, 'Готово')
    expect(added()).toEqual([[0.35, 0.3, 0.65, 0.8]])
    expect(layer()).toBeNull()
  })
  it('рамка: край снимка, увеличение, щелчок, палец, «Отмена»', async () => {
    await mount(PAGE)
    await press(document, '+ Крупнее')
    await marking(1600, -300, -100)  // увеличен и прокручен
    await drag([500, 300], [5000, 5000])
    expect(drawn()).toEqual([50, 50, 50, 50])
    await drag([700, 400], [-5000, -5000], document.querySelector('.who-box')!)
    expect(drawn()).toEqual([0, 0, 50, 50])
    await press(document, 'Отмена')
    expect(store.getState().who).toEqual({})
    await marking(300)  // телефон: лицо — 30 точек, рамка по щелчку — 72, чтобы за неё взяться пальцем
    const touch = {pointerType: 'touch', pointerId: 7}
    await drag([150, 75], [152, 76], undefined, touch)
    expect(drawn()![2]).toBe(24)
    await pointer('pointerdown', [10, 10], layer(), touch)
    await pointer('pointerdown', [200, 100], layer(), {...touch, pointerId: 8})  // второй палец рамку не ломает
    await pointer('pointermove', [299, 149], layer(), {...touch, pointerId: 8})
    await pointer('pointermove', [160, 85], layer(), touch)
    expect(drawn()!.slice(2)).toEqual([50, 50])
    await pointer('pointercancel', [160, 85], layer(), touch)
    expect(drawn()![2]).toBe(24)  // звонок посреди жеста — рамка прежняя
    await drag([30, 30], [30, 30], undefined, touch)  // щелчок в другом месте переносит рамку, размер тот же
    expect(drawn()).toEqual([0, 0, 24, drawn()![3]])
  })
  it('рамка с клавиатуры', async () => {
    await mount(PAGE)
    await marking()
    expect(document.activeElement).toBe(layer())
    const key = (k: string, shiftKey = false) => act(async () => { layer().dispatchEvent(new KeyboardEvent('keydown', {key: k, shiftKey, bubbles: true, cancelable: true})) })
    await key('Enter')
    const was = drawn()!
    await key('ArrowRight')
    await key('ArrowDown', true)
    expect(drawn()).toEqual([was[0] + 2, was[1], was[2], was[3] + 2])
    await key('Enter')
    expect(added()).toHaveLength(1)
    await marking()
    await key('Escape')
    expect(layer()).toBeNull()
  })
  it('вырезка лица у вытянутой рамки: вся рамка внутри, середина на месте', async () => {
    await mount(PAGE)
    await marking()
    await drag([400, 50], [500, 450])  // 100 × 400 точек снимка 1000 × 500
    await press(document, 'Готово')
    const s = row('+0').querySelector<HTMLElement>('.who-crop')!.style, k = 72 / (400 * 1.6)
    expect(s.backgroundSize.split(' ').map(parseFloat)).toEqual([expect.closeTo(1000 * k, 1), expect.closeTo(500 * k, 1)])
    expect(s.backgroundPosition.split(' ').map(parseFloat)).toEqual([expect.closeTo(36 - 450 * k, 1), expect.closeTo(36 - 250 * k, 1)])
  })
  it('рамка в долях: ни одно движение не выводит за край и не делает её тоньше наименьшей', () => {
    const min = [0.05, 0.1], ok = (b: number[]) => b[0] >= 0 && b[1] >= 0 && b[2] <= 1 && b[3] <= 1 && b[2] - b[0] > 0.0499 && b[3] - b[1] > 0.0999
    for (const g of [...HANDLES, 'move'] as const) for (const x of [-2, 0.3, 2]) for (const y of [-2, 0.3, 2]) expect(ok(pull([0.4, 0.4, 0.6, 0.6], g, x, y, min)), `${g} ${x} ${y}`).toBe(true)
    for (const a of [[0, 0], [1, 1], [0.5, 0.5]]) for (const b of [[0, 0], [1, 1], [0.51, 0.5], [3, -3]]) expect(ok(span(a, b, min)), `${a} ${b}`).toBe(true)
  })
  it('рамка отметки не выходит за край', () => {
    for (const [x, y] of [[0, 0], [1, 1], [0.5, 0.99]]) {
      const b = boxAt({people: [], w: 400, h: 3000}, x, y)
      expect(b.every(v => v >= 0 && v <= 1) && b[0] < b[2] && b[1] < b[3], String(b)).toBe(true)
    }
  })
  it('старый адрес: кадр теперь под другим номером', async () => {
    await mount('/ru/who/77777777')
    expect(document.querySelector('.who-title')?.textContent).toContain('Двое')
  })
  it('нет такого снимка', async () => {
    localStorage.setItem('lang', 'ru')
    store = newStore(makeStore)
    root = createRoot(document.body.appendChild(document.createElement('div')))
    await act(async () => root.render(<Provider store={store}><MemoryRouter initialEntries={['/ru/who/ffffffff']}><Routes><Route path="/ru/who/:id" element={<WhoPage />} /></Routes></MemoryRouter></Provider>))
    await vi.waitFor(() => expect(document.querySelector('.status')?.textContent).not.toContain('…'))
    expect(document.querySelector('.who-form')).toBeNull()
  })
})

const bar = () => document.querySelector<HTMLElement>('.who-bar')!
const buttons = () => [...bar().querySelectorAll<HTMLElement>('.who-bar-do > *')].map(x => x.textContent || x.getAttribute('aria-label'))
const title = () => document.querySelector('.who-title')!.textContent

describe('полоса под снимком', () => {
  const other = {[crowd.id]: {people: {1: {answer: 'unknown'}}, added: []}}
  const main = () => bar().querySelector<HTMLElement>('.yes')?.textContent
  const sendAll = (n: number) => [...bar().querySelectorAll<HTMLButtonElement>('button')].find(x => x.textContent === `Отправить всё (${n})`)!
  it('ответа нет — «Пропустить»; есть ответ, рамка или правка поля — «Готово, следующий снимок», и оно ничего не отправляет', async () => {
    await mount(PAGE)
    expect(buttons()).toEqual(['Пропустить снимок'])
    await press(row('1'), 'Да')
    expect(bar().textContent).toContain('Отмечено 1 из 2 · сохранено на этом устройстве')
    expect(buttons()).toEqual(['Отправить всё (1)', 'Готово, следующий снимок'])
    expect(main()).toBe('Готово, следующий снимок')
    await press(row('1'), 'Изменить')
    expect(buttons()).toEqual(['Пропустить снимок'])
    await type(document.querySelectorAll('.who-about textarea')[1], 'лето 1967')
    expect(main()).toBe('Готово, следующий снимок')
    await press(bar(), 'Готово, следующий снимок')
    expect(title()).toContain('Снимок без подписи')
    expect(posted).toHaveLength(0)
    expect(buttons()).toEqual(['Предыдущий', 'Отправить всё (1)', 'Ко всем снимкам'])  // здесь ответа нет, но неотправленное есть
    expect(main()).toBeUndefined()
    await act(async () => { store.dispatch({type: 'who/mark', payload: {id: crowd.id, box: [0.5, 0.5, 0.6, 0.6]}}) })
    expect(bar().textContent).toContain('Отмечено 0 из 2')
    expect(bar().textContent).toContain('Скажите, кто в новой рамке')
    expect(buttons()).toEqual(['Предыдущий', 'Отправить всё (1)', 'Ко всем снимкам'])  // рамка без имени не считается
    expect(main()).toBe('Ко всем снимкам')
  })
  it('«Отправить всё»: оба снимка одной отправкой, снимок тот же; второе нажатие подряд не отправляет', async () => {
    localStorage.setItem('who-answers', JSON.stringify(other))
    await mount(PAGE)
    await press(row('1'), 'Да')
    let ok = (_: Response) => {}
    reply = () => new Promise(r => { ok = r })
    const button = sendAll(2)
    await act(async () => { button.click(); button.click() })
    expect(button.disabled).toBe(true)
    await act(async () => button.click())
    expect(posted).toHaveLength(1)
    expect(posted[0].notes.map(n => n.id)).toEqual([pair.id, crowd.id])
    await act(async () => ok(json({sent: true}, 201)))
    expect(title()).toContain('Двое')
    expect(bar().textContent).toContain('Отправлено снимков: 2. Спасибо!')
    expect(unsent()).toEqual([])
    expect(buttons()).toEqual(['Ко всем снимкам'])  // следующий тоже отправлен
  })
  it('ответили ещё, пока отправка шла: новый ответ остаётся', async () => {
    localStorage.setItem('who-answers', JSON.stringify(other))
    await mount(PAGE)
    await press(row('1'), 'Да')
    let ok = (_: Response) => {}
    reply = () => new Promise(r => { ok = r })
    await act(async () => sendAll(2).click())
    await press(row('2'), 'Не знаю')
    await act(async () => ok(json({sent: true}, 201)))
    expect(unsent()).toEqual([pair.id])
    expect(document.querySelector('.who')!.textContent).not.toContain('ждёт разбора')
    expect(Object.keys(store.getState().who[pair.id].people)).toEqual(['1', '2'])
    expect(sendAll(1).disabled).toBe(true)
  })
  it('пока отправлялось, перешёл дальше и ответил там — тот ответ цел; ушёл на список — отправленное помечено', async () => {
    await mount(PAGE)
    await press(row('1'), 'Да')
    let ok = (_: Response) => {}
    reply = () => new Promise(r => { ok = r })
    await act(async () => sendAll(1).click())
    await press(bar(), 'Готово, следующий снимок')
    await press(row('1'), 'Не знаю')
    await press(document, 'Все снимки')
    await act(async () => ok(json({sent: true}, 201)))
    expect(unsent()).toEqual([crowd.id])
    expect([...document.querySelectorAll('.who-tile .who-done')].map(x => x.textContent)).toEqual(['Отправлено', 'Ваших ответов: 1'])
  })
  it('лимит идёт: отправка погашена, сказано сколько ждать, переход работает; помнит и после закрытия; с другой почтой не ждём', async () => {
    await mount(PAGE)
    await press(row('1'), 'Да')
    await act(async () => sendAll(1).click())
    await press(row('1'), 'Изменить')
    await press(row('1'), 'Нет')
    const waits = () => {
      expect(bar().textContent).toContain('Следующая отправка через 15 мин, ответы сохранены')
      expect(sendAll(1).disabled).toBe(true)
    }
    waits()
    await press(bar(), 'Готово, следующий снимок')
    expect(title()).toContain('Снимок без подписи')
    waits()
    await reopen(PAGE)
    waits()
    expect(localStorage.getItem('send-wait')).not.toContain('anna')
    me = {on: true, google: true, who: 'linked', mail: 'ivan@example.com'}
    await reopen(PAGE)
    expect(sendAll(1).disabled).toBe(false)
    me = {on: true, google: true, who: 'linked', mail: 'anna@example.com'}
    const later = Date.now() + 15 * 60_000 + 1000
    vi.spyOn(Date, 'now').mockReturnValue(later)
    await reopen(PAGE)
    expect(sendAll(1).disabled).toBe(false)
  })
  it('ожидание не гасит отправку со списка: решает сервер, как и с заметками', async () => {
    await mount(PAGE)
    await press(row('1'), 'Да')
    await act(async () => sendAll(1).click())
    await press(row('1'), 'Изменить')
    await press(row('1'), 'Нет')
    await reopen('/ru/who')
    await press(document, 'Посмотреть и отправить')
    await act(async () => document.querySelector<HTMLElement>('dialog footer button')!.click())
    expect(posted).toHaveLength(2)
  })
  it('больше, чем сервер берёт за раз: уходит 50, остальные целы и сказано сколько; со списка — так же', async () => {
    photos = Array.from({length: 120}, (_, i) => ({...crowd, id: String(10000000 + i)}))
    localStorage.setItem('who-answers', JSON.stringify(Object.fromEntries(photos.map(p => [p.id, other[crowd.id]]))))
    await mount(`/ru/who/${photos[0].id}`)
    await act(async () => sendAll(120).click())
    expect(posted[0].notes).toHaveLength(50)
    expect(bar().textContent).toContain('Отправлено снимков: 50. Спасибо!')
    expect(bar().textContent).toContain('Не поместилось в одну отправку: 70')
    expect(sendAll(70).disabled).toBe(true)
    await reopen('/ru/who')
    await act(async () => { await new Promise(r => setTimeout(r, 50)) })
    await press(document, 'Посмотреть и отправить')
    await act(async () => document.querySelector<HTMLElement>('dialog footer button')!.click())
    expect(document.querySelector('.send-status')!.textContent).toContain('Не поместилось в одну отправку: 20')
    expect(unsent()).toHaveLength(20)
    expect(new Set([...posted.flatMap(x => x.notes.map(n => n.id)), ...unsent()]).size).toBe(120)
  })
  it('«дальше» — по отбору со списка', async () => {
    await mount(`${PAGE}?c=aaaaaaaa`)  // в этой коллекции снимок один
    expect(buttons()).toEqual(['Ко всем снимкам'])
    expect(bar().querySelector('a')!.getAttribute('href')).toBe('/ru/who?c=aaaaaaaa')
  })
  it('не ушло: ответ цел, причина видна, снимок тот же; отказ по лимиту — ждать, сколько сказал сервер', async () => {
    reply = () => json({error: 'failed'}, 502)
    await mount(PAGE)
    await press(row('1'), 'Да')
    await act(async () => sendAll(1).click())
    expect(bar().querySelector('[role=alert]')!.textContent).toContain('Не отправлено')
    expect(title()).toContain('Двое')
    expect(store.getState().who[pair.id].people[1].answer).toBe('yes')
    expect(main()).toBe('Готово, следующий снимок')
    reply = () => json({error: 'limit', seconds: 600}, 429)
    await act(async () => sendAll(1).click())
    expect(bar().textContent).toContain('через 10 мин')
    expect(sendAll(1).disabled).toBe(true)
    expect(store.getState().who[pair.id]).toBeTruthy()
  })
  it('не вошёл: «Войти и отправить всё» ведёт обратно на этот же снимок, ответы целы', async () => {
    me = {on: true, google: true, who: 'none', mail: null}
    await mount(`${PAGE}?f=guess`)
    await press(row('1'), 'Да')
    const link = bar().querySelector<HTMLAnchorElement>('a[href^="/login"]')!
    expect(link.textContent).toBe('Войти и отправить всё (1)')
    expect(link.getAttribute('href')).toBe(`/login/google?back=${encodeURIComponent(`${PAGE}?f=guess`)}`)
    me = {on: true, google: true, who: 'linked', mail: 'anna@example.com'}
    await reopen(`${PAGE}?f=guess`)
    expect(bar().textContent).toContain('Отмечено 1 из 2')
    expect(bar().textContent).toContain('anna@example.com')
    expect(sendAll(1).disabled).toBe(false)
  })
  it('отправка не настроена — одна строка и переход, ответы целы', async () => {
    me = {on: false, google: false, who: 'none', mail: null}
    await mount(PAGE)
    await press(row('1'), 'Да')
    expect(bar().textContent).toContain('Отправка сейчас не работает')
    expect(buttons()).toEqual(['Готово, следующий снимок'])
    await press(bar(), 'Готово, следующий снимок')
    expect(title()).toContain('Снимок без подписи')
    expect(store.getState().who[pair.id]).toBeTruthy()
  })
  it('принятый ответ: галочка и имя, без «Это …?» и «вероятно»; пока обводят — главная кнопка «Готово», полосы нет', async () => {
    await mount(PAGE)
    await press(row('1'), 'Да')
    expect(row('1').querySelector('.who-ok')!.textContent).toBe(anna.names.ru)
    expect(row('1').querySelector('.who-ok svg')).toBeTruthy()
    expect(row('1').querySelector('.who-say')!.textContent).toBe(`${anna.names.ru}Изменить`)
    await press(document, 'Отметить ещё одного человека')
    expect(document.querySelector<HTMLElement>('.who-dock')!.hidden).toBe(true)
    await press(document, 'Отмена')
    expect(document.querySelector<HTMLElement>('.who-dock')!.hidden).toBe(false)
  })
})

describe('отправленный ответ', () => {
  const sendAll = () => act(async () => [...bar().querySelectorAll<HTMLButtonElement>('button')].find(x => x.textContent!.startsWith('Отправить всё'))!.click())
  const text = () => document.querySelector('.who')!.textContent
  const again = async () => { localStorage.removeItem('send-wait'); await reopen(PAGE) }
  /** «Да» про первого, «когда» и своя рамка — и отправили */
  async function answerAndSend() {
    await mount(PAGE)
    await press(row('1'), 'Да')
    await type(document.querySelectorAll('.who-about textarea')[1], 'лето 1967')
    await act(async () => { store.dispatch({type: 'who/mark', payload: {id: pair.id, box: [0.4, 0.5, 0.5, 0.7]}}) })
    await act(async () => { store.dispatch({type: 'who/sayAdded', payload: {id: pair.id, i: 0, said: {answer: 'is', label: 'Соседка'}}}) })
    await sendAll()
  }
  it('остаётся целиком и после закрытия: дата, галочки, рамка, поля; к отправке ничего нет; на плитке — «Отправлено»', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(new Date(2026, 11, 26, 12).getTime())
    await answerAndSend()
    await reopen(PAGE)
    expect(text()).toContain('Ответ отправлен 26.12, ждёт разбора')
    expect(row('1').querySelector('.who-ok')!.textContent).toBe(anna.names.ru)
    expect(row('+0').querySelector('.who-ok')!.textContent).toBe('Соседка')
    expect(document.querySelectorAll('.who-mark.done')).toHaveLength(2)
    expect(document.querySelectorAll<HTMLTextAreaElement>('.who-about textarea')[1].value).toBe('лето 1967')
    expect(buttons()).toEqual(['Готово, следующий снимок'])
    expect(bar().textContent).not.toContain('Отмечено')
    await reopen('/ru/who')
    expect([...document.querySelectorAll('.who-tile')].map(x => x.querySelector('.who-done')?.textContent)).toEqual(['Отправлено', undefined])
    expect(document.querySelector('.who-send b')).toBeNull()
  })
  it('изменили — снова неотправленный и уходит целиком; вернули как было — снова отправленный', async () => {
    await answerAndSend()
    await again()
    await press(row('2'), 'Не знаю')
    expect(text()).not.toContain('ждёт разбора')
    expect(buttons()).toContain('Отправить всё (1)')
    await press(row('2'), 'Изменить')
    expect(text()).toContain('ждёт разбора')
    await press(row('2'), 'Не знаю')
    await sendAll()
    expect(posted[1].notes[0].who).toMatchObject({when: 'лето 1967', people: [{n: 1, answer: 'yes'}, {n: 2, answer: 'unknown'}, {n: null, label: 'Соседка'}]})
  })
  it('стёрли отправленное — уходит «не знаю», чтобы прежнее не внесли', async () => {
    await answerAndSend()
    await again()
    await press(row('1'), 'Изменить')
    await press(row('+0'), 'Убрать отметку')
    await sendAll()
    expect(posted[1].notes[0].who!.people.map(x => [x.n, x.answer])).toEqual([[1, 'unknown'], [null, 'unknown']])
    expect(unsent()).toEqual([])
  })
  it('«дальше» пропускает отправленные, «Предыдущий» и список — нет', async () => {
    const third = {...crowd, id: '33333333', title: 'Третий'}
    photos = [pair, crowd, third]
    await mount(`/ru/who/${crowd.id}`)
    await press(row('1'), 'Не знаю')
    await sendAll()
    await reopen(PAGE)
    await press(bar(), 'Пропустить снимок')
    expect(title()).toContain('Третий')
    await act(async () => bar().querySelector<HTMLElement>('.who-prev')!.click())
    expect(title()).toContain('Снимок без подписи')
    expect(text()).toContain('ждёт разбора')
    await press(document, 'Все снимки')
    expect(document.querySelectorAll('.who-tile')).toHaveLength(3)
  })
  it('пометка исчезает сама: снимок ушёл со страницы или всё сказанное записано; записано не всё — остаётся', async () => {
    await answerAndSend()
    const face: WhoFile['photos'][number]['people'][number] = {n: 3, box: [0.41, 0.5, 0.5, 0.7], status: 'known', name: 'Соседка'}, yes = {...pair.people[0], status: 'known' as const}
    photos = [{...pair, when: 'лето 1967', people: [yes, pair.people[1]]}, crowd]
    await reopen(PAGE)
    expect(Object.keys(store.getState().who)).toEqual([pair.id])  // своей рамке имя ещё не дали
    photos = [{...pair, when: 'лето 1967', people: [yes, pair.people[1], face]}, crowd]
    await reopen(PAGE)
    expect(store.getState().who).toEqual({})
    await press(row('2'), 'Не знаю')
    localStorage.removeItem('send-wait')
    await reopen(PAGE)
    await sendAll()
    await reopen(PAGE)
    expect(Object.keys(store.getState().who)).toEqual([pair.id])  // «не знаю» записать нельзя — ждёт, пока снимок на странице
    photos = [crowd]
    await reopen('/ru/who')
    expect(store.getState().who).toEqual({})
    expect(JSON.parse(localStorage.getItem('who-answers')!)).toEqual({})
  })
  it('старые ответы без пометки — неотправленные, даже если снимок уже разобран', async () => {
    localStorage.setItem('who-answers', JSON.stringify({[pair.id]: {people: {1: {answer: 'yes', person: anna.id}}, added: []}, [solved.id]: {people: {1: {answer: 'yes'}}, added: []}}))
    await mount(PAGE)
    expect(unsent()).toHaveLength(2)
    expect(buttons()).toContain('Отправить всё (2)')
  })
})

describe('люди известны, есть вопрос о месте или дате', () => {
  const known = {...pair.people[0], status: 'known' as const}
  const at = (id: string, title: string): WhoFile['photos'][number] => ({...pair, id, title, old: undefined, state: 'place', people: [known], others: []})
  const titles = () => [...document.querySelectorAll('.who-tile b')].map(x => x.textContent)
  beforeEach(() => { photos = [pair, crowd, at('44444444', 'Двор'), at('55555555', 'Сад')] })
  it('в «Все» и в счёт не входят; отдельный отбор — последним', async () => {
    await mount('/ru/who')
    expect(titles()).toEqual(['Двое на скамье', 'Снимок без подписи'])
    expect([...document.querySelectorAll('.who-filter')].map(x => x.textContent)).toEqual(['Все 2', 'Ещё не узнаны 1', 'Есть догадка 1', 'Люди известны, есть вопрос о месте или дате 2'])
    expect(document.querySelector('.who-coll')!.textContent).toContain('Альбом Дубовых (1)')
    await act(async () => [...document.querySelectorAll<HTMLElement>('.who-filter')].at(-1)!.click())
    expect(titles()).toEqual(['Двор', 'Сад'])
    expect(document.querySelector('.who-coll')!.textContent).toContain('Альбом Дубовых (2)')
  })
  it('«дальше» и «N / M»: вопросы о людях отдельно, место и дата отдельно — и по прямой ссылке', async () => {
    const count = () => document.querySelector('.who-nav .life')!.textContent
    await mount(`/ru/who/${crowd.id}`)
    expect(count()).toBe('2 / 2')
    expect(buttons()).toEqual(['Предыдущий', 'Ко всем снимкам'])
    for (const url of ['/ru/who/44444444?f=place', '/ru/who/44444444']) {
      await reopen(url)
      expect(count()).toBe('1 / 2')
      await press(bar(), 'Пропустить снимок')
      expect(title()).toContain('Сад')
      expect(buttons()).toEqual(['Предыдущий', 'Ко всем снимкам'])
    }
  })
  it('в галерее — вместе с разобранными, со ссылкой «Подсказать место или дату»', async () => {
    await mount('/ru/gallery/family')
    expect(titles()).toEqual(['Двор', 'Сад', 'Свадьба'])
    const links = [...document.querySelectorAll('.who-suggest')]
    expect(links.map(x => [x.textContent, x.getAttribute('href')])).toEqual([['Подсказать место или дату', '/ru/who/44444444'], ['Подсказать место или дату', '/ru/who/55555555']])
  })
  it('сначала — кого спрашиваем; известные — одной строкой, «Исправить» и нажатие на рамку разворачивают; номера прежние', async () => {
    photos = [{...pair, people: [known, pair.people[1], {n: 3, box: [0.8, 0.2, 0.9, 0.4], status: 'skip'}]}, crowd]
    const rows = () => [...document.querySelectorAll<HTMLElement>('.who-row')].map(x => x.dataset.n)
    await mount(PAGE)
    expect(rows()).toEqual(['2'])
    expect(document.querySelector('.who-knowns p')!.textContent).toBe(`Уже известны: 1 — ${anna.names.ru}, 3 — случайный человек, его не узнать`)
    expect([...document.querySelectorAll('.who-mark')].map(x => x.textContent)).toEqual(['1', '2', '3'])
    await press(document, 'Исправить')
    expect(rows()).toEqual(['2', '1', '3'])
    expect(document.querySelector('.who-knowns')).toBeNull()
    await press(row('1'), 'Это не он(а)')
    await reopen(PAGE)
    expect(rows()).toEqual(['2', '1', '3'])  // ответ об известном не прячется
    await press(row('1'), 'Изменить')
    await reopen(PAGE)
    expect(rows()).toEqual(['2'])
    await act(async () => document.querySelector<HTMLElement>('[data-mark="3"]')!.click())
    expect(row('3').className).toContain('cur')
  })
  it('вопрос описи: в «Все» снимка нет, а на его странице вопрос виден', async () => {
    photos = [pair, {...at('44444444', 'Комната'), question: 'Чья комната?'}]
    await mount('/ru/who')
    expect(titles()).toEqual(['Двое на скамье'])
    await reopen('/ru/who/44444444')
    expect(document.querySelector('.who-question')!.textContent).toBe('Вопрос: Чья комната?')
  })
})

describe('список и отправка', () => {
  it('отбор и поиск по имени человека', async () => {
    await mount('/ru/who?f=guess')
    expect(document.querySelectorAll('.who-tile')).toHaveLength(1)
    await reopen(`/ru/who?q=${encodeURIComponent(ivan.names.ru)}`)
    expect([...document.querySelectorAll('.who-tile b')].map(x => x.textContent)).toEqual(['Двое на скамье'])
    await reopen('/ru/who')
    expect(document.querySelectorAll('.who-tile')).toHaveLength(2)
  })
  it('коллекция: отбор по ссылке; разобранные — в галерее по коллекциям, а в списке их нет', async () => {
    const titles = () => [...document.querySelectorAll('.who-tile b')].map(x => x.textContent)
    await mount('/ru/who?c=aaaaaaaa')
    expect(titles()).toEqual(['Двое на скамье'])
    expect(document.querySelector('.who-tile-coll')!.textContent).toBe('Альбом Дубовых')
    await reopen('/ru/who?c=bbbbbbbb')
    expect(titles()).toEqual([])
    expect(document.querySelector('.who')!.textContent).toContain('В этой коллекции все снимки разобраны')
    await reopen('/ru/gallery/family')
    expect(titles()).toEqual(['Свадьба'])
    expect(document.querySelector('.who-group')!.textContent).toBe('Альбом Ясеневых')
  })
  it('со списка уходят все отвеченные снимки разом — ровно то, что в предпросмотре; потом слать нечего', async () => {
    await mount(PAGE)
    await press(row('1'), 'Да')
    await type(document.querySelectorAll('.who-about textarea')[1], 'лето 1967')
    await reopen('/ru/who/11111111')
    await press(row('1'), 'Не знаю')
    expect(document.querySelector('.who-send')).toBeNull()  // на снимке отправка одна — полоса
    await press(document, 'Все снимки')
    await press(document, 'Посмотреть и отправить')
    const dialog = document.querySelector('dialog')!
    expect(dialog.textContent).toContain(`да, это ${anna.names.ru}`)
    expect(dialog.textContent).toContain('лето 1967')
    expect(posted).toHaveLength(0)
    await act(async () => dialog.querySelector<HTMLElement>('footer button')!.click())
    expect(posted[0].notes).toMatchObject([
      {type: 'photo', id: pair.id, page: PAGE, who: {people: [{n: 1, box: pair.people[0].box, answer: 'yes', person: anna.id, label: anna.names.ru}], when: 'лето 1967'}},
      {type: 'photo', id: crowd.id, who: {people: [{n: 1, answer: 'unknown'}]}}])
    expect(unsent()).toEqual([])
    expect(document.querySelector('.who-send b')).toBeNull()  // к отправке ничего нет
  })
  it('испорченная память не ломает страницу', async () => {
    localStorage.setItem('who-answers', '{"0a1b2c3d": {"people": 5}, "x": null}')
    await mount(PAGE)
    expect(row('1')).toBeTruthy()
  })
})
