
import os
import json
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
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"

# API keys are loaded only from environment variables.
# Never expose them to the frontend or logs.

TMDB_READ_ACCESS_TOKEN = os.getenv("TMDB_READ_ACCESS_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

GROQ_MODEL = os.getenv(
    "GROQ_MODEL",
    "openai/gpt-oss-120b"
)

DEFAULT_REGION = "IN"

RATELIMIT_STORAGE_URI = os.getenv(
    "RATELIMIT_STORAGE_URI",
    "memory://"
)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri=RATELIMIT_STORAGE_URI
)

session = requests.Session()


# --------------------------------------------------
# SAFE ERROR HANDLING
# --------------------------------------------------

def safe_api_error(service, exc):
    # Never log exception messages, URLs, headers,
    # request details, or upstream response bodies.
    logger.error(
        "%s request failed (%s)",
        service,
        type(exc).__name__
    )

    return jsonify({
        "error": (
            f"{service} is temporarily unavailable. "
            "Please try again."
        )
    }), 503


# --------------------------------------------------
# TMDB API
# --------------------------------------------------

def tmdb_get(endpoint, params=None):

    if not TMDB_READ_ACCESS_TOKEN:
        raise RuntimeError(
            "TMDB credentials are not configured"
        )

    headers = {
        "accept": "application/json",
        "Authorization": (
            f"Bearer {TMDB_READ_ACCESS_TOKEN}"
        )
    }

    response = session.get(
        f"{TMDB_BASE}/{endpoint.lstrip('/')}",
        headers=headers,
        params=dict(params or {}),
        timeout=(10, 20)
    )

    response.raise_for_status()

    return response.json()


# --------------------------------------------------
# GROQ AI API
# --------------------------------------------------

def groq_generate(prompt):

    if not GROQ_API_KEY:
        raise RuntimeError(
            "Groq credentials are not configured"
        )

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {GROQ_API_KEY}"
    }

    payload = {
        "model": GROQ_MODEL,

        "messages": [
            {
                "role": "system",
                "content": (
                    "You are CineMatch. Follow the user's "
                    "instructions and return only valid JSON. "
                    "Do not use Markdown fences."
                )
            },
            {
                "role": "user",
                "content": prompt
            }
        ],

        "temperature": 0.7,

        "max_completion_tokens": 1800,

        "include_reasoning": False,

        # Request valid JSON output from Groq.
        "response_format": {
            "type": "json_object"
        }
    }

    response = session.post(
        GROQ_CHAT_URL,
        headers=headers,
        json=payload,
        timeout=(10, 45)
    )

    response.raise_for_status()

    data = response.json()

    choices = data.get("choices", [])

    if not choices:
        raise ValueError(
            "Groq returned no choices"
        )

    message = choices[0].get("message", {})

    generated_text = message.get("content", "")

    if (
        not generated_text
        or not generated_text.strip()
    ):
        raise ValueError(
            "Groq returned empty content"
        )

    return generated_text.strip()


# --------------------------------------------------
# GENERAL HELPERS
# --------------------------------------------------

def get_region():

    body = request.get_json(silent=True) or {}

    region = (
        request.args.get("region")
        or body.get("region")
    )

    return str(
        region or DEFAULT_REGION
    ).upper()


def get_media_type(value):

    value = str(value or "movie").lower()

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

        # Only boolean values are exposed.
        # Actual API keys remain server-side.
        "ai_enabled": bool(GROQ_API_KEY),

        "tmdb_enabled": bool(
            TMDB_READ_ACCESS_TOKEN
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

        page = max(
            1,
            int(request.args.get("page", 1))
        )

        data = tmdb_get(
            f"trending/{media_type}/week",
            {
                "page": page,
                "language": "en-US"
            }
        )

        return jsonify(data)

    except Exception as exc:

        return safe_api_error(
            "Trending",
            exc
        )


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
            {
                "language": "en"
            }
        )

        return jsonify(data)

    except Exception as exc:

        return safe_api_error(
            "Genres",
            exc
        )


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

        page = max(
            1,
            int(request.args.get("page", 1))
        )

        params = {
            "page": page,

            "sort_by": request.args.get(
                "sort_by",
                "popularity.desc"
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

        return safe_api_error(
            "Discovery",
            exc
        )


# --------------------------------------------------
# SEARCH
# --------------------------------------------------

@app.route("/api/search")
def search():

    try:

        # FIX: Accept both "query" and "q".
        query = (
            request.args.get("query")
            or request.args.get("q")
            or ""
        ).strip()

        if not query:

            return jsonify({
                "error": "Please enter a search term."
            }), 400

        requested_type = str(
            request.args.get(
                "media_type",
                "multi"
            )
        ).lower()

        media_type = (
            "multi"
            if requested_type in ("multi", "all")
            else get_media_type(requested_type)
        )

        page = max(
            1,
            int(request.args.get("page", 1))
        )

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

        return safe_api_error(
            "Search",
            exc
        )


# --------------------------------------------------
# STREAMING PROVIDERS
# --------------------------------------------------

@app.route(
    "/api/providers/<media_type>/<int:item_id>"
)
def providers(media_type, item_id):

    try:

        media_type = str(media_type).lower()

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

        return safe_api_error(
            "Streaming providers",
            exc
        )


# --------------------------------------------------
# AI RECOMMENDATIONS
# --------------------------------------------------

@app.route(
    "/api/recommend",
    methods=["POST"]
)
@limiter.limit("10 per minute")
def recommend():

    try:

        body = request.get_json(silent=True) or {}

        mood = str(
            body.get("mood", "")
        ).strip()

        media_type = get_media_type(
            body.get("media_type", "movie")
        )

        region = str(
            body.get("region", DEFAULT_REGION)
        ).upper()

        # Validate mood.

        if not mood:

            return jsonify({
                "error": "Please describe your mood."
            }), 400

        if len(mood) > 500:

            return jsonify({
                "error": (
                    "Your mood description is too long."
                )
            }), 400

        if media_type == "all":
            media_type = "movie"

        # Check credentials.

        if not GROQ_API_KEY:

            return jsonify({
                "error": (
                    "AI recommendations are not configured."
                )
            }), 503

        if not TMDB_READ_ACCESS_TOKEN:

            return jsonify({
                "error": (
                    "Movie database is not configured."
                )
            }), 503

        # --------------------------------------------------
        # FETCH TMDB CANDIDATES
        # --------------------------------------------------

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
                "error": (
                    "No titles were found. Please try again."
                )
            }), 404

        # --------------------------------------------------
        # PREPARE CANDIDATES FOR GROQ
        # --------------------------------------------------

        candidate_list = []

        for item in candidates[:30]:

            candidate_list.append({

                "id": item.get("id"),

                "title": (
                    item.get("title")
                    or item.get("name")
                ),

                "overview": item.get(
                    "overview",
                    ""
                ),

                "release_date": (
                    item.get("release_date")
                    or item.get("first_air_date")
                ),

                "vote_average": item.get(
                    "vote_average"
                ),

                "genre_ids": item.get(
                    "genre_ids",
                    []
                )
            })

        # --------------------------------------------------
        # BUILD AI PROMPT
        # --------------------------------------------------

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

        # --------------------------------------------------
        # GET GROQ RESPONSE
        # --------------------------------------------------

        ai_response = groq_generate(prompt)

        # --------------------------------------------------
        # PARSE JSON
        # --------------------------------------------------

        cleaned = ai_response.strip()

        if cleaned.startswith("```"):

            cleaned = cleaned.split(
                "\n",
                1
            )[-1]

            cleaned = cleaned.rsplit(
                "```",
                1
            )[0].strip()

        result = json.loads(cleaned)

        if not isinstance(result, dict):
            raise json.JSONDecodeError(
                "Invalid response structure",
                cleaned,
                0
            )

        # --------------------------------------------------
        # VALIDATE RECOMMENDATION IDS
        # --------------------------------------------------

        valid_ids = {
            item.get("id")
            for item in candidate_list
        }

        recommendations = []

        ai_recommendations = result.get(
            "recommendations",
            []
        )

        if not isinstance(ai_recommendations, list):
            ai_recommendations = []

        for recommendation in ai_recommendations:

            if not isinstance(recommendation, dict):
                continue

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

            # Copy the original TMDB result.
            # Do not modify the original candidate.
            matched_item = dict(original)

            matched_item["reason"] = str(
                recommendation.get(
                    "reason",
                    ""
                )
            )[:500]

            recommendations.append(matched_item)

            if len(recommendations) >= 8:
                break

        # --------------------------------------------------
        # SEND RESPONSE TO FRONTEND
        # --------------------------------------------------

        return jsonify({

            "message": str(
                result.get(
                    "message",
                    "Here are some recommendations for your mood."
                )
            )[:500],

            "recommendations": recommendations,

            "total_results": len(recommendations)

        })

    except json.JSONDecodeError:

        logger.error(
            "Groq returned invalid JSON"
        )

        return jsonify({
            "error": (
                "The AI could not process the recommendations. "
                "Please try again."
            )
        }), 503

    except Exception as exc:

        return safe_api_error(
            "Recommendations",
            exc
        )


# --------------------------------------------------
# RATE LIMIT ERROR HANDLER
# --------------------------------------------------

@app.errorhandler(429)
def rate_limit_error(error):

    return jsonify({
        "error": (
            "Too many requests. "
            "Please wait a little and try again."
        )
    }), 429


# --------------------------------------------------
# GENERAL ERROR HANDLER
# --------------------------------------------------

@app.errorhandler(500)
def internal_error(error):

    logger.error(
        "An internal server error occurred"
    )

    return jsonify({
        "error": (
            "Something went wrong. "
            "Please try again later."
        )
    }), 500


# --------------------------------------------------
# START APPLICATION
# --------------------------------------------------

if __name__ == "__main__":

    port = int(
        os.environ.get("PORT", 5000)
    )

    app.run(
        host="0.0.0.0",
        port=port,
        debug=False
    )
