# CineMatch

CineMatch is a movie and TV discovery website built with Flask, vanilla JavaScript, TMDB, and Google Gemini.

It does not stream or host video. It helps visitors discover titles and check provider availability reported by TMDB.

## API credentials (the only values you need to supply)

Open `.env.example`. Create a copy named `.env` and replace the placeholder values:

- `TMDB_READ_ACCESS_TOKEN`
- `GEMINI_API_KEY`

Keep the keys private. Do not send them in chat, commit them to GitHub, or put them in frontend JavaScript. The Flask backend reads them from environment variables, so public visitors never need their own keys.

`TMDB_READ_ACCESS_TOKEN` is the preferred TMDB credential. Alternatively, you may use `TMDB_API_KEY` (v3 key) by uncommenting it in `.env` and adding it as an environment variable. Do not set both unless you have a reason.

## Run locally

1. Install Python 3.10 or newer.
2. Extract the ZIP and open a terminal in the `CineMatch` folder.
3. Create and activate a virtual environment:

   Windows:
   ```powershell
   py -m venv .venv
   .venv\\Scripts\\activate
   ```

   macOS/Linux:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

4. Install packages:
   ```bash
   pip install -r requirements.txt
   ```
5. Copy `.env.example` to `.env`, then add your credentials.
6. Start the app:
   ```bash
   python app.py
   ```
7. Open `http://127.0.0.1:5000`.

## Deploy publicly on Render

This app has a Python backend, so deploy it as a **Web Service**, not a Static Site.

1. Create a GitHub repository and upload the extracted project files (not just the ZIP).
2. In Render, choose **New → Web Service** and connect that repository.
3. Use:
   - Build command: `pip install -r requirements.txt`
   - Start command: `gunicorn app:app`
4. In Render's Environment settings, add:
   - `TMDB_READ_ACCESS_TOKEN` = your TMDB read access token
   - `GEMINI_API_KEY` = your Gemini API key
   - `GEMINI_MODEL` = `gemini-2.5-flash` (optional; can use the default)
5. Deploy. Open the Render URL and test search, AI Picks, and Where to Watch.

Do not upload `.env` to GitHub. Render environment variables are the secure place for production credentials. If you use the included `render.yaml`, Render can prompt for the two secret values during setup.

## Features

- Trending titles and search powered by TMDB
- Discover movies and series by genre
- Gemini-assisted mood and natural-language recommendations
- AI can select only from real TMDB candidates supplied by the backend; it cannot invent provider availability
- India watch-provider lookup using TMDB
- Device-local watchlist using browser localStorage
- Basic API rate limits and short in-memory caching

## Important notes

- Visitors do not need API keys or accounts. The backend uses the credentials you configure.
- Gemini requests consume the quota/billing associated with your Google AI account. Monitor usage and set appropriate quotas/budgets where available. The app limits AI requests to reduce abuse, but no public endpoint can guarantee zero automated traffic.
- The included rate limiter uses in-memory storage by default. For a larger production deployment with multiple instances, configure a shared Redis-compatible `RATELIMIT_STORAGE_URI`.
- A free hosting instance may sleep when idle and may have usage limits.
- Provider availability differs by country and can change. This version uses India (`IN`) as the default region.
- The watchlist is stored only in the visitor's browser. It is not synced across devices.
- TMDB attribution: “This product uses the TMDB API but is not endorsed or certified by TMDB.”

## Project structure

```text
CineMatch/
├── app.py
├── templates/
│   └── index.html
├── static/
│   ├── app.js
│   └── style.css
├── .env.example
├── .gitignore
├── Procfile
├── render.yaml
├── requirements.txt
└── README.md
```
