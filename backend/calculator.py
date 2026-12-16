"""
Obscurity score calculation - OBJECTIVE approach like Obscurify.

Uses a custom curve optimized for real-world Letterboxd data distribution.
Most viewers have medians in the 500K-2M range, so we spread scores there.

Control points (watches -> score):
- 5M+  watches -> 5   (mega blockbuster only)
- 3M   watches -> 15  (major blockbusters)
- 2M   watches -> 25  (blockbusters)
- 1.5M watches -> 33  (mainstream hits)
- 1M   watches -> 42  (popular mainstream)
- 700K watches -> 50  (average)
- 500K watches -> 57  (slightly adventurous)
- 300K watches -> 65  (adventurous)
- 150K watches -> 73  (film enthusiast)
- 75K  watches -> 80  (cinephile)
- 30K  watches -> 87  (deep cuts)
- 10K  watches -> 93  (very obscure)
- 3K   watches -> 98  (extremely obscure)
"""

from collections import Counter
from statistics import median


# Control points: (watches, score) - carefully tuned for score diversity
# More granular in the 500K-2M range where most viewers fall
SCORE_CURVE = [
    (5_000_000, 5),
    (3_500_000, 10),
    (2_500_000, 18),
    (2_000_000, 25),
    (1_500_000, 33),
    (1_200_000, 39),
    (1_000_000, 45),
    (800_000, 51),
    (600_000, 56),
    (450_000, 61),
    (300_000, 67),
    (200_000, 72),
    (100_000, 78),
    (50_000, 84),
    (25_000, 89),
    (10_000, 94),
    (5_000, 97),
    (1_000, 99),
]


def calculate_obscurity_from_watches(watches: int | float) -> float:
    """
    Calculate obscurity score using piecewise linear interpolation.
    This gives us precise control over score distribution.
    """
    # Films with 0 watches are 100% obscure
    if watches <= 0:
        return 100.0
    
    # Handle edge cases
    if watches >= SCORE_CURVE[0][0]:
        return SCORE_CURVE[0][1]
    if watches <= SCORE_CURVE[-1][0]:
        return SCORE_CURVE[-1][1]
    
    # Find the two control points to interpolate between
    for i in range(len(SCORE_CURVE) - 1):
        upper_watches, upper_score = SCORE_CURVE[i]
        lower_watches, lower_score = SCORE_CURVE[i + 1]
        
        if lower_watches <= watches <= upper_watches:
            # Linear interpolation
            ratio = (upper_watches - watches) / (upper_watches - lower_watches)
            score = upper_score + ratio * (lower_score - upper_score)
            return score
    
    raise ValueError("Invalid watch count")


def _known(film: dict) -> bool:
    watches = film.get("letterboxd_watches")
    return type(watches) is int and watches >= 0


def get_film_obscurity(film: dict) -> tuple[float | None, str]:
    if not _known(film):
        return None, "missing_data"
    return calculate_obscurity_from_watches(film["letterboxd_watches"]), "letterboxd"


def _score(counts: list[int], bonus: float):
    if not counts:
        return None, None
    middle = median(counts)
    return min(100.0, calculate_obscurity_from_watches(middle) + bonus), middle


def calculate_obscurity_score(films: list[dict]) -> tuple[float | None, int | float | None]:
    counts = [f["letterboxd_watches"] for f in films if _known(f)]
    return _score(counts, calculate_diversity_bonus(films))


def _bounds(counts: list[int], missing: int, bonus: float):
    if not missing:
        return None
    # The median is monotone and the curve is nonincreasing. With two central
    # values even one unknown at twice the curve cutoff saturates their mean.
    high = 2 * SCORE_CURVE[0][0]
    low_score, _ = _score(counts + [high] * missing, bonus)
    high_score, _ = _score(counts + [0] * missing, bonus)
    return [round(low_score, 1), round(high_score, 1)]


def _highlight(film: dict) -> dict:
    return {
        "title": film.get("title"),
        "year": film.get("year"),
        "watches": film["letterboxd_watches"],
        "director": film.get("director"),
        "poster_path": film.get("poster_path"),
    }


def calculate_obscurity_stats(films: list[dict], username: str) -> dict:
    """Score and rank measured counts, keeping the full library for metadata."""
    ranked = sorted((f for f in films if _known(f)), key=lambda f: f["letterboxd_watches"])
    counts = [film["letterboxd_watches"] for film in ranked]
    bonus = calculate_diversity_bonus(films)
    obscurity_score, median_watches = _score(counts, bonus)

    # Genre breakdown
    genre_counts = Counter()
    for film in films:
        genre_counts.update(film.get('genres', []))
    top_genres = dict(genre_counts.most_common(10))
    
    # Decade breakdown
    decade_counts = Counter()
    for film in films:
        year = film.get('year')
        if year:
            decade_counts[f"{(year // 10) * 10}s"] += 1
    decade_breakdown = dict(sorted(decade_counts.items()))
    
    # Country breakdown
    country_counts = Counter()
    for film in films:
        country_counts.update(film.get('production_countries', []))
    country_breakdown = dict(country_counts.most_common())
    
    # Director breakdown
    director_counts = Counter()
    for film in films:
        director = film.get('director')
        if director:
            director_counts[director] += 1
    top_directors = dict(director_counts.most_common(10))
    
    # Rating distribution
    rating_counts = Counter()
    ratings = []
    for film in films:
        user_rating = film.get('user_rating')
        if user_rating is not None:
            ratings.append(user_rating)
            rating_counts[str(user_rating)] += 1
    
    average_rating = sum(ratings) / len(ratings) if ratings else None
    
    most_obscure = [_highlight(f) for f in ranked[:5]]
    most_mainstream = [_highlight(f) for f in reversed(ranked[-5:])]
    mood_analysis = calculate_mood_analysis(films)

    films_by_decade = {}
    for film in ranked:
        year = film.get("year")
        if year:
            picks = films_by_decade.setdefault(f"{(year // 10) * 10}s", [])
            if len(picks) < 5:
                score = calculate_obscurity_from_watches(film["letterboxd_watches"])
                picks.append({**_highlight(film), "obscurity_score": round(score, 1)})

    return {
        "username": username,
        "obscurity_score": round(obscurity_score, 1) if obscurity_score is not None else None,
        "watch_count_coverage": len(counts),
        "oldest_catalogue_entry": min((f["catalogue_date"] for f in ranked if f.get("catalogue_date")), default=None),
        "score_range": _bounds(counts, len(films) - len(counts), bonus),
        "total_films": len(films),
        "average_rating": round(average_rating, 2) if average_rating else None,
        "median_watches": median_watches,
        "top_genres": top_genres,
        "decade_breakdown": decade_breakdown,
        "country_breakdown": country_breakdown,
        "most_obscure_films": most_obscure,
        "most_mainstream_films": most_mainstream,
        "director_counts": top_directors,
        "rating_distribution": dict(sorted(rating_counts.items())),
        "mood_analysis": mood_analysis,
        "films_by_decade": films_by_decade,
    }


def calculate_diversity_bonus(films: list[dict]) -> float:
    """Small bonus for diverse taste. Max +3 points."""
    if not films:
        return 0
    
    bonus = 0
    n = len(films)
    
    # Non-US/UK films (max +1.5)
    non_anglophone = sum(
        1 for f in films 
        if f.get('production_countries') and 
        not any(c in f.get('production_countries', []) 
                for c in ['United States of America', 'USA', 'United Kingdom', 'UK'])
    )
    bonus += min(1.5, (non_anglophone / n) * 3) if n > 0 else 0
    
    # Pre-1980 films (max +1.5)
    classic_films = sum(1 for f in films if f.get('year') and f.get('year') < 1980)
    bonus += min(1.5, (classic_films / n) * 3) if n > 0 else 0
    
    return min(3, bonus)


def calculate_mood_analysis(films: list[dict]) -> dict[str, float]:
    """Analyze mood based on genres."""
    mood_mapping = {
        "Dark & Intense": ["Horror", "Thriller", "Crime", "War", "Mystery"],
        "Fun & Light": ["Comedy", "Animation", "Family", "Music"],
        "Emotional & Deep": ["Drama", "Romance", "History"],
        "Adventurous": ["Action", "Adventure", "Science Fiction", "Fantasy", "Western"],
        "Thought-Provoking": ["Documentary", "Mystery", "Science Fiction"]
    }
    
    mood_counts = {mood: 0 for mood in mood_mapping}
    total = 0
    
    for film in films:
        for genre in film.get('genres', []):
            for mood, genres in mood_mapping.items():
                if genre in genres:
                    mood_counts[mood] += 1
                    total += 1
    
    if total > 0:
        return {mood: round((count / total) * 100, 1) for mood, count in mood_counts.items()}
    return {mood: 0 for mood in mood_mapping}
