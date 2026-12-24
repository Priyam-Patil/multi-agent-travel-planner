from datetime import date, timedelta

from app.matching import link_attractions
from app.schemas import Activity, Attraction, DailyPlan, SourceReference


def test_activity_ids_are_validated_and_normalized_names_can_link():
    place = Attraction(
        id="wikipedia:123",
        name="Museu Nacional de Arte Antiga",
        latitude=38.704,
        longitude=-9.162,
        source=SourceReference(label="Wikipedia", provenance="verified_live"),
    )
    day = DailyPlan(
        day=1,
        date=date.today() + timedelta(days=7),
        title="Museums",
        activities=[
            Activity(title="Visit Museu Nacional de Arte Antiga", attraction_id="made-up"),
            Activity(title="A local market", attraction_id="made-up"),
            Activity(title="Unrelated landmark", attraction_id=place.id),
        ],
    )
    link_attractions([day], [place])
    assert day.activities[0].attraction_id == place.id
    assert day.activities[1].attraction_id is None
    assert day.activities[2].attraction_id is None
