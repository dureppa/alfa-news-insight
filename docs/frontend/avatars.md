# Аватары профиля

Профиль использует один из десяти локальных SVG в `frontend/src/assets/avatars/`.
Таблица ниже одновременно задаёт стабильный порядок `frontend/src/avatars.ts`.
Уже используемые индексы не переставлять: они сохраняются в `app.profiles.avatar_id`.
Новый профиль получает `secrets.randbelow(10)` на сервере; чтение профиля не выбирает
изображение повторно. Совпадение аватаров у разных профилей допустимо.
Старые профили и прежние API-ответы без поля используют 0.

| avatarId | Файл | Персонаж |
| --- | --- | --- |
| 0 | `robot.svg` | Бело-красный робот |
| 1 | `penguin.svg` | Пингвин в красном шарфе |
| 2 | `bear.svg` | Белый медведь в очках |
| 3 | `bull.svg` | Красный бык |
| 4 | `dog.svg` | Щенок в красной кепке |
| 5 | `fox.svg` | Лис с шейным платком |
| 6 | `astronaut.svg` | Космонавт |
| 7 | `owl.svg` | Сова в красных очках |
| 8 | `panda.svg` | Панда в наушниках |
| 9 | `star.svg` | Объёмная четырёхлучевая звезда |

## Изображения и промпты

Встроенный image_gen вернул сетевую ошибку. Пользователь явно согласовал
локальные SVG вместо PNG; итоговый набор нарисован в SVG-коде без внешнего сервиса.
Референс пользователя задаёт стиль красного стеклянного круглого аватара;
изображения созданы для проекта, это не фотографии людей.
Ниже сохранён промпт попытки генерации PNG; `[subject]` заменяется фразой
из таблицы. SVG повторяют этих персонажей, палитру, блики и орбитальное кольцо.

```text
Use case: stylized-concept. Generate ONE square profile avatar: [subject],
a clearly VISIBLE bust portrait inside/in front of a dark glass circular bubble.
Polished premium friendly 3D toy render, smiling eyes, red-white-black palette,
ivory studio highlights. Thin ruby red glass rim and one subtle glowing red
orbital ring around the bubble. Entire circular silhouette centered, occupying
86% of canvas with truly transparent padding outside. Face must be legible
at 48px. No text, no logo, no watermark. Not an empty orb. Transparent PNG.
```

| Персонаж | subject |
| --- | --- |
| Робот | cheerful small white robot, black glass face panel with two smiling scarlet crescent eyes, red ear pads and red neck |
| Пингвин | cheerful black-and-white penguin in a bright red scarf |
| Медведь | friendly white polar bear in black sunglasses with red reflective lenses |
| Бык | smiling red bull with ivory horns and a silver nose ring |
| Щенок | cheerful white puppy with grey ears, red baseball cap and black shirt with red trim |
| Лис | friendly red-orange fox with ivory muzzle and red neckerchief |
| Космонавт | cute small astronaut in a white spacesuit and red helmet with smiling dark visor |
| Сова | cute white-and-charcoal owl wearing round red glasses |
| Панда | smiling black-and-white panda wearing large red headphones |
| Звезда | glossy scarlet four-point sparkle star, soft dimensional facets |

Робот использует тот же стиль с более явным указанием `Center the robot bust
clearly VISIBLE IN FRONT of and inside a dark glass spherical bubble`.
SVG импортируются как отдельные файлы, чтобы не включать все десять картинок
в основной JavaScript-бандл. Загружается выбранный вариант. Прозрачность сохраняется. В шапке изображение декоративное с пустым alt;
подпись «Меню пользователя» остаётся у кнопки. Кнопка — круг 40 × 40 без
стандартной рамки браузера, изображение центрируется в нём. Прозрачный отступ
SVG убирается визуальным масштабированием: чёрный фон прилегает к диску аватара,
а доступная область нажатия и клавиатурный фокус сохраняются.

## Проверка

`backend/tests/test_profile_avatars.py` проверяет каждый индекс 0–9, выбор ровно
при создании, сохранение при GET/открытии новости и изоляцию разных профилей.
SQL-хранение дополнительно проверяет `test_platform_postgres.py` в отдельной БД.
`frontend/tests/avatars.test.tsx` проверяет набор, изображение в меню, повторное
открытие страницы и безопасный вариант для прежнего/неверного ID.
