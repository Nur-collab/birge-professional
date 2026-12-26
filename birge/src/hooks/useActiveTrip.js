import { useCallback, useState } from 'react';
import { loadTrip, saveTrip } from '../utils/tripStorage';

export default function useActiveTrip() {
  const [activeTrip, setActiveTripState] = useState(loadTrip);

  // Обёртка setActiveTrip — поддерживает функциональный апдейтер и синхронно пишет/очищает localStorage
  const setActiveTrip = useCallback((tripOrUpdater) => {
    setActiveTripState((prev) => {
      const next = typeof tripOrUpdater === 'function' ? tripOrUpdater(prev) : tripOrUpdater;
      if (next !== prev) {
        saveTrip(next);
      }
      return next;
    });
  }, []);

  const clearActiveTrip = useCallback(() => {
    setActiveTripState(null);
    saveTrip(null);
  }, []);

  return { activeTrip, setActiveTrip, clearActiveTrip };
}
