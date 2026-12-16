"""Letterboxd film genres. Themes and mini-themes must not count as genres."""

GENRES = (
    "Action", "Adventure", "Animation", "Comedy", "Crime", "Documentary",
    "Drama", "Family", "Fantasy", "History", "Horror", "Music", "Mystery",
    "Romance", "Science Fiction", "Thriller", "TV Movie", "War", "Western",
)

_NAMES = {genre.casefold(): genre for genre in GENRES}
_NAMES.update({"sci-fi": "Science Fiction", "sci fi": "Science Fiction",
               "science-fiction": "Science Fiction", "tv-movie": "TV Movie"})


def clean_genres(genres: list[str]) -> list[str]:
    """Keep unique recognized genres in source order, even for older mixed rows."""
    if not isinstance(genres, (list, tuple)):
        return []
    result = []
    for value in genres:
        if isinstance(value, str):
            name = _NAMES.get(" ".join(value.split()).casefold())
            if name and name not in result:
                result.append(name)
    return result
