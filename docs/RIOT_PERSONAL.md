# Riot Personal Key — подача и закрытый режим ScrimOps

Проверено 28.12.2026 по [Developer Portal](https://developer.riotgames.com/docs/portal#web-apis_api-keys), [LoL developer policy](https://developer.riotgames.com/docs/lol), [General Policies](https://developer.riotgames.com/policies/general) и [API Terms](https://developer.riotgames.com/terms). Это проверка реализации, не официальное одобрение и не юридическое заключение.

## Заполнение

- Product type: **Personal**. Game: **League of Legends**. Name: **ScrimOps**.
- Standard APIs: Account-V1, Summoner-V4, League-V4, Match-V5 (детали, список матчей, таймлайн), статические данные Data Dragon. Не запрашивать Tournament API или Riot Sign On.
- Product URL, если требуется: [исходный код ScrimOps](https://github.com/san4EZzzZZZ/ScrimOps/tree/dot/riot-personal). Это ссылка на исходники, не работающий публичный сайт. Если портал требует другой вид доказательства, предоставить действительный макет/запись экрана, а не выдуманный адрес.
- Описание продукта приведено ниже. Указать собственные действительные контактные сведения, если форма их запрашивает. Никогда не включать API-ключ в заявку.
- Riot разрешает учебные проекты, прототипы и личные исследования; верификация домена для Personal не нужна. Одобрение и реальные права ключа определяет Riot. Нельзя открывать Riot-powered приложение всем желающим, включая открытый бета-тест.

## Product description (English draft)

ScrimOps is a private League of Legends analytics and esports team management application that I am developing as part of my university graduation project.

I am requesting a Personal API Key for private development, testing, and academic research. I intend to use Riot's official Account-v1, Summoner-v4, League-v4 and Match-v5 APIs to retrieve player profiles by Riot ID and analyze completed public matches. The application calculates aggregate champion statistics and tier lists separately for Ranked Solo/Duo and ARAM, with patch and region filters and, for ranked matches, role and rank filters. Sample sizes are displayed alongside the statistics. ARAM: Mayhem is explicitly marked unavailable and is not requested because public Match-V5 access is restricted. No Augment or Arena item win rates are provided.

The prototype also includes team management, scrim scheduling, post-match analysis, and tournament brackets for private demonstration and planning. No Riot Tournament API or RSO is requested, and real events will require applicable authorization. It does not provide in-game assistance, hidden player identities, or an alternative competitive player ranking system. API requests are rate-limited, duplicate matches are avoided, and API credentials are stored exclusively on the server.

ScrimOps will be used privately for development and evaluation of my graduation project. I will not offer public access to Riot-powered features under a Personal API Key. If I decide to launch the product publicly, I will apply for production access and obtain Riot's approval first.

## Техническая проверка

| Проверка | Реализация |
|---|---|
| Закрытая среда | Compose публикует frontend, API, БД только на 127.0.0.1. При Personal и Riot разрешены только private и loopback URL. Backend отклоняет внешний Host/Origin, cross-site и forwarding headers; внутренний Vite Docker proxy `api:8000` поддерживается. Это дополнительная защита, не замена сетевой изоляции. |
| Официальные API | Только перечисленные Standard APIs по HTTPS; нет live-client, spectator, RSO/Tournament API. Ключ не передаётся фронтенду и не хранится в Git. |
| Квоты | Общий PostgreSQL gate для API и collector: 1,3 с минимум для Personal, лимиты из headers, Retry-After, остановка после отказа ключа. 20 запросов за 1 с и 100 за 120 с — опубликованные лимиты, не целевой темп. Не запускать второй экземпляр с тем же ключом и отдельной БД. |
| Данные | Обрабатываются только разрешённые завершённые публичные очереди; нет custom/Arena. Скрытые/неподтверждённые идентификаторы не связываются с рангом; анонимные результаты чемпионов не идентифицируют игрока. Проекция ARAM не хранит PUUID. Миграция 024 очищает прежние корреляции, сохраняя исходный приватный архив для проверенных запросов удаления. |
| Игровая честность | Рейтинг чемпионов не является рейтингом игроков. Нет MMR/ELO, скрытой информации, подсказок в текущей игре, win rate аугментов или предметов Arena. Раздельные игровые режимы и выборки. |
| Турниры | Без ставок, взносов и призовых платежей. Демо доступно без ключа. Реальные турниры при Personal создаёт только оператор после проверки региональных условий; минимум 20 участников, без Riot Tournament API. |
| Юридические и privacy-границы | Видимый disclaimer Riot, условия, страница данных. В реальной закрытой среде определить ответственного владельца/контакт, цель, применимые права, срок хранения и порядок удаления; проверить применимое законодательство. Никогда не публиковать реальные игровые записи в GitHub или демонстрации. |

## После одобрения Personal

Пример для PowerShell в корне локального репозитория (не перезаписывать существующий .env):

```powershell
git fetch origin
git switch --track origin/dot/riot-personal
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

В собственном приватном .env установить:

```dotenv
GAME_PROVIDER=riot
RIOT_KEY_KIND=personal
SCRIMOPS_ACCESS=private
PUBLIC_BASE_URL=http://localhost:5173
RIOT_SHARED_INTERVAL_SECONDS=1.3
RIOT_PRODUCT_APPROVED=0
RIOT_TOURNAMENTS_AUTHORIZED=0
RIOT_PROCESSING_DISABLED=0
RIOT_API_KEY=
```

Вставить выданный Riot ключ **только в локальный .env**. Для новой базы заменить пример пароля на сильный уникальный пароль. Не менять существующие учётные данные PostgreSQL без осознанной миграции. Запускать в одной закрытой среде:

```powershell
docker compose up -d --build
Invoke-RestMethod http://127.0.0.1:8000/api/v1/lol/collector/status
```

Проверить `http://localhost:5173/#tiers`. При первом запуске реальный тир-лист пуст до накопления достаточной выборки; 401/403 означает проверить ключ, 429 — дождаться cooldown, а не переключать ключи. Ключ должен оставаться у владельца или в разрешённой ему среде хранения секретов. Не передавать аккаунт Riot, ключ, .env, пароли, реальные архивы через чат, GitHub, публичный сайт или CI.

Для постоянного сбора нужен включённый локальный компьютер либо закрытый сервер с постоянным PostgreSQL, настроенный владельцем с соответствующей безопасностью; в этой версии Personal UI/API поддерживает loopback (для удалённого просмотра возможен санкционированный локальный туннель, без публичного прокси). Не использовать публичный хостинг или общедоступный preview с Personal. При прекращении доступа остановить worker и выполнить процедуру удаления из [RIOT_COMPLIANCE.md](RIOT_COMPLIANCE.md).

Публичный Production — отдельный этап после подготовки работающего верифицируемого сайта и его юридических документов, одобрения Riot и проверки реального окружения.

### Диагностика частоты запросов

Миграция 028 добавляет сохранённые интервалы на основе заголовков `X-App-Rate-Limit` и `X-Method-Rate-Limit`, общие для API и collector. Интервалы не ослабляют прежний региональный gate или суточный бюджет. При 429 сохраняется полный региональный Retry-After; дополнительно консервативно увеличивается интервал приложения или метода. Неизвестный тип 429 также сохраняет региональную паузу. `/api/v1/lol/collector/status` возвращает `riot_pacing`: число ответов, HTTP 429 с момента миграции, последнюю категорию лимита, Retry-After и минимальный выученный интервал. Это не новый лимит Riot и не обещание ускорения. Данные не содержат URL, идентификаторов игроков или ключей; интервалы остаются действующими после рестарта. См. [официальный раздел Rate Limiting](https://developer.riotgames.com/docs/portal#web-apis_rate-limiting).

### Восстановление скорости после временных ограничений (029)

При 429 общий региональный Retry-After и действующий суточный бюджет остаются без изменений. Выросший адаптивный интервал хранится отдельно от максимального подтверждённого заголовками Riot предела. Только дополнительная задержка уменьшается на 10% за шаг после не менее 60 последовательных успешных несатурированных ответов и 30 минут без давления/предыдущего шага. При неизвестном/сервисном лимите либо отсутствии объявленного лимита метода — не менее 120 ответов и 60 минут; без подтверждённого заголовка приложения восстановление необъявленного метода не выполняется, и оно не опускается ниже удвоенного общего интервала. Ошибки и заполненные окна сбрасывают счётчик. Миграция 029 не сбрасывает накопленный интервал и начинает новый период наблюдения; данные матчей не изменяются. В `riot_pacing` добавлены `advertised_spacing_seconds`, `clean_successes`, `last_pressure_seconds_ago`, `last_recovery_seconds_ago`. Не удаляйте строки лимита и не запускайте второй независимый worker в том же регионе. Прогноз ускорения зависит от фактических успешных ответов Riot; это не гарантия полного дневного бюджета.

Документация Riot: https://developer.riotgames.com/docs/portal#web-apis_rate-limiting .
