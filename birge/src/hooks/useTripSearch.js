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
  setActiveTrip,
  setActiveTab,
  showNotification,
}) {
  const [matches, setMatches] = useState([]);
  const [isSearching, setIsSearching] = useState(false);
  const [searchCriteria, setSearchCriteria] = useState(null);
  const [myTripId, setMyTripId] = useState(null);
  const mountedRef = useRef(true);
  const skeletonTimerRef = useRef(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearTimeout(skeletonTimerRef.current);
    };
  }, []);

  const handleSearch = async (tripData) => {
    if (!currentUser) return showNotification(i18n.t('common.error'), i18n.t('hooks.user_load_error'));

    clearTimeout(skeletonTimerRef.current);
    clearMatchRequestIds(currentUser.id);
    // Очищаем старую поездку из localStorage чтобы избежать конфликтов
    setActiveTrip(null);
    setMyTripId(null);

    setActiveTab('matches');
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
      if (!mountedRef.current) return;
      setMyTripId(createdTrip.id);

      if (tripData.role === 'driver') {
        setCurrentUser((prev) => ({ ...prev, trips_today: (prev?.trips_today || 0) + 1 }));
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
        new Promise((resolve) => {
          skeletonTimerRef.current = setTimeout(resolve, MIN_SKELETON_MS);
        }),
      ]);
      if (!mountedRef.current) return;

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
      if (!mountedRef.current) return;
      setIsSearching(false);
      setActiveTab('home');
      showNotification(i18n.t('common.error'), error.message || i18n.t('hooks.search_failed'));
    }
  };

  const handleCancelSearch = async () => {
    clearTimeout(skeletonTimerRef.current);
    // Удаляем поездку из БД, чтобы не путала другим пользователям
    if (myTripId) {
      try {
        // Driver searches are active rides and must be cancelled through the
        // status endpoint; DELETE is only for passenger search cleanup.
        if (searchCriteria?.role === 'driver') {
          await api.updateTripStatus(myTripId, 'cancelled');
        } else {
          await api.cancelTrip(myTripId);
        }
      } catch (e) {
        showNotification(i18n.t('common.error'), e.message);
        return;
      }
    }
    setMatches([]);
    setIsSearching(false);
    setMyTripId(null);
    setSearchCriteria(null);
    setActiveTab('home');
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
