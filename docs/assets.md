# Ресурсы интерфейса

Файлы находятся в [backend/app/static](../backend/app/static). Их можно обновлять без сборки приложения.

- Manrope Variable из `@fontsource-variable/manrope`, начертания 200–800 для кириллицы и латиницы. Лицензия находится в `fonts/Manrope-LICENSE.txt`.
- Спрайт `icons/ui.svg` содержит значки Lucide 0.468.0 и знак GitHub из Simple Icons 13.21.0 (CC0). См. `icons/Lucide-LICENSE.txt`.
- Для вкладок браузера используется [favicon.svg](../backend/app/static/icons/favicon.svg).
  Резервный вариант `favicon-32.png` (32×32) также доступен по адресу `/favicon.ico`.
  При замене обновите версии ссылок в `base.html`, `offline.html` и `sw.js`, а также версию кеша в `sw.js`.
- Иконки в манифесте PWA используют спидометр из [ui.html](../backend/app/templates/ui.html).
- Для iOS есть [отдельный векторный оригинал](../backend/app/static/icons/apple-touch-icon.svg).
  Экспортируйте его в непрозрачный PNG 180×180 под именем `apple-touch-icon.png`.
  При замене обновите версию в ссылках на иконку в `base.html` и `sw.js`.
- Alpine.js 3.17.6 и Chart.js 4.4.7 скопированы из пакетов npm. Лицензии библиотек и их зависимостей лежат в `vendor/`.

## Автомобиль на главной

[Изображение Tiguan](../backend/app/static/tiguan.webp) создано встроенным ImageGen по предоставленной фотографии и сохранено в WebP с прозрачным фоном. Плашки с примерами показаний рисуются отдельно в шаблоне главной страницы.

### Запрос для ImageGen

> Use the supplied photo as a reference for the car only. Create a new premium photorealistic automotive studio product shot of a deep Lapiz Blue metallic Volkswagen Tiguan R compact SUV, 2021 facelift, closely matching the car shown in the reference. Keep the same front three-quarter view with the front end pointing to the RIGHT, same body proportions and ride height, crisp horizontal chrome-lined VW grille with central round VW emblem, sharp bright white LED daytime running lights, gloss black lower bumper intakes, silver mirror caps, silver roof rails, tinted windows with chrome window trim, black and diamond-cut split-spoke alloy wheels with blue calipers, clean paint. Plain black front plate with no lettering. Beautifully controlled softbox highlights on the glossy saturated cobalt blue body, high contrast, realistic detail and material textures. Isolate the complete vehicle on a truly TRANSPARENT background, with a subtle soft contact shadow only underneath the tires. Landscape composition, entire car including both bumpers and wheels fully visible and filling most of the width with safe clear margins on all sides. No environment, no road, no mountains, no frame, no other elements, no people, no overlay, no typography or watermark.
