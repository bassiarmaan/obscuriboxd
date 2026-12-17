# Obscuriboxd

[Obscuriboxd](https://www.obscuriboxd.com) measures how widely watched the films in your Letterboxd history are. It also breaks down your ratings, decades, genres, countries and directors.

![Obscuriboxd dashboard](frontend/public/obscuriboxd-dashboard.png.png)

## Get a score

- **Public username.** Enter your Letterboxd username. The Vercel frontend requests a profile summary from Render. If Letterboxd returns only part of the profile or recent diary entries, the app labels that preview and withholds the score.
- **Letterboxd export.** Choose a data export ZIP or `watched.csv` with up to 30,000 films. The ZIP can include ratings. Your browser downloads the public film catalogue and scores the file locally. The website does not upload the file or its parsed rows. This path works when Render or the profile lookup is unavailable.

- **Saved film pages (beta).** To score public pages you already have permission to use, select **Import a Letterboxd history** and **Saved film pages**. Enter the profile name and exact number of films watched. Use the unfiltered Films grid in desktop Chrome and save each page as “Webpage, Complete” with a different name. Select all HTML files together. No asset folders or scripts are needed. The browser checks the original URLs and pagination, rejects duplicate or missing films, and scores a local snapshot without uploading pages or fetching posters. It cannot authenticate edited files or check whether the collection has changed. Supported pages use 72 films per full grid. Each file must be at most 4 MiB, with a combined limit of 128 MiB and 30,000 films.

The public profile route can reuse a complete scored summary for 15 minutes. During a failed or partial lookup it can show a dated result up to 24 hours old. A private or missing profile response clears that entry. The cache holds summaries, including film highlights. Raw history, partial responses and imports stay out of the cache.

After a partial result or a temporary lookup error, choose **Wait for full profile** to check again in this tab for up to 30 minutes. Checks pause while the tab is hidden or offline. The tab can pick up a newly cached result or submit one retry when a worker becomes available. Closing the tab or choosing **Cancel wait** stops further checks. This option cannot guarantee a complete profile if the source stays unavailable.

## Understand the results

A higher score means a more obscure library. The calculation uses the median measured Letterboxd watch count and a small adjustment for international and older films. Films without counts remain in the library totals and contribute available metadata and ratings. They are excluded from the median and rankings. With no measured counts, there is no score.

Coverage shows how many films have known counts. The range shows how much the score could change if all missing counts were zero or extremely high, with the diversity adjustment held constant. It measures sensitivity to missing data. Counts reflect the catalogue snapshot and any additional measured counts found during a live lookup. The displayed catalogue date is the oldest dated entry used for that result.

## Run locally

Use Python 3.11+ and Node.js 22.13+ with npm. In one terminal at the repository root, start the API.

```bash
cd backend
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload
```

In a second terminal, start the frontend.

```bash
cd frontend
npm ci
npm run dev
```

Open [localhost:3000](http://localhost:3000). The default API address is `http://127.0.0.1:8000`. Both catalogue files ship with the repository. The optional Mac worker is unnecessary for local development.

## Test

Run each block from the repository root.

```bash
cd backend
venv/bin/python -m unittest discover -s tests
```

```bash
cd frontend
node --experimental-strip-types --test tests/*.test.mjs
npm run build
```

## Deployment and maintenance

- [Render and Vercel configuration](RENDER_ENV_SETUP.md) covers health checks, environment variables and diagnostics.
- [Public profile worker and weekly refresh](backend/README_SCRAPING.md) covers the optional Mac worker, credentials, data validation and paired catalogue updates.

## License

This project is open source and available for personal use.
