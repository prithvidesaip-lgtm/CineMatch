import os, re, json, time
from functools import wraps
from flask import Flask, render_template, request, jsonify
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from dotenv import load_dotenv
import requests

load_dotenv()
app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["120 per hour"],
    storage_uri=os.getenv("RATELIMIT_STORAGE_URI", "memory://")
)

TMDB_BASE = "https://api.themoviedb.org/3"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

# Add your credentials in the .env file or your hosting provider's environment settings.
TMDB_READ_ACCESS_TOKEN = os.getenv("TMDB_READ_ACCESS_TOKEN", "").strip()
TMDB_API_KEY = os.getenv("TMDB_API_KEY", "").strip()  # Optional alternative
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
DEFAULT_REGION = "IN"

_session = requests.Session()
_cache = {}
CACHE_SECONDS = 300

def cached(key):
    item = _cache.get(key)
    if item and time.time() - item[0] < CACHE_SECONDS:
        return item[1]
    return None

def cache_set(key, value):
    _cache[key] = (time.time(), value)

def tmdb_get(path, params=None):
    params = dict(params or {})
    headers = {"accept": "application/json"}
    if TMDB_READ_ACCESS_TOKEN:
        headers["Authorization"] = f"Bearer {TMDB_READ_ACCESS_TOKEN}"
    elif TMDB_API_KEY:
        params["api_key"] = TMDB_API_KEY
    else:
        raise RuntimeError("TMDB credentials are missing. Add TMDB_READ_ACCESS_TOKEN to your environment.")
    response = _session.get(f"{TMDB_BASE}{path}", params=params, headers=headers, timeout=15)
    if response.status_code == 401:
        raise RuntimeError("TMDB rejected the credentials. Check your TMDB token.")
    response.raise_for_status()
    return response.json()

def gemini_generate(prompt):
    if not GEMINI_API_KEY:
        raise RuntimeError("Gemini is not configured yet. Add GEMINI_API_KEY to your environment.")
    url = f"{GEMINI_BASE}/{GEMINI_MODEL}:generateContent"
    response = _session.post(
        url,
        params={"key": GEMINI_API_KEY},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.7, "maxOutputTokens": 900}
        },
        timeout=30
    )
    if response.status_code in (401, 403):
        raise RuntimeError("Gemini rejected the API key. Check your Gemini credentials.")
    if response.status_code == 429:
        raise RuntimeError("Gemini usage limit reached. Please try again later.")
    response.raise_for_status()
    data = response.json()
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("Gemini returned an unexpected response. Please try again.")

def clean_region(value):
    value = (value or DEFAULT_REGION).upper()
    return value if re.fullmatch(r"[A-Z]{2}", value) else DEFAULT_REGION

def media_details(item, media_type):
    return {
        "id": item.get("id"),
        "media_type": media_type,
        "title": item.get("title") or item.get("name") or "Untitled",
        "overview": item.get("overview") or "",
        "poster_path": item.get("poster_path"),
        "backdrop_path": item.get("backdrop_path"),
        "release_date": item.get("release_date") or item.get("first_air_date") or "",
        "vote_average": item.get("vote_average"),
        "vote_count": item.get("vote_count"),
        "genre_ids": item.get("genre_ids", []),
        "original_language": item.get("original_language", ""),
    }

def tmdb_candidates(media_type="all", query=None, genre=None, page=1, region=DEFAULT_REGION):
    if media_type not in ("all", "movie", "tv"):
        media_type = "all"
    if query:
        if media_type == "all":
            data = tmdb_get("/search/multi", {"query": query, "include_adult": "false", "page": page})
        else:
            data = tmdb_get(f"/search/{media_type}", {"query": query, "include_adult": "false", "page": page})
    elif media_type == "all":
        data = tmdb_get("/trending/all/week", {"page": page})
    else:
        data = tmdb_get(f"/discover/{media_type}", {
            "sort_by": "popularity.desc", "include_adult": "false", "page": page,
            "with_genres": genre or ""
        })
    results = []
    for item in data.get("results", []):
        kind = item.get("media_type") or media_type
        if kind not in ("movie", "tv"):
            continue
        results.append(media_details(item, kind))
    return results

@app.get("/")
def home():
    return render_template("index.html")

@app.get("/health")
def health():
    return jsonify({"status": "ok"})

@app.get("/api/config")
def config():
    return jsonify({
        "tmdb_ready": bool(TMDB_READ_ACCESS_TOKEN or TMDB_API_KEY),
        "gemini_ready": bool(GEMINI_API_KEY),
        "default_region": DEFAULT_REGION
    })

@app.get("/api/trending")
@limiter.limit("60 per hour")
def trending():
    try:
        key = "trending"
        data = cached(key)
        if data is None:
            data = tmdb_candidates("all")
            cache_set(key, data)
        return jsonify({"results": data[:20]})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503

@app.get("/api/genres")
def genres():
    try:
        movie = tmdb_get("/genre/movie/list", {"language": "en"})
        tv = tmdb_get("/genre/tv/list", {"language": "en"})
        return jsonify({"movie": movie.get("genres", []), "tv": tv.get("genres", [])})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503

@app.get("/api/discover")
@limiter.limit("60 per hour")
def discover():
    kind = request.args.get("type", "movie")
    genre = request.args.get("genre", "")
    page = max(1, min(int(request.args.get("page", "1")), 5))
    try:
        return jsonify({"results": tmdb_candidates(kind, genre=genre, page=page)[:20]})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503

@app.get("/api/search")
@limiter.limit("30 per minute")
def search():
    q = (request.args.get("q") or "").strip()[:100]
    kind = request.args.get("type", "all")
    if len(q) < 2:
        return jsonify({"results": []})
    try:
        return jsonify({"results": tmdb_candidates(kind, query=q)[:20]})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503

@app.get("/api/providers/<media_type>/<int:item_id>")
@limiter.limit("60 per hour")
def providers(media_type, item_id):
    if media_type not in ("movie", "tv"):
        return jsonify({"error": "Invalid title type."}), 400
    region = clean_region(request.args.get("region"))
    try:
        data = tmdb_get(f"/{media_type}/{item_id}/watch/providers")
        region_data = data.get("results", {}).get(region, {})
        groups = []
        for group in ("flatrate", "free", "ads", "rent", "buy"):
            providers_list = region_data.get(group, [])
            if providers_list:
                groups.append({
                    "type": group,
                    "label": {"flatrate":"Subscription", "free":"Free", "ads":"Free with ads",
                              "rent":"Rent", "buy":"Buy"}.get(group, group.title()),
                    "providers": [{
                        "name": p.get("provider_name"),
                        "logo": ("https://image.tmdb.org/t/p/w92" + p["logo_path"]) if p.get("logo_path") else None
                    } for p in providers_list]
                })
        return jsonify({"region": region, "link": region_data.get("link"), "groups": groups})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503

@app.post("/api/recommend")
@limiter.limit("8 per hour")
def recommend():
    body = request.get_json(silent=True) or {}
    prompt_text = str(body.get("prompt", "")).strip()[:500]
    mood = str(body.get("mood", "")).strip()[:60]
    kind = body.get("type", "all")
    if kind not in ("all", "movie", "tv"):
        kind = "all"
    if not prompt_text and not mood:
        return jsonify({"error": "Tell us what you feel like watching or choose a mood."}), 400
    try:
        candidates = tmdb_candidates(kind)[:35]
        if not candidates:
            return jsonify({"results": [], "message": "No titles found right now."})
        compact = [{
            "id": x["id"], "media_type": x["media_type"], "title": x["title"],
            "overview": x["overview"][:450], "genres": x["genre_ids"],
            "rating": x["vote_average"], "year": x["release_date"][:4]
        } for x in candidates]
        instruction = f"""
You are CineMatch, a careful movie and TV recommendation assistant.
User request: {prompt_text or "Recommend something matching this mood."}
Mood: {mood or "Not specified"}
Preferred type: {kind}
Choose up to 8 titles ONLY from the candidate list below. Never invent a title or ID.
Return ONLY valid JSON in this exact shape:
{{"picks":[{{"id":123,"media_type":"movie","reason":"One concise reason tailored to the request."}}]}}
Candidate list:
{json.dumps(compact, ensure_ascii=False)}
"""
        raw = gemini_generate(instruction)
        match = re.search(r"\{[\s\S]*\}", raw)
        if not match:
            raise RuntimeError("The AI response could not be read. Please try again.")
        parsed = json.loads(match.group(0))
        by_key = {(x["media_type"], x["id"]): x for x in candidates}
        picks = []
        for pick in parsed.get("picks", [])[:8]:
            try:
                key = (pick.get("media_type"), int(pick.get("id")))
                item = by_key.get(key)
                if item:
                    item = dict(item)
                    item["reason"] = str(pick.get("reason", "A possible match for your request."))[:280]
                    picks.append(item)
            except (ValueError, TypeError, AttributeError):
                continue
        return jsonify({"results": picks, "message": "" if picks else "I couldn't find a strong match. Try describing the kind of story you want."})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 503

@app.errorhandler(429)
def ratelimit_handler(e):
    return jsonify({"error": "Too many requests. Please wait a little and try again."}), 429

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=False)
