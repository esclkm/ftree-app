import type {AppStore} from '../src/app/store'

declare const setImmediate: (run: () => void) => void  // из Node: окну теста не принадлежит и вместе с ним не пропадает

/** Хранилище для теста. Оно берёт requestAnimationFrame себе и может позвать его, когда окна теста уже нет: загрузчик данных будит
 *  хранилище по таймеру. Внутри нужна cancelAnimationFrame, её тогда тоже нет, и запуск тестов падает (так трижды было на GitHub).
 *  Поэтому окно здесь ни при чём, а ошибку без окна не считаем: слушать хранилище уже некому. */
export function newStore(make: () => AppStore): AppStore {
  const frame = window.requestAnimationFrame
  window.requestAnimationFrame = run => {
    setImmediate(() => { try { run(0) } catch (e) { if (typeof cancelAnimationFrame === 'function') throw e } })
    return 0
  }
  try { return make() } finally { window.requestAnimationFrame = frame }
}
