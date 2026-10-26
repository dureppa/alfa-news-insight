# Графика приветственной страницы

Ассет: `frontend/src/assets/welcome-glass-orb.png`, 1254 × 1254, PNG с альфа-каналом.
Создан 26 октября 2026 года встроенным инструментом `image_gen` OpenAI, без CLI
и без обращения приложения к генератору. Первый запрос завершился сетевой
ошибкой; ниже промпт успешного повторного запроса. Брендовые логотипы и текст
в картинку не включены. Это декоративная иллюстрация, не официальная графика банка.

## Промпт успешной генерации

```text
A single premium photorealistic 3D smoked ruby red transparent glass sphere, isolated cutout on transparent alpha background. Fully visible centered orb, square canvas. Very dark almost black hollow center, thick glossy translucent red glass edge, luminous scarlet rim, crisp elongated curved white studio reflections on upper left, rich bright crimson internal caustics at bottom and right. High end dramatic product rendering, elegant red and black banking tech art direction. Not matte or plastic. No text, no logos, no icons, no orbit lines, no other objects, no ground or background, no cast shadows. Transparent PNG cutout for compositing in a website.
```

## Использование

`WelcomeVisual.tsx` повторно использует один и тот же ассет для центральной сферы,
спутников и обрезанных краями страницы фоновых объектов. Браузер загружает один
файл. SVG-орбиты, движущиеся световые точки, стеклянные панели, строки условной
новости и текст карточек остаются отдельными слоями HTML/CSS/SVG.
Каждое из двух колец собирается из совпадающих по геометрии и углу передней
и задней половин. Они обрезаны по общей линии горизонта; световые точки
имеют одинаковую фазу в обеих половинах своего кольца. SVG-маска плавно
снижает яркость точки на задней стороне, которая дополнительно проходит
под изображением сферы. ID масок уникальны для каждой сцены.

`welcomeMotion.ts` обновляет только локальные CSS-переменные в корне приветственной
страницы, не меняет прокрутку пользователя и не вызывает API. Пауза сохраняет
текущее положение, отключает обновления от scroll/resize и приостанавливает
бегущую строку, плавающий декор и световые точки. Смена системной настройки
уменьшенного движения учитывается без перезагрузки. Дубликат бегущей строки
скрыт от скринридеров. Все изображения имеют пустой `alt` и живут внутри `aria-hidden`.
При выключенном JavaScript анимации по умолчанию приостановлены.

## Фотографии команды

Пять PNG предоставлены пользователем для командного блока. Исходные файлы
`Beige and Pink Modern Brand Strategy Presentation (1).png` … `(5).png`
скопированы в `frontend/src/assets/team/` без генерации, ретуши или изменения
содержимого. Порядок исходного коллажа сохранён:

1. `egor-dubovik.png` — Егор Дубовик.
2. `anna-spirina.png` — Анна Спирина.
3. `nikita-boldyrev.png` — Никита Болдырев.
4. `olga-lukyanenko.png` — Ольга Лукьяненко.
5. `vsevolod-kovalev.png` — Всеволод Ковалев.

Это фотографии участников, а не стоковые или сгенерированные портреты.
Роли и 4 курс заданы пользователем. Вузы, направления обучения и почты перенесены
из предоставленного примера; подписи лежат в `copy.ts`. Почты оформлены как
`mailto:`. Ссылки на Telegram и другие личные профили не добавлены.

[Контракт фронтенда](README.md) · [Карта документации](../README.md).
