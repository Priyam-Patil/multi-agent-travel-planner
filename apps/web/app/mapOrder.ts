type IdentifiedPlace = { id?: string | null };
type ActivityStop = { attraction_id?: string | null };

/** Preserve the exact sequence of sourced activities, including repeated stops. */
export function orderedDayPlaces<T extends IdentifiedPlace>(activities: ActivityStop[], places: T[]): T[] {
  const byId = new Map(places.filter(place => place.id).map(place => [place.id, place]));
  return activities.flatMap(activity => {
    const place = activity.attraction_id && byId.get(activity.attraction_id);
    return place ? [place] : [];
  });
}
