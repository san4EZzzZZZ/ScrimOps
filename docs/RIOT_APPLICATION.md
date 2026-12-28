# Подготовка заявки Riot Developer Portal (черновик)

Не отправлено. Это заготовка для заполнения после входа владельца в свой аккаунт. Не вставляйте секретный ключ в описание заявки, репозиторий или фронтенд.

**Текущая рекомендация:** [сначала Personal Key для закрытого дипломного проекта](RIOT_PERSONAL.md). Ниже сохранён отдельный черновик будущей Production-заявки.

## Product name

ScrimOps

## Product description (English draft)

ScrimOps is an academic information-system project for League of Legends, focused on post-match learning and team organization. Players can search a public player profile by Riot ID and region, inspect match history, review supported public match timelines, and create personal training notes. Registered ScrimOps users can publish recruitment listings, organize team rosters, schedule scrims and participate in learning-oriented tournament brackets with organizer-defined schedules, no entry fees, no gambling, and at least twenty participants for non-demo events.

The analytics module aggregates bounded, separately scoped samples of Ranked Solo/Duo and ARAM matches. ARAM: Mayhem is unavailable from public Match-V5 and is not ingested. It presents observed champion statistics (roles, ranks and final-item build analytics only in Ranked Solo/Duo) with sample sizes and clear uncertainty labels. Historical and demonstration data are distinguished from current live data. The prototype groups observations by patch and can selectively process timelines for start items and build sequences, with transparent coverage. It is not a real-time competitive-assistance tool, does not expose hidden players, and does not create an alternate player skill rating/MMR/ELO. It is independent of Riot Games and does not claim endorsement or ownership verification.

The live profile flow resolves the current Riot ID before reusing cached data. Historical participant Riot IDs, hidden identities, custom queues, Arena and unsupported queues are not returned. Verified erasure requests have an operator-only dry-run and removal workflow. Real public tournament creation is restricted to the operator after applicable regional authorization.

A small private prototype has been developed using FastAPI, PostgreSQL and React. The demonstration uses fictional game data so the core user flow is reproducible without a Riot API key. Real Riot lookups are performed server-side only; keys are stored in the runtime environment, with caching, deduplication, bounded collection and handling of API rate limits. A production key is requested for this single product before a public launch. Application will be updated for any future RSO or other separately approved API use.

## Requested API access

- Account-V1: resolve Riot ID to PUUID; exact supported routing as documented.
- Summoner-V4 and League-V4: public profile and official rank data, sample ranked accounts.
- Match-V5 (public match IDs, match details and timeline): player history and post-game statistics.
- Data Dragon: public patch-specific assets and static game information, no secret required.
- Do not request private match, Tournament API or RSO in this first application unless prepared to meet their additional requirements. Scrim/tournament scheduling can work locally without automatic Riot lobby creation; saved Riot references are not proof of account ownership.

## Evidence to attach

- Source: https://github.com/san4EZzzZZZ/ScrimOps/tree/dot/riot-personal (compliance and data pipeline candidate).
- Desktop and mobile screenshots; ideally a short recording walking through real UI flows in the demonstration environment.
- Public prototype URL: **not yet deployed**. Supply the actual accessible URL after a separate deployment decision; never invent one. If a reviewed prototype behind access controls is accepted, provide their requested review method, not account passwords.
- Public data-handling/terms screens and Riot disclaimer are implemented. Actual owner details, contact, hosting, retention, privacy review and final review URL are still required; do not invent affiliations. See RIOT_COMPLIANCE.md.
- Describe bounded traffic: one worker per explicitly configured platform, queues and request budgets shared conservatively by broad routing cluster (no quota multiplication across platform shards). Default worker budget 50,000 requests per routing group/day, base target 50,000 matches per platform/patch and upper coverage ceiling 150,000; rollout, volume and actual rate must be adjusted to approved quotas. League-V4 pages supply observed official rank near the match, never a reconstructed historic rank or player MMR. A normal match detail provides up to ten observations; only a deterministic 5% of new matches request optional timelines. Tiers are materialized from independent background samples, not profile views, and separated by region, rank, role and the latest four observed game patches. No real key or live rate measurements have been performed.

## Key handling and launch checklist

1. Owner signs into Developer Portal themselves in a permitted secure session; no password or key in chat. Read actual available product types and form fields.
2. Personal/development key can be used for private testing only under Riot rules. Public use requires the approved production key for this product. Approval and quota are Riot decisions.
3. Prepare the actual prototype, evidence and accurate information. Show completed application to the owner before submission if it is sending a new statement or commitments on their behalf. Submit only when separately authorized.
4. Store `RIOT_API_KEY` only on the authorized host in an untracked `.env`, or in a secret manager. Keep `.env.example` blank. Do not copy key into logs, screenshots, GitHub Issues or chat. `GAME_PROVIDER=riot` enables the real path. Use HTTPS for actual requests.
5. Test with minimal authorized server-side requests and inspect status without displaying token. Observe rate limit headers and 429 `Retry-After`. Verify real data, real latency, privacy handling and error states. Rotate if exposed; public code remains independent of secret.

Official reading: [Developer Portal](https://developer.riotgames.com/docs/portal), [LoL developer policy and API guide](https://developer.riotgames.com/docs/lol), [Developer Portal Overview](https://support-developer.riotgames.com/hc/en-us/articles/22698431229203-Developer-Portal-Overview), [General policies](https://developer.riotgames.com/policies/general), [FAQ](https://developer.riotgames.com/docs/faqs).

See the [technical compliance matrix and operational gate checklist](RIOT_COMPLIANCE.md). Production approval, actual domain verification and a legal/privacy review of the real deployment remain outstanding.
