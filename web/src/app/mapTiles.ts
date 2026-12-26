// Подложка всех карт сайта. Адрес сайта картинкам карты нужен: без него OpenStreetMap отвечает «Access blocked»
import L from 'leaflet'

export const mapTiles = () =>
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom: 18, attribution: '&copy; OpenStreetMap', referrerPolicy: 'strict-origin'})
