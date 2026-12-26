// Приложение: маршруты, хранилище. Загружается из main.tsx, когда данные уже переданы (data.ts, provide).
// Адреса — /<язык>/…, как у нынешних страниц, только без .html; старые ссылки перенаправляет LangRoot.
import {lazy, StrictMode, Suspense} from 'react'
import type {SiteIndex} from '../data/schema.gen'
import {api} from './api'
import {createRoot} from 'react-dom/client'
import {Provider} from 'react-redux'
import {createBrowserRouter, Navigate, type RouteObject, RouterProvider} from 'react-router'
import '../styles/main.scss'
import './app.scss'
import './notes/notes.scss'
import './who/who.scss'
import {LangRoot} from './LangRoot'
import {Status} from './Layout'
import {Oops} from './Oops'
import {AlbumPage, GalleryIndex} from './pages/Gallery'
import {Explore, ToHome} from './pages/Explore'
import {Lifelines} from './pages/Lifelines'
import {Home, People, Sources} from './pages/Lists'
import {DocPage, NotFound, PlacePage, ResearchPage, ReviewPage, SourcePage} from './pages/OtherPages'
import {TreePage} from './pages/Legacy'
import {MapPage} from './pages/MapPage'
import {PersonPage} from './pages/PersonPage'
import {NewsPage, ProgressPage} from './pages/Progress'
import {Settings} from './pages/Settings'
import {FamilyPhotos, WhoList, WhoPage} from './pages/Who'
import {makeStore} from './store'
import {Review} from './notes/Review'

const TimePage = lazy(() => import('./time/TimePage').then(m => ({default: m.TimePage})))  // скачивается, когда открыли

// все страницы — под /:lang/ (LangRoot); адрес без языка LangRoot перенаправляет
export const routes = (index: SiteIndex): RouteObject[] => [
  {path: '/', element: <LangRoot />, errorElement: <Oops />},
  {path: '/:lang', element: <LangRoot />, errorElement: <Oops />, children: [{errorElement: <Oops />, children: [  // ошибка страницы — на её месте, меню остаётся
    {index: true, element: <Home />},
    {path: 'people', element: <People />},
    {path: 'people/:slug', element: <PersonPage />},
    {path: 'places/:slug', element: <PlacePage />},
    {path: 'sources', element: <Sources />},
    {path: 'sources/next', element: <ResearchPage />},  // «Что ещё искать» — до sources/:slug
    {path: 'sources/review', element: <ReviewPage />},  // «Сверка» — возможные связи для проверки
    {path: 'sources/:slug', element: <SourcePage />},
    {path: 'docs/:id', element: <DocPage />},  // заметка проекта; старые адреса docs/<номер>.html — сюда же (LangRoot)
    {path: 'gallery', element: <GalleryIndex />},  // «Хроника»: вкладки Места / Дома / События
    {path: 'gallery/houses', element: <GalleryIndex tab="houses" />},  // до gallery/:slug
    {path: 'gallery/events', element: <GalleryIndex tab="events" />},
    {path: 'gallery/family', element: <FamilyPhotos />},  // разобранные снимки семьи, по коллекциям (Who.tsx)
    {path: 'gallery/:slug', element: <AlbumPage />},
    {path: 'tree', element: <TreePage />},
    {path: 'map', element: <MapPage />},
    {path: 'map/houses', element: <Navigate to="../gallery/houses" replace />},  // старый адрес «Домов»
    {path: 'explore', element: <ToHome />},
    {path: 'fan', element: <Explore wide />},  // крупный веер на всю ширину; ?c=<центр>&p=<выбранный>  // «Исследовать» теперь на главной; старый адрес ведёт туда
    {path: 'lifelines', element: <Lifelines />},
    {path: 'progress', element: <ProgressPage />},  // «Состояние дерева»: цифры по родам
    {path: 'news', element: <NewsPage />},  // «Что нового»: правки по дням
    {path: 'settings', element: <Settings />},  // кто я, поколения в дереве, язык
    {path: 'who', element: <WhoList />},  // «Кто на фото?»: снимки, где не все узнаны
    {path: 'who/:id', element: <WhoPage />},
    {path: 'review', element: <Review />},  // разбор фото — только в режиме заметок (notes/)
    // «Машина времени» — только если включена в ftree.toml ([site] time_machine); в меню её нет
    ...(index.time_machine ? [{path: 'time', element: <Suspense fallback={<Status state="loading" />}><TimePage /></Suspense>}] : []),
    {path: '*', element: <NotFound />},
  ]}]},
  {path: '*', element: <LangRoot />},
]

export function mount(index: SiteIndex): void {
  const store = makeStore(), router = createBrowserRouter(routes(index))
  store.dispatch(api.util.upsertQueryData('index', undefined, index))  // уже скачан — второй раз не просим
  createRoot(document.getElementById('root')!).render(
    <StrictMode><Provider store={store}><RouterProvider router={router} /></Provider></StrictMode>,
  )
}
