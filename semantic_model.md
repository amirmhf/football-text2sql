# Football DB — Semantic Model

**Iran Persian Gulf Pro League, season 2026-27 (1405-06)**
Source: varzesh3.com public API, snapshot taken 2026-11-01 (after matchweek 11).
Engine: SQLite. Open **read-only** (`file:football.db?mode=ro`).

| Metric | Count |
|---|---|
| Teams | 18 |
| Matches | 306 (34 matchweeks × 9) — 95 finished, 1 awarded, 3 cancelled, 207 scheduled |
| Players | 531 (names in Persian only) |
| Lineup rows | 3,945 (starters + bench) |
| Goals / Cards / Subs / Penalties / VAR | 187 / 327 / 855 / 21 / 39 |

---

## 1. Football language → tables & columns (English & Persian)

| Fan / analyst says… | Table · column / filter |
|---|---|
| competition, league, لیگ | `competition` |
| season, فصل | `season` (`name` = '2026-27', `name_jalali` = '1405-06') |
| club, team, side, تیم، باشگاه | `team` (`name` English, `name_fa` Persian, `city`) |
| fixture, game, match, result, score, بازی، مسابقه، نتیجه | `match` |
| matchweek, round, week, هفته | `match.round` (1–34) |
| date, تاریخ، زمان | `match.match_date` (YYYY-MM-DD), `match.match_date_jalali` (e.g. `1405/06/11`), `match.kickoff_local` |
| played matches, بازی‌های انجام شده / برگزار شده | `match.status = 'finished'` (95 matches; excludes scheduled, cancelled, and disciplinary awarded forfeits) |
| forfeited / disciplinary match, حکم انضباطی، ۳-۰ انضباطی | `match.status = 'awarded'` (1 match: Malavan vs Tractor, round 9) |
| cancelled / postponed, لغو شده | `match.status = 'cancelled'` |
| upcoming / future fixture, بازی‌های آینده / برنامه‌ریزی شده | `match.status = 'scheduled'` |
| home / away, host / guest, میزبان / میهمان، خانگی / بیرون از خانه | `match.home_team_id` / `match.away_team_id`, or `v_team_match.venue` (`'home'` / `'away'`) |
| final score, گل زده / خورده، نتیجه نهایی | `match.home_goals`, `match.away_goals` |
| win / draw / loss, برد / مساوی / باخت | `match.result` (`'H'`,`'D'`,`'A'`) or `v_team_match.outcome` (`'W'`,`'D'`,`'L'`) |
| points, امتیاز | Win = 3, Draw = 1, Loss = 0 (`v_standings.points`, or compute from `v_team_match.outcome`) |
| league table, standings, جدول، صدرنشین، رده‌بندی | view `v_standings` |
| referee, داور | `referee` via `match.referee_id` (NOT on `card` or `goal`) |
| stadium, venue, ورزشگاه، استادیوم | `stadium` via `match.stadium_id` |
| formation, tactical shape, آرایش، ترکیب تاکتیکی | `match.home_formation` / `match.away_formation` (for finished matches only) |
| manager, head coach, سرمربی، مربی | `coach` via `match_coach` (`match_id`, `team_id`, `coach_id`) |
| lineup, starting XI, bench, ترکیب اصلی، نیمکت، ذخیره | `lineup` (`is_starter = 1` starter, `is_starter = 0` bench) |
| position, پست بازیکن | `lineup.position` (`'GK'`,`'DF'`,`'MF'`,`'FW'`), starters only (`NULL` on bench) |
| clean sheet, کلین شیت، کلین‌شیت، بسته نگه داشتن دروازه | Starter GK (`lineup.position = 'GK' AND lineup.is_starter = 1`) whose team conceded 0 (`v_team_match.goals_against = 0`) in a `match.status = 'finished'` match |
| goal, scorer, گل، گلزن، آقای گل | `goal` (exclude `is_own_goal = 1` for player scorer rankings) |
| own goal, گل به خودی | `goal.is_own_goal = 1` (`scorer_team_id` = scorer's club; `team_id` = club that received the goal) |
| penalty, پنالتی، ضربه پنالتی | `penalty` table (`outcome IN ('scored','saved','missed')`); converted penalties are ALSO in `goal` with `is_penalty = 1` |
| yellow card, کارت زرد، اخطار | `card.card_type = 'yellow'` |
| red card, sending-off, اخراج، کارت قرمز | `card.card_type IN ('red','second_yellow')` (direct red or second yellow) |
| substitution, sub, تعویض، بازیکن تعویضی | `substitution` (`player_in_id`, `player_out_id`) |
| stoppage time, injury time, وقت اضافه | `minute = 45` or `90` + `added_time > 0` (`90+6` → `minute = 90, added_time = 6`) |
| late goals, دقایق پایانی | `goal.half = 'second_half'` and `goal.minute >= ...` (stoppage time goals have `minute = 90` + `added_time`) |
| VAR, کمک داور ویدیویی | `var_decision` (`decision`: `'goal_disallowed'`, `'penalty_awarded'`, `'penalty_cancelled'`, `'card_changed'`) |
| minutes played, دقایق بازی، بیشترین بازی | view `v_player_minutes` (regulation minutes only; `finished` matches) |

---

## 2. Teams & Derbies Directory

All 18 teams in `team`:

| `team_id` | English (`name`) | Persian (`name_fa`) | City | Common aliases |
|---|---|---|---|---|
| 1 | Zob Ahan | ذوب آهن | Isfahan | ذوب‌آهن |
| 2 | Fajr Sepasi | فجر سپاسی | Shiraz | فجر شهید سپاسی |
| 4 | Esteghlal | استقلال | Tehran | استقلال تهران، تاج |
| 6 | Persepolis | پرسپولیس | Tehran | پرسپولیس تهران |
| 9 | Foolad | فولاد | Ahvaz | فولاد خوزستان |
| 10 | Sepahan | سپاهان | Isfahan | سپاهان اصفهان |
| 11 | Paykan | پیکان | Tehran | پیکان تهران |
| 14 | Malavan | ملوان | Bandar Anzali | ملوان انزلی |
| 18 | Tractor | تراکتور | Tabriz | تراکتور تبریز، تراکتورسازی |
| 21 | Sanat Naft Abadan | صنعت نفت آبادان | Abadan | صنعت نفت |
| 37 | Nassaji Mazandaran | نساجی مازندران | Qaem Shahr | نساجی |
| 44 | Gol Gohar Sirjan | گل گهر | Sirjan | گل‌گهر سیرجان |
| 488 | Esteghlal Khuzestan | استقلال خوزستان | Ahvaz | — |
| 901630 | Kheybar Khorramabad | خیبر خرم آباد | Khorramabad | خیبر، خیبر خرم‌آباد |
| 901631 | Aluminium Arak | آلومینیوم اراک | Arak | آلومینیوم |
| 902597 | Mes Shahr-e Babak | مس شهر بابک | Shahr-e Babak | مس شهربابک |
| 902983 | Shams Azar Qazvin | شمس آذر قزوین | Qazvin | شمس آذر |
| 903039 | Chadormalu Ardakan | چادرملو اردکان | Ardakan | چادرملو |

**Common Derbies:**
- **Tehran derby / دربی تهران / شهرآورد**: `Esteghlal` vs `Persepolis`
- **Isfahan derby / دربی اصفهان**: `Sepahan` vs `Zob Ahan`
- **Khuzestan derby / دربی خوزستان**: matches between `Foolad`, `Esteghlal Khuzestan`, and `Sanat Naft Abadan`

---

## 3. Tables & Views Reference

### `match`
`match_id` (PK), `season_id`, `round` (1..34), `status` (`'scheduled' | 'finished' | 'cancelled' | 'awarded'`), `kickoff_utc`, `match_date` (Tehran YYYY-MM-DD), `match_date_jalali` (e.g. `'1405/06/11'`), `kickoff_local` (HH:MM), `home_team_id`, `away_team_id`, `home_goals`, `away_goals`, `result` (`'H' | 'D' | 'A'`), `referee_id`, `stadium_id`, `home_formation`, `away_formation`.
- `home_goals`, `away_goals`, `result` are NULL unless `status IN ('finished', 'awarded')`.
- `home_formation` and `away_formation` are populated for `'finished'` matches.

### `lineup` — PK (`match_id`, `player_id`)
`match_id`, `team_id`, `player_id`, `shirt_number`, `is_starter` (1 starter, 0 bench), `formation_line` (0 = GK ... highest = attack; NULL for bench), `position` (`'GK' | 'DF' | 'MF' | 'FW'`; NULL for bench).

### `goal`
`goal_id` (PK), `match_id`, `team_id` (team **credited** with the goal), `player_id` (scorer), `scorer_team_id` (club the scorer plays for — **differs from `team_id` on own goals**), `minute`, `added_time`, `half` (`'first_half' | 'second_half'`), `is_own_goal` (0/1), `is_penalty` (0/1).
- Invariant: for every finished match, `COUNT(goal)` per `team_id` equals `home_goals` / `away_goals`.

### `card`, `substitution`, `penalty`, `var_decision`
All share `match_id`, `team_id`, `minute`, `added_time`, `half`.
- `card`: `card_id`, `player_id`, `card_type` (`'yellow' | 'second_yellow' | 'red'`). `half` can also be `'after_full_time'`.
- `substitution`: `substitution_id`, `player_in_id`, `player_out_id`.
- `penalty`: `penalty_id`, `taker_id`, `outcome` (`'scored' | 'saved' | 'missed'`).
- `var_decision`: `var_id`, `player_id`, `decision` (`'goal_disallowed' | 'penalty_awarded' | 'penalty_cancelled' | 'card_changed'`). `team_id` is the side the event is recorded under; `player_id` may belong to the opponent.

### `match_coach` — PK (`match_id`, `team_id`)
`match_id`, `team_id`, `coach_id`. Records the head coach per match per team; several teams changed coach mid-season.

### Lookup tables
`competition`, `season`, `team`, `player` (`player_id, name_fa`), `coach` (`coach_id, name_fa`), `referee` (`referee_id, name_fa`), `stadium` (`stadium_id, name_fa`).

### Views
- `v_team_match` (`match_id, round, match_date, team_id, opponent_id, venue, goals_for, goals_against, outcome`): one row per team per counted match (`status IN ('finished','awarded')`).
- `v_standings` (`team_id, team, team_fa, played, won, drawn, lost, goals_for, goals_against, goal_diff, points`): league table. Standard tie-break order: `points DESC, goal_diff DESC, goals_for DESC`.
- `v_match` (`match_id, round, status, match_date, kickoff_local, home_team, away_team, home_goals, away_goals, result, referee, stadium`): readable fixture list.
- `v_player_minutes` (`match_id, team_id, player_id, is_starter, minute_on, minute_off, minutes_played`): approximate regulation minutes per player per `finished` match (stoppage time ignored, capped at 90).

---

## 4. Mandatory Join & Query Rules

1. **Both Home and Away:** A team plays either at home or away. Use `v_team_match`, or `OR`, or `UNION ALL` — never check only `home_team_id` (watch operator precedence with parentheses around `AND`/`OR`).
2. **Group by IDs, NOT Names:** Multiple distinct players in `player` share the exact same Persian `name_fa` (e.g., multiple players named `سیدمهدی حسینی`, `علی رضایی`, `محمدرضا عباسی`). Always `GROUP BY` primary keys (`player_id`, `team_id`, `coach_id`, `referee_id`), never by `name_fa` alone.
3. **Goal Scorer Club:** A player's club is `goal.scorer_team_id`, NOT `goal.team_id`. Exclude `is_own_goal = 1` for top-scorer rankings.
4. **No Double Counting Penalties:** Converted penalties appear in BOTH `penalty` (`outcome = 'scored'`) and `goal` (`is_penalty = 1`). Never add `penalty` counts to `goal` counts.
5. **Lineup + Team Match Join:** Always join `v_team_match` to `lineup` on **both** `match_id` AND `team_id` (joining only on `match_id` duplicates rows and mixes opponents).
6. **Finished vs Awarded:** `v_team_match` and `v_standings` include the 1 disciplinary `'awarded'` match (`match_id = 486168`). For questions about *played* matches, goalkeepers' clean sheets, or formations, explicitly filter `match.status = 'finished'`.
7. **Match-Level Attributes:** Referee (`referee_id`), stadium (`stadium_id`), round, status, and formations live on `match`, NOT on event tables (`goal`, `card`, etc.).
8. **Coach Formation Alignment:** To find the formation used by a coach in `match_coach`, check `CASE WHEN m.home_team_id = mc.team_id THEN m.home_formation ELSE m.away_formation END` on `match.status = 'finished'`.
9. **Sending-offs:** Red cards / sending-offs mean `card_type IN ('red', 'second_yellow')`.

---

## 5. Out-of-Scope Data (Not in `football.db`)

The database does **NOT** contain:
- Fan counts, attendance, ticket sales, club budgets, salaries, or transfer fees.
- Assists (`goal` has only scorer `player_id`, no assist column), shots, xG, possession %, passes, or corners.
- Player ages, birthdates, heights, weights, or nationalities.
- Any season other than 2026-27 (1405-06) up to round 11, or international/ACL/Hazfi Cup matches.
- Any personal opinions ("who is better" without specifying a measurable database metric like goals, minutes, or clean sheets).

## 6. Known Data Quirks

- Player, coach, referee, and stadium names are Persian only; spacing/ZWNJ in compound names is often regular spaces (e.g. `امیرحسین حسین زاده`, `سیدحسین حسینی`).
- 58 substitutes entered the pitch without being listed on the bench in `lineup`; they appear in `substitution` (`v_player_minutes` only covers players present in `lineup`).
- Player id `288406` has no name in the source and is stored as `(نامشخص)`.
- Stadium names are stored as published (e.g. `تختی` vs `تختی آبادان` vs `تختی خرم‌آباد`).
- Rounds are not strictly chronological: postponed matches retain their original `round` number.