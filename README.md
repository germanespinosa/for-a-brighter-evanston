# For A Brighter Evanston

Website for the For A Brighter Evanston campaign on District 65 school closures, rebuilt from the Google Sites version of forabrighterevanston.org as a static site that GitHub Pages builds with Jekyll.

- Live (GitHub Pages): https://forabrighterevanston.org/
- Old Google Sites addresses are kept, so existing links keep working once the domain points here.

## Pages

| English | Spanish | Template |
|---|---|---|
| `/` | `/es/` | `_includes/pages/home.html` |
| `/home/in-the-news/` | `/es/noticias/` | `_includes/pages/news.html` |
| `/home/new-homes/` | `/es/nuevas-viviendas/` | `_includes/pages/new-homes.html` |
| `/home/write-to-the-board-issue/` | `/es/escriba-a-la-junta-issue/` | `_includes/pages/write.html` |

Each language's `index.html` is only front matter (title, description, language, link to the other language) plus one `include`. Both languages share the same template, so a layout change is made once.

## Common edits

| To change… | Edit |
|---|---|
| **News articles** | `data/news.json` — add an object to `articles` (see its `_readme`). The page loads this file in the browser and sorts by date. |
| Next meeting date (yellow bar, "Next up" card, calendar links, `.ics`) | `_data/event.yml` |
| Home page text, header/footer/menu labels, "Get updates" form | `_data/i18n/en.yml` and `_data/i18n/es.yml` |
| In the news page labels | `_data/news_page.yml` |
| New homes text and developments table | `_data/new_homes.yml` |
| Letter builder text (issues, sentences, board emails) | `assets/js/letter-content.js` |
| Hero slideshow photos | add files to `assets/img/hero/` and list them in `_data/hero.yml` |
| Sign-the-letter link, Instagram, email, Google Form links, signature counter | `_config.yml` → `links` |
| Colors, fonts, spacing | variables at the top of `assets/css/main.css` |

### Adding a news article

```json
{
  "date": "2026-11-05",
  "source": "Evanston RoundTable",
  "site": "RoundTable",
  "url": "https://evanstonroundtable.com/…",
  "title": "Headline in English",
  "summary": "One or two sentences.",
  "title_es": "Titular en español (optional)",
  "summary_es": "Resumen (optional)"
}
```

`date`, `source`, `url` and `title` are required. `python3 scripts/news_tool.py add entry.json` adds an entry safely (cleans the URL, refuses duplicates, validates the file); `python3 scripts/news_tool.py check` validates the file. The step-by-step procedure for the Fabian agent (adding and removing articles from #news requests) is in `docs/agents/fabian-news.md`. The Spanish page falls back to English when a Spanish field is missing. Keep the file valid JSON (commas between items, none after the last).

## Code layout

```
_config.yml            site settings and shared links
_layouts/default.html  <head>, header, alert bar, footer, dialogs, scripts
_includes/             header, footer, alert bar, updates dialog, calendar menu, icons, page templates
_data/                 text and data (see "Common edits")
assets/css/main.css    shared styles (tokens, header, buttons, forms, dialogs)
assets/css/<page>.css  page styles
assets/js/main.js      dialogs, Google Form thank-you, calendar menu
assets/js/home.js      slideshow, live signature count, share dialog
assets/js/news.js      renders data/news.json
assets/js/letter.js    letter builder (content in letter-content.js)
data/news.json         articles for In the news
```

No build tools or frameworks: plain HTML, CSS and JavaScript, with Jekyll includes so the header, footer and both languages stay in sync.

## Updates from #website (sandbox and publish)

Fabian builds proposed changes in a sandbox branch `sandbox/<id>`. The site is built by GitHub Actions (`.github/workflows/pages.yml`):
- the live site at `/`,
- the one open sandbox at `/sandbox/<id>/`, with a preview banner, hidden from search engines, and always showing the live news list.

Fabian works from short task cards (`docs/agents/fabian-website-cards.md`) backed by the full manual (`docs/agents/fabian-website.md`), and rereads only what changed since he last read them.

Anyone in #website saying **@fabian publish** puts the sandbox live right away: there is no vote, no review and no confirmation step. Fabian is not allowed to run reviews, audits or verification passes; the team looks at the preview. Changes to structural files (styles, scripts, settings, deletions, pledge settings) need a yes from German or Kerstin, recorded as an `Owner-approval:` commit trailer.

After every publication the sandbox is deleted: Fabian deletes it, and `.github/workflows/sandbox-cleanup.yml` also removes any sandbox whose changes have reached `main` and rebuilds the site.

The only automated check is built into Fabian's push, which always runs the latest checker from `main` (`git show origin/main:scripts/sandbox_check.py > /tmp/sandbox_check.py && python3 /tmp/sandbox_check.py --base origin/main`). `.github/workflows/checker-tests.yml` runs its tests on every change, including one that fails if any rule would block a page that is live today (exit 0 ok, 3 needs an owner's yes, 1 blocking: only what would break the site or leak something: secrets, news-list changes, an unclosed template tag, a missing layout or sharing-image file, two pages with one address, files over 100 MB, broken YAML; everything else is a warning).

GitHub Pages must be set to **Settings → Pages → Source: GitHub Actions**.

## Preview locally

```
bundle install
bundle exec jekyll serve --baseurl ""
```

Then open http://localhost:4000.

## Moving forabrighterevanston.org here

1. In the repository: **Settings → Pages → Custom domain** → `www.forabrighterevanston.org` (GitHub adds a `CNAME` file), then tick **Enforce HTTPS** once it is offered.
2. At the domain's DNS: `www` → CNAME `germanespinosa.github.io`; apex `forabrighterevanston.org` → A records `185.199.108.153`, `185.199.109.153`, `185.199.110.153`, `185.199.111.153`.
3. In `_config.yml` set `url: https://www.forabrighterevanston.org` and `baseurl: ""`.
