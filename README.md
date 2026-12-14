# London Flat Finder

A personal page that lists Rightmove rentals matching one set of criteria. It refreshes every morning.

- 1 bedroom (studios shown as borderline), furnished, long let, no house shares; 2-bed flats under £2,200 are included and highlighted
- £2,000 pcm max, ideally £1,800 or less; a toggle shows a stretch range of £2,000–2,100
- Move-in before 10 Jan 2027 ("Ask agent" dates shown as borderline)
- 15 min or less walk to a station with a **direct** train to London Bridge taking 30 min or less
  (Jubilee, Northern Bank branch, Thameslink, Southeastern, Southern)

## How it works

| Piece | What it does |
|---|---|
| `data/stations.json` | Qualifying stations, train times and Rightmove location ids. Built once by `scripts/build_stations.py` from the TfL Journey Planner (median direct train time in the 07:45–09:00 weekday peak). |
| `scraper/run.py` | Searches Rightmove within 1 mile of each station, opens each new listing once (cached in `data/detail_cache.json`), applies the criteria and writes `data/listings.json`. |
| `.github/workflows/refresh.yml` | Runs the scraper every day at 07:00 and 13:30 UTC, commits the data and deploys GitHub Pages. |
| `index.html`, `app.js`, `style.css` | The page: sorting, filters, map, and shortlist/hide (saved in your browser). |

## Common tweaks

- **Criteria:** edit the constants at the top of `scraper/run.py` (`MAX_PRICE`, `MOVE_IN_BY`, `MAX_WALK_MIN`, …).
- **Refresh time:** edit the `cron` line in `.github/workflows/refresh.yml`.
- **Manual refresh:** GitHub → Actions → *Daily refresh* → *Run workflow*.
- **Different lines or train time limit:** edit `LINES` / `MAX_TRAIN_MIN` in `scripts/build_stations.py`, then run `python3 scripts/build_stations.py`.
- **Local test:** `python3 scraper/run.py --limit 5`, then `python3 -m http.server` and open http://localhost:8000.

## Working on it with Claude Code

See `CLAUDE.md` for the full context (criteria, how it works, where to tweak, known gotchas). It is read automatically when you open Claude Code in this folder.
