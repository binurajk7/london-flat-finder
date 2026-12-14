# London Flat Finder

A personal rental search for someone relocating to London. A Python scraper runs daily on GitHub Actions, searches Rightmove around every qualifying station, and publishes a static page to GitHub Pages.

- **Live page:** https://binurajk7.github.io/london-flat-finder/
- **Repo:** https://github.com/binurajk7/london-flat-finder (public; `gh` is logged in as `binurajk7`)
- **Local folder:** `~/Library/Mobile Documents/com~apple~CloudDocs/Work/London Flat Finder` (iCloud)

## The user's criteria (agreed — don't re-ask)

| Criterion | Rule | Where it lives |
|---|---|---|
| Commute | One direct train to **London Bridge**, no changes; ≤30 min on the train | `scripts/build_stations.py` → `data/stations.json` |
| Lines that count | Jubilee, Northern (Bank branch), Thameslink, Southeastern, Southern | `LINES` in `build_stations.py` |
| Walk to station | ≤15 min | `MAX_WALK_MIN` in `scraper/run.py` |
| Bedrooms | 1-bed; studios = borderline; **2-bed included if < £2,200** (highlighted purple) | `evaluate()` + `TWO_BED_MAX_PRICE` |
| Price | Ideally ≤ £1,800, max £2,000; 1-beds up to £2,100 kept but hidden by default ("Over £2,000" band) | `MAX_PRICE`, `STRETCH_PRICE` |
| Furnishing | Furnished; "furnished or unfurnished", part-furnished, not stated = borderline; unfurnished = rejected | `evaluate()` |
| Move-in | Available strictly before **10 Jan 2027**; "Ask agent" = borderline | `MOVE_IN_BY` |
| Let type | Long let only; no house/flat shares | Rightmove params + `SHARE_RE`, `SHORT_LET_RE` |
| Parking | Highlighted (not required) | `PARKING_RE`, `NO_PARKING_RE`, PARKING field on detail page |

"Borderline" listings are kept but tagged with ⚠ and can be hidden in the UI.

## Files

```
scripts/build_stations.py   one-off: TfL Journey Planner -> data/stations.json (132 stations)
scraper/run.py              daily: Rightmove search + detail pages -> data/listings.json
data/stations.json          station, lat/lon, typical train minutes, lines, Rightmove STATION id
data/listings.json          what the page reads (written by the scraper, committed by the bot)
data/detail_cache.json      per-listing detail page cache, keyed by Rightmove id + updateDate
index.html / app.js / style.css   the static page (no build step, Leaflet from jsDelivr)
.github/workflows/refresh.yml     schedule + deploy
```

## How the scraper works

1. For each unique Rightmove station id: `find.html?locationIdentifier=STATION^<id>&radius=1.0&maxBedrooms=2&maxPrice=2200&letType=longTerm&dontShow=houseShare,retirement,student&includeLetAgreed=false&sortType=6`, paging 24 at a time. Results come from the `__NEXT_DATA__` JSON in the HTML.
2. Pre-filter cheaply: price band, own walk calculation to *any* qualifying station, available date, share keywords.
3. For survivors, fetch `/properties/<id>` once (cached until Rightmove's `updateDate` changes) and parse the flattened page text for `Furnish type:`, `Let type:`, `Let available date:`, the `PARKING` block, key features, description.
4. `evaluate()` applies the rules, adds borderline reasons, detects parking, and builds the listing dict. Classification re-runs from cache each day, so rule changes apply on the next run without refetching.
5. Listings that vanish are kept for `GONE_KEEP_DAYS` (3) with `status: "gone"`, unless a station search failed that run.

Walk time = straight-line km × 1.3 ÷ 5 km/h. Train time = median direct-train duration from TfL in the 07:45–09:00 weekday peak (needs ≥3 direct trains; boarding must be at that station, no walk to another).

## Schedule & deploy

- Cron: **07:00 UTC** (main) and **13:30 UTC** (backup — GitHub skipped the first scheduled run). UK = UTC in winter, +1h in summer. User is in IST (UTC+5:30) → 12:30 and 19:00 their time.
- Manual refresh: `gh workflow run refresh.yml -R binurajk7/london-flat-finder` (or Actions tab → Daily refresh → Run workflow).
- Pushing code to `main` triggers a deploy-only run (scrape skipped). Data-only commits are ignored by `paths-ignore`.
- Runs share a concurrency group, so a manual refresh queues behind a deploy.
- First run after widening the search is slow (~40 min) because every new listing's detail page is fetched; normal runs take a few minutes. Step timeout 120 min, job 150 min; commit step runs `always()` so the cache survives a timeout.
- After a deploy, the browser may show the old page: hard refresh (Cmd+Shift+R).
- **Before pushing, `git pull --rebase`** — the bot commits `data/` daily.

## Front end

- Sort: newest, price, walk, total commute, move-in date.
- Filters: price bands (<£1,500, £1,500–1,750, £1,750–2,000, >£2,000; the last is off by default), line chips, search box.
- "More options" dropdown: Parking only, Include 2-bed flats, Include borderline, Shortlisted only, Hide shortlisted (mutually exclusive with the previous), Include hidden.
- Price sits top-left of each card above the address. 2-bed cards get a purple border, tint and "2 BED" badge.
- Shortlist, hidden and UI prefs live in `localStorage` (`lff.starred`, `lff.hidden`, `lff.prefs2`) — per browser, not synced.
- Price colours: green ≤ £1,800, amber ≤ budget (£2,000 for 1-bed, £2,200 for 2-bed), red above.

## Testing locally

```bash
python3 scraper/run.py --limit 5        # 5 stations only; doesn't mark anything "gone"
python3 -m http.server 8000             # open http://localhost:8000
node --check app.js
```

Local Python is 3.9 (keep code 3.9-compatible); Actions uses 3.12. Only dependency: `requests`.

## Gotchas learned the hard way

- **Zoopla is not enabled.** It sits behind Cloudflare bot protection; an attempt to get past it was denied by the permission system. Don't try to bypass it. The page shows "Zoopla: off".
- Rightmove `radius` only accepts fixed values (0.25, 0.5, 1.0, 3.0 …); `0.75` returns page-not-found.
- Rightmove's `furnishTypes` filter drops "Ask agent" listings that are often furnished, so the search doesn't filter furnishing; `evaluate()` does.
- Some Rightmove "studios" at £125–£450 are parking spaces → `MIN_PRICE = 900` and `NOT_A_HOME_RE`.
- "Parking Zone", "permit parking" and "on-street parking" are not parking → excluded in `NO_PARKING_RE` and the look-behind in `evaluate()`.
- Weekly prices are converted to pcm (`monthly()`).
- Station name matching to Rightmove needed overrides (`RM_OVERRIDES` in `build_stations.py`: Elephant & Castle, St Johns).
- TfL "fastest train" is misleading (e.g. Swanley's single peak train) → median of direct trains is used.
- The folder was once accidentally renamed in Finder to "untitled folder"; if the project seems missing, check the `Work` folder.

## Possible next tweaks (discussed, not done)

- Merge duplicate listings (same flat via several agents: same address + price + near-identical lat/lon).
- Remove the 13:30 backup run if one refresh a day is enough.
- Make "Move-in: ask agent" strict instead of borderline.
