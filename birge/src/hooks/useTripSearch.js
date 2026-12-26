import { useEffect, useRef, useState } from 'react';
import i18n from '../i18n';
import { api } from '../utils/api';
import { attachHasMore, defaultSeats, readHasMore } from '../utils/api/trips';
import { mapMatchTrip } from '../utils/mapMatchTrip';
import { clearMatchRequestIds } from '../utils/matchRequestStorage';

const MIN_SKELETON_MS = 450;

export default function useTripSearch({
  currentUser,
  setCurrentUser,
  setActiveTrip: _setActiveTrip,
  setActiveTab,
  showNotification,
}) {
  const [matches, setMatches] = useState([]);
  const [isSearching, setIsSearching] = useState(false);
  const [searchCriteria, setSearchCriteria] = useState(null);
  const [myTripId, setMyTripId] = useState(null);
  const mountedRef = useRef(true);
  const searchRunRef = useRef(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const cancelSearchTrip = async (tripId, role) => {
    // Driver searches are active rides and must be cancelled through the
    // status endpoint; DELETE is only for passenger search cleanup.
    if (role === 'driver') {
      await api.updateTripStatus(tripId, 'cancelled');
    } else {
      await api.cancelTrip(tripId);
    }
  };

  const discardSearchTrip = async (run, tripId, role) => {
    if (!tripId || run.cancelledTripId === tripId) return;
    run.cancelledTripId = tripId;
    try {
      await cancelSearchTrip(tripId, role);
    } catch {
      // Cleanup is best-effort: the local search must still close.
    }
  };

  const resetSearch = () => {
    searchRunRef.current = null;
    setMatches([]);
    setIsSearching(false);
    setMyTripId(null);
    setSearchCriteria(null);
    setActiveTab('home');
  };

  const handleSearch = async (tripData) => {
    if (!currentUser) return showNotification(i18n.t('common.error'), i18n.t('hooks.user_load_error'));

    const run = { cancelledTripId: null };
    searchRunRef.current = run;
    const isCurrentSearch = () => mountedRef.current && searchRunRef.current === run;
    clearMatchRequestIds(currentUser.id);
    setMyTripId(null);
    let createdTripId = null;
    let incrementedQuota = false;

    setMatches([]);
    setIsSearching(true);
    setSearchCriteria(tripData);

    try {
      const apiTripData = {
        role: tripData.role,
        origin: tripData.from,
        destination: tripData.to,
        time: tripData.time,
        date: tripData.date || null,
        seats: tripData.seats || defaultSeats(tripData.role),
        price_per_seat: tripData.price || 0,
        price_negotiable: Boolean(tripData.price_negotiable),
        ...(tripData.origin_lat != null ? { origin_lat: tripData.origin_lat } : {}),
        ...(tripData.origin_lng != null ? { origin_lng: tripData.origin_lng } : {}),
        ...(tripData.dest_lat != null ? { dest_lat: tripData.dest_lat } : {}),
        ...(tripData.dest_lng != null ? { dest_lng: tripData.dest_lng } : {}),
        ...(tripData.recurrence_days ? { recurrence_days: tripData.recurrence_days } : {}),
      };

      const createdTrip = await api.createTrip(apiTripData);
      createdTripId = createdTrip.id;
      if (!isCurrentSearch()) {
        await discardSearchTrip(run, createdTripId, tripData.role);
        return;
      }
      setMyTripId(createdTrip.id);
      setActiveTab('matches');

      if (tripData.role === 'driver') {
        incrementedQuota = true;
        setCurrentUser((prev) => (prev ? { ...prev, trips_today: (prev.trips_today || 0) + 1 } : prev));
      }

      const coordsPayload = (
        tripData.origin_lat != null
        || tripData.origin_lng != null
        || tripData.dest_lat != null
        || tripData.dest_lng != null
      ) ? {
        origin_lat: tripData.origin_lat,
        origin_lng: tripData.origin_lng,
        dest_lat: tripData.dest_lat,
        dest_lng: tripData.dest_lng,
      } : null;

      // The seats of the created trip are the seat limit for both the list and
      // the first-message permission, so search asks for that trip explicitly.
      // Keep them on the criteria too: Matches' auto-poll reuses this object.
      const searchSeats = createdTrip.seats || apiTripData.seats;
      setSearchCriteria({ ...tripData, seats: searchSeats });
      const [foundMatches] = await Promise.all([
        api.findMatches(
          currentUser.id,
          tripData.role,
          tripData.from,
          tripData.to,
          tripData.time,
          searchSeats,
          tripData.date || null,
          coordsPayload,
          createdTrip.id
        ),
        new Promise((resolve) => setTimeout(resolve, MIN_SKELETON_MS)),
      ]);
      if (!isCurrentSearch()) {
        await discardSearchTrip(run, createdTripId, tripData.role);
        return;
      }

      const mappedMatches = attachHasMore(
        (foundMatches || []).map(mapMatchTrip),
        readHasMore(foundMatches),
      );
      setMatches(mappedMatches);
      setIsSearching(false);

      if (mappedMatches.length > 0) {
        showNotification(i18n.t('hooks.found_title'), i18n.t('hooks.found_count', { count: mappedMatches.length }));
      } else {
        showNotification(i18n.t('hooks.not_found_title'), i18n.t('hooks.not_found_desc'));
      }
    } catch (error) {
      if (incrementedQuota) {
        setCurrentUser((prev) => (
          prev ? { ...prev, trips_today: Math.max(0, (prev.trips_today || 0) - 1) } : prev
        ));
      }
      if (isCurrentSearch()) {
        if (createdTripId != null) {
          resetSearch();
        } else {
          // Keep Dashboard mounted with the user's entered form intact when createTrip fails (e.g. 429 quota).
          searchRunRef.current = null;
          setIsSearching(false);
          setMatches([]);
          setMyTripId(null);
          setSearchCriteria(null);
        }
        showNotification(i18n.t('common.error'), error.message || i18n.t('hooks.search_failed'));
      }
      // The search trip was already created, so cancel it before closing the
      // search; otherwise it stays in the database as an orphan.
      await discardSearchTrip(run, createdTripId, tripData.role);
    }
  };

  const handleCancelSearch = async () => {
    const run = searchRunRef.current;
    // Удаляем поездку из БД, чтобы не путала другим пользователям
    if (myTripId) {
      if (run) run.cancelledTripId = myTripId;
      try {
        await cancelSearchTrip(myTripId, searchCriteria?.role);
      } catch (e) {
        if (run) run.cancelledTripId = null;
        showNotification(i18n.t('common.error'), e.message);
        return;
      }
    }
    if (searchRunRef.current !== run) return;
    resetSearch();
  };

  return {
    matches,
    setMatches,
    isSearching,
    searchCriteria,
    setSearchCriteria,
    myTripId,
    setMyTripId,
    handleSearch,
    handleCancelSearch,
  };
}
