// Закрытые снимки: что отвечает хостинг, какая плитка вместо снимка, что попадает в кружок. Данные вымышленные.
import {configureStore} from '@reduxjs/toolkit'
import type {ReactNode} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import {Provider} from 'react-redux'
import {afterEach, beforeEach, describe, expect, inject, it, vi} from 'vitest'
import {notes} from '../src/app/notes/model'
import {MediaGallery} from '../src/app/pages/PersonParts'
import {askAccess, faceOf, LockedPhoto, withPrivate} from '../src/app/PrivatePhoto'
import {ui} from '../src/app/ui'
import {lookup} from '../src/app/useIndex'
import type {Media} from '../src/app/Videos'
import {provide} from '../src/data'

// страница человека тянет за собой карту и «я» — им нужен браузер ещё при загрузке
vi.hoisted(() => { vi.stubGlobal('location', {search: '', pathname: '/ru'}); vi.stubGlobal('localStorage', {getItem: () => null})
  vi.stubGlobal('document', {documentElement: {}}) })
vi.mock('../src/app/PersonMap', () => ({PersonMap: () => null}))

const open: Media = {url: '/media/a.jpg', kind: 'photo', private: false}
const closed: Media = {url: '/media/b.jpg', kind: 'photo', private: true}
const face: Media = {url: '/media/b_аватар.jpg', kind: 'photo', private: true}
const ix = lookup({schema: 'index/1', built: 'v1', start: '', divorces: {}, branches: [], people: [], places: [], sources: []})

describe('закрытые снимки', () => {
  beforeEach(() => { provide({dict: inject('sampleUi').i18n, icons: inject('sampleUi').icons}) })
  afterEach(() => { vi.unstubAllGlobals() })
  const show = (x: ReactNode, pathname = '/ru/people/anna') => {
    vi.stubGlobal('localStorage', {getItem: () => null}); vi.stubGlobal('location', {search: '', pathname})
    return renderToStaticMarkup(<Provider store={configureStore({reducer: {ui: ui.reducer, notes: notes.reducer}})}>{x}</Provider>)
  }
  const answer = (status: number) => { const f = vi.fn<typeof fetch>(async () => new Response(null, {status})); vi.stubGlobal('fetch', f); return f }

  it('вошедшему файл отдают — открыто; саму картинку вопрос не качает', async () => {
    const f = answer(200)
    expect(await askAccess('/media/b.jpg')).toBe('open')
    expect(f).toHaveBeenCalledWith('/media/b.jpg', {method: 'HEAD', credentials: 'same-origin'})
  })
  it.each([401, 403])('без входа (%i) — закрыто', async status => { answer(status); expect(await askAccess('/media/b.jpg')).toBe('locked') })
  it('нет связи — это не «закрыто»', async () => {
    vi.stubGlobal('fetch', vi.fn<typeof fetch>(async () => { throw new TypeError('offline') }))
    expect(await askAccess('/media/b.jpg')).toBe('open')
  })
  it.each([['ru', 'по паролю', 'Войти'], ['pl', 'z hasłem', 'Zaloguj się'], ['es', 'con contraseña', 'Entrar'], ['en', 'password only', 'Log in']])(
    'плитка на %s: подпись и вход с возвратом на эту страницу', (lang, label, login) => {
      const html = show(<LockedPhoto access="locked" />, `/${lang}/people/anna`)
      expect(html).toContain(label)
      expect(html).toContain(`href="/login?back=%2F${lang}%2Fpeople%2Fanna">${login}</a>`)
    })
  it('пока ответа нет — ни закрытого снимка, ни «Войти»; открытый виден сразу', () => {
    const html = show(<MediaGallery media={[closed, open]} ix={ix} title="Фото" />)
    expect(html).toContain('/media/a.jpg')
    expect(html).toContain('locked-photo')
    expect(html).not.toMatch(/b\.jpg|\/login/)
  })
  it('в сетке закрытые есть, видео нет', () => expect(withPrivate([open, closed, {...closed, kind: 'video'}])).toEqual([open, closed]))
  it('в кружок — открытое фото и закрытая вырезка, но не закрытый снимок целиком', () => {
    expect(faceOf({avatar: open, media: [open]})).toBe(open)
    expect(faceOf({avatar: face, media: [closed]})).toBe(face)
    expect(faceOf({avatar: closed, media: [closed]})).toBeUndefined()
    expect(faceOf({})).toBeUndefined()
  })
})
