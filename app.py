import os
import json
import time
import logging
import requests

from flask import Flask, render_template, request, jsonify
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from dotenv import load_dotenv

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

load_dotenv()

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

TMDB_BASE = "https://api.themoviedb.org/3"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

TMDB_READ_ACCESS_TOKEN = os.getenv("TMDB_READ_ACCESS_TOKEN")
TMDB_API_KEY = os.getenv("TMDB_API_KEY")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
DEFAULT_REGION = "IN"

RATELIMIT_STORAGE_URI = os.getenv(
    "RATELIMIT_STORAGE_URI", "memory://"
)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri=RATELIMIT_STORAGE_URI
)

session = requests.Session()

# --------------------------------------------------
# SIMPLE CACHE
# --------------------------------------------------

_cache = {}
CACHE_DURATION = 300


def cache_get(key):
    item = _cache.get(key)

    if not item:
        return None

    value, timestamp = item

    if time.time() - timestamp > CACHE_DURATION:
        _cache.pop(key, None)
        return None

    return value


def cache_set(key, value):
    _cache[key] = (value, time.time())


# --------------------------------------------------
# SAFE ERROR HANDLING
# --------------------------------------------------

def safe_api_error(service, exc):
    # Do not log exception messages or request URLs:
    # they may contain sensitive information.
    logger.error(
        "%s request failed (%s)",
        service,
        type(exc).__name__
    )

    return jsonify({
        "error": f"{service} is temporarily unavailable. Please try again."
    }), 503


# --------------------------------------------------
# TMDB API
# --------------------------------------------------

def tmdb_get(endpoint, params=None):
    if not TMDB_READ_ACCESS_TOKEN and not TMDB_API_KEY:
        raise RuntimeError("TMDB credentials are not configured")

    params = dict(params or {})

    headers = {
        "accept": "application/json"
    }

    if TMDB_READ_ACCESS_TOKEN:
        headers["Authorization"] = (
            f"Bearer {TMDB_READ_ACCESS_TOKEN}"
        )
    else:
        params["api_key"] = TMDB_API_KEY

    response = session.get(
        f"{TMDB_BASE}/{endpoint.lstrip('/')}",
        headers=headers,
        params=params,
        timeout=20
    )

    response.raise_for_status()
    return response.json()


# --------------------------------------------------
# GEMINI API
# --------------------------------------------------

def gemini_generate(prompt):
    if not GEMINI_API_KEY:
        raise RuntimeError("Gemini credentials are not configured")

    url = (
        f"{GEMINI_BASE}/{GEMINI_MODEL}:generateContent"
    )

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": GEMINI_API_KEY
    }

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt}
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.7,
            "responseMimeType": "application/json"
        }
    }

    # Retry temporary server errors.
    for attempt in range(3):
        try:
            response = session.post(
                url,
                headers=headers,
                json=payload,
                timeout=45
            )

            if response.status_code in (500, 502, 503, 504):
                if attempt < 2:
                    time.sleep(2 ** attempt)
                    continue

            response.raise_for_status()

            data = response.json()

            candidates = data.get("candidates", [])

            if not candidates:
                raise ValueError("Gemini returned no candidates")

            parts = (
                candidates[0]
                .get("content", {})
                .get("parts", [])
            )

            text = "".join(
                part.get("text", "")
                for part in parts
            ).strip()

            if not text:
                raise ValueError("Gemini returned empty text")

            return text

        except requests.RequestException:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise

    raise RuntimeError("Gemini request failed")


# --------------------------------------------------
# GENERAL HELPERS
# --------------------------------------------------

def get_region():
    region = (
        request.args.get("region")
        or request.json.get("region")
        if request.is_json
        else request.args.get("region")
    )

    return (region or DEFAULT_REGION).upper()


def get_media_type(value):
    value = (value or "movie").lower()

    if value not in ("movie", "tv", "all"):
        return "movie"

    return value


# --------------------------------------------------
# HOME PAGE
# --------------------------------------------------

@app.route("/")
def home():
    return render_template("index.html")


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

@app.route("/health")
def health():
    return jsonify({
        "status": "ok",
        "app": "CineMatch"
    })


# --------------------------------------------------
# FRONTEND CONFIGURATION
# --------------------------------------------------

@app.route("/api/config")
def config():
    return jsonify({
        "app_name": "CineMatch",
        "region": DEFAULT_REGION,
        "ai_enabled": bool(GEMINI_API_KEY),
        "tmdb_enabled": bool(
            TMDB_READ_ACCESS_TOKEN or TMDB_API_KEY
        )
    })


# --------------------------------------------------
# TRENDING MOVIES AND TV SHOWS
# --------------------------------------------------

@app.route("/api/trending")
def trending():
    try:
        media_type = get_media_type(
            request.args.get("media_type", "all")
        )

        page = max(1, int(request.args.get("page", 1)))

        data = tmdb_get(
            f"trending/{media_type}/week",
            {
                "page": page,
                "language": "en-US"
            }
        )

        return jsonify(data)

    except Exception as exc:
        return safe_api_error("Trending", exc)


# --------------------------------------------------
# GENRES
# --------------------------------------------------

@app.route("/api/genres")
def genres():
    try:
        media_type = get_media_type(
            request.args.get("media_type", "movie")
        )

        if media_type == "all":
            media_type = "movie"

        data = tmdb_get(
            f"genre/{media_type}/list",
            {"language": "en"}
        )

        return jsonify(data)

    except Exception as exc:
        return safe_api_error("Genres", exc)


# --------------------------------------------------
# DISCOVER MOVIES AND TV SHOWS
# --------------------------------------------------

@app.route("/api/discover")
def discover():
    try:
        media_type = get_media_type(
            request.args.get("media_type", "movie")
        )

        if media_type == "all":
            media_type = "movie"

        page = max(1, int(request.args.get("page", 1)))

        params = {
            "page": page,
            "sort_by": request.args.get(
                "sort_by", "popularity.desc"
            ),
            "language": "en-US",
            "region": get_region()
        }

        for field in (
            "with_genres",
            "primary_release_year",
            "first_air_date_year",
            "vote_average.gte",
            "vote_count.gte",
            "with_original_language"
        ):
            value = request.args.get(field)

            if value:
                params[field] = value

        data = tmdb_get(
            f"discover/{media_type}",
            params
        )

        return jsonify(data)

    except Exception as exc:
        return safe_api_error("Discovery", exc)


# --------------------------------------------------
# SEARCH
# --------------------------------------------------

@app.route("/api/search")
def search():
    try:
        query = request.args.get("query", "").strip()

        if not query:
            return jsonify({
                "error": "Please enter a search term."
            }), 400

        media_type = get_media_type(
            request.args.get("media_type", "multi")
        )

        if media_type == "all":
            media_type = "multi"

        page = max(1, int(request.args.get("page", 1)))

        data = tmdb_get(
            f"search/{media_type}",
            {
                "query": query,
                "page": page,
                "include_adult": "false",
                "language": "en-US",
                "region": get_region()
            }
        )

        return jsonify(data)

    except Exception as exc:
        return safe_api_error("Search", exc)


# --------------------------------------------------
# STREAMING PROVIDERS
# --------------------------------------------------

@app.route(
    "/api/providers/<media_type>/<int:item_id>"
)
def providers(media_type, item_id):
    try:
        media_type = get_media_type(media_type)

        if media_type not in ("movie", "tv"):
            return jsonify({
                "error": "Invalid media type."
            }), 400

        data = tmdb_get(
            f"{media_type}/{item_id}/watch/providers"
        )

        results = data.get("results", {})
        region = get_region()

        return jsonify({
            "region": region,
            "providers": results.get(region, {}),
            "all_regions": results
        })

    except Exception as exc:
        return safe_api_error("Streaming providers", exc)


# --------------------------------------------------
# AI RECOMMENDATIONS
# --------------------------------------------------

@app.route("/api/recommend", methods=["POST"])
@limiter.limit("10 per minute")
def recommend():
    try:
        body = request.get_json(silent=True) or {}

        mood = str(body.get("mood", "")).strip()
        media_type = get_media_type(
            body.get("media_type", "movie")
        )

        region = str(
            body.get("region", DEFAULT_REGION)
        ).upper()

        if not mood:
            return jsonify({
                "error": "Please describe your mood."
            }), 400

        if len(mood) > 500:
            return jsonify({
                "error": "Your mood description is too long."
            }), 400

        if media_type == "all":
            media_type = "movie"

        if not GEMINI_API_KEY:
            return jsonify({
                "error": "AI recommendations are not configured."
            }), 503

        # Get candidate titles from TMDB.
        candidates = tmdb_get(
            f"discover/{media_type}",
            {
                "sort_by": "popularity.desc",
                "page": 1,
                "language": "en-US",
                "region": region,
                "vote_count.gte": 20
            }
        ).get("results", [])

        if not candidates:
            return jsonify({
                "error": "No titles were found. Please try again."
            }), 404

        # Send only TMDB candidates to Gemini.
        candidate_list = []

        for item in candidates[:30]:
            candidate_list.append({
                "id": item.get("id"),
                "title": (
                    item.get("title")
                    or item.get("name")
                ),
                "overview": item.get("overview", ""),
                "release_date": (
                    item.get("release_date")
                    or item.get("first_air_date")
                ),
                "vote_average": item.get("vote_average"),
                "genre_ids": item.get("genre_ids", [])
            })

        prompt = f"""
You are CineMatch, an intelligent movie and TV recommendation assistant.

The user's mood or preference is:
{mood}

Media type: {media_type}

Here are the available titles from TMDB:
{json.dumps(candidate_list, ensure_ascii=False)}

Choose up to 8 titles that best match the user's mood.

IMPORTANT RULES:
1. Recommend ONLY titles present in the supplied TMDB list.
2. Never invent titles or TMDB IDs.
3. Use the exact TMDB ID for each recommendation.
4. Give a short, natural explanation for why each title matches.
5. Do not include titles outside the supplied list.
6. Return valid JSON only.

Use this exact JSON structure:

{{
  "message": "A short response to the user's mood",
  "recommendations": [
    {{
      "id": 123,
      "reason": "Why this title matches the mood"
    }}
  ]
}}
"""

        ai_response = gemini_generate(prompt)

        # Extract JSON safely.
        cleaned = ai_response.strip()

        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[-1]
            cleaned = cleaned.rsplit("```", 1)[0].strip()

        result = json.loads(cleaned)

        valid_ids = {
            item.get("id")
            for item in candidate_list
        }

        recommendations = []

        for recommendation in result.get(
            "recommendations", []
        ):
            item_id = recommendation.get("id")

            if item_id not in valid_ids:
                continue

            original = next(
                (
                    item for item in candidates
                    if item.get("id") == item_id
                ),
                None
            )

            if not original:
                continue

            original["reason"] = str(
                recommendation.get("reason", "")
            )

            recommendations.append(original)

            if len(recommendations) >= 8:
                break

        return jsonify({
            "message": result.get(
                "message",
                "Here are some recommendations for your mood."
            ),
            "recommendations": recommendations,
            "total_results": len(recommendations)
        })

    except json.JSONDecodeError:
        logger.error("Gemini returned invalid JSON")

        return jsonify({
            "error": "The AI could not process the recommendations. Please try again."
        }), 503

    except Exception as exc:
        return safe_api_error("Recommendations", exc)


# --------------------------------------------------
# RATE LIMIT ERROR HANDLER
# --------------------------------------------------

@app.errorhandler(429)
def rate_limit_error(error):
    return jsonify({
        "error": "Too many requests. Please wait a little and try again."
    }), 429


# --------------------------------------------------
# GENERAL ERROR HANDLER
# --------------------------------------------------

@app.errorhandler(500)
def internal_error(error):
    logger.error("An internal server error occurred")

    return jsonify({
        "error": "Something went wrong. Please try again later."
    }), 500


# --------------------------------------------------
# START APPLICATION
# --------------------------------------------------

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))

    app.run(
        host="0.0.0.0",
        port=port,
        debug=False
    )
