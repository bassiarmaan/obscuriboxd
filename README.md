# Obscuriboxd 🎬

**Discover how unique your Letterboxd film taste really is.**

Obscuriboxd analyzes your Letterboxd profile to calculate your personal obscurity score and provide detailed insights into your viewing habits. Are you a "Crowd Favorite" who enjoys mainstream hits, or a "Deep Cuts Connoisseur" with obscure taste? Find out!

![Obscuriboxd Dashboard](frontend/public/obscuriboxd-dashboard.png.png)

## ✨ Features

### 📊 Obscurity Score
Get a personalized score from 0-100 that measures how mainstream or obscure your film taste is:
- **0-30**: Crowd Favorite - You enjoy what most people enjoy
- **31-60**: Balanced Viewer - A mix of popular and niche films
- **61-100**: Deep Cuts Connoisseur - You seek out the obscure and unique

### 📈 Comprehensive Analytics

**Personal Profile**
- Obscurity score with visual dial indicator
- Personalized persona based on your taste
- Mainstream ↔ Obscure spectrum visualization

**Key Metrics**
- Total films analyzed
- Average rating across all films
- Top genre preference
- Countries represented in your watchlist

**Visual Breakdowns**
- **Genre Distribution**: See which genres dominate your viewing habits
- **Decade Analysis**: Discover your favorite film eras
- **Country Breakdown**: Explore the diversity of your film origins
- **Rating Distribution**: Understand your rating patterns
- **Mood Analysis**: Get insights into the emotional tone of your preferences

**Film Highlights**
- **Most Obscure Films**: Your deepest cuts and hidden gems
- **Most Mainstream Films**: Your popular favorites
- **Films by Decade**: Organized view of your collection across time periods
- **Top Directors**: Your most-watched filmmakers

## 🎯 How It Works

1. **Enter Your Letterboxd Username**: Simply provide your Letterboxd username
2. **Analysis**: Obscuriboxd fetches your complete film list and analyzes:
   - Watch counts from Letterboxd (measures popularity)
   - Genres, directors, countries, and decades
   - Your personal ratings and viewing patterns
3. **Obscurity Calculation**: Uses median watch counts to determine how obscure your taste is
4. **Personalized Results**: Get your unique obscurity score and detailed breakdowns

### When a profile is incomplete

Letterboxd can limit profile requests from the hosted API. A partial result shows the number of films retrieved. To analyze a complete history, choose **Import your full Letterboxd history** on the homepage or above the partial score. Select your Letterboxd data export ZIP (includes ratings) or watched.csv. The browser extracts only film titles, years, slugs and ratings. The API matches short links by unique title and year and reports how many watch counts were available.

### What the score measures

Public profiles and imports use the same catalogue. Counts are snapshots of members who watched a film. A missing title stays in the total and contributes to ratings, but only titles with measured counts enter the watch-count median and rankings. The worker can look up missing counts within a time budget. Unknowns are never assigned a popularity value. When coverage is incomplete, the range shows how far the score could move under extreme values for those missing counts while holding the diversity adjustment constant. It is a sensitivity check, not a statistical confidence interval.

### Optional hosted username source

If the deployment operator has approved API.SH and obtained a key, setting `APISH_KEY` on the Render server enables its paginated member-films endpoint before the Mac worker. It receives the public username and page number. This integration is off when the variable is absent. Never put the key in the frontend. A lookup can consume up to 50 page requests. Set a provider-side spending limit before activation. Verify provider responses against a known profile before relying on this source. Partial responses, timeouts and missing credentials fall through to existing sources.

## 🛠️ Technologies

### Backend
- **FastAPI** - Modern Python web framework for the API
- **SQLite** - Lightweight database for film metadata caching
- **aiohttp** - Asynchronous HTTP client for web scraping
- **BeautifulSoup** - HTML parsing for Letterboxd data extraction
- **TMDb API** - Movie database integration for poster images

### Frontend
- **Next.js 14** - React framework with App Router
- **TypeScript** - Type-safe JavaScript
- **Tailwind CSS** - Utility-first CSS framework
- **Recharts** - Beautiful, composable charting library
- **Vercel Analytics** - Performance and usage tracking

### Infrastructure
- **Render** - Backend hosting and deployment
- **Vercel** - Frontend hosting and deployment
- **GitHub** - Version control and CI/CD

## 🏗️ Architecture

### Database-First Approach
- **Pre-populated Database**: Contains metadata for thousands of films
- **Smart Caching**: Films are pulled from the database when available
- **On-Demand Scraping**: Only scrapes missing or incomplete films
- **Automatic Updates**: Database grows as new films are discovered

### API Endpoints
- `POST /analyze` - Analyze a Letterboxd username and return obscurity stats
- `POST /analyze/import` - Analyze parsed export rows without fetching profiles
- `GET /stats` - Get database statistics
- `GET /films` - List films in the database (with pagination)
- `GET /health` - Health check endpoint

## 📊 Data Sources

- **Letterboxd**: Primary source for user film lists, watch counts, and ratings
- **TMDb (The Movie Database)**: Fallback source for film posters
- **Comprehensive Database**: Pre-scraped film metadata for fast lookups

## 🚀 Quick Start

### Prerequisites
- Node.js 18+ and npm
- Python 3.9+
- Letterboxd account

### Local Development

**Backend:**
```bash
cd backend
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload
```

**Frontend:**
```bash
cd frontend
npm install
npm run dev
```

Visit `http://localhost:3000` to see the app.

## 📝 License

This project is open source and available for personal use.

## 🙏 Acknowledgments

- **Letterboxd** - For providing an amazing platform for film lovers
- **TMDb** - For comprehensive film metadata
- Built with ❤️ for the film community

---

**Made for film lovers, by film lovers.** 🎥

### Public profile worker

The single-process Render API can delegate public usernames to an authorized outbound worker running on the operator's Mac. It sends no user logins or import files. The worker returns a complete list of titles, years, film slugs and ratings. Render enriches these from its catalogue and calculates the score. Duplicate requests share a job, the queue holds up to five distinct profiles and expires jobs after 85 seconds. No results are cached. Keep one API process and one worker unless you replace the in-memory queue with a shared broker.

The worker sends HTTPS long polls while the Mac is awake, which can keep the web service active. Sleep, network loss, excess traffic and upstream access restrictions can cause the API to fall back to its hosted lookup, a labeled partial result or the import option. The weekly catalogue refresh is independent.

The LaunchAgent is named `com.obscuriboxd.profile-worker`. To pause it, run `launchctl bootout gui/$(id -u)/com.obscuriboxd.profile-worker`. To resume, run `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.obscuriboxd.profile-worker.plist`. Restart the worker after code updates with `launchctl kickstart -k gui/$(id -u)/com.obscuriboxd.profile-worker`. To disable it persistently, pause it and move its plist out of LaunchAgents.

The worker reads backend/.worker-token (random 48-byte URL-safe token, mode 0600). The repository contains only the SHA-256 digest of the token text in backend/worker.sha256. To rotate, generate a fresh random secret on the worker, deploy only the new digest to the API, then restart the worker. Never add the secret to Git.
