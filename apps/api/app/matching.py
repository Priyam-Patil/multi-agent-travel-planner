"""Associate generated activities with sourced places without inventing coordinates."""

import re
import unicodedata

from app.schemas import Attraction, DailyPlan


def normalized(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).casefold()
    return " ".join(re.findall(r"[a-z0-9]+", value))


def link_attractions(days: list[DailyPlan], attractions: list[Attraction]) -> list[DailyPlan]:
    by_id = {place.id: place for place in attractions if place.id}
    for day in days:
        for activity in day.activities:
            if activity.attraction_id in by_id:
                place = by_id[activity.attraction_id]
                name = normalized(place.name)
                if name and name in normalized(activity.title):
                    continue
            activity.attraction_id = None
            title = normalized(activity.title)
            matches = [place for place in attractions if normalized(place.name) == title]
            if not matches:
                # Require a distinctive full place name; broad token overlap is ambiguous.
                matches = [place for place in attractions if len(normalized(place.name)) >= 8
                           and normalized(place.name) in title]
            if len(matches) == 1:
                activity.attraction_id = matches[0].id
    return days
