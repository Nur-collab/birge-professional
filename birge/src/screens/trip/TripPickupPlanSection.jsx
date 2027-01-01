import React from 'react';
import { ChevronDown, MapPin } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { estimateWalkMinutes, passengerInitial } from '../../utils/pickupColors';

/**
 * Deduplicated passenger pickup/dropoff card with optional compact fellow-passengers list.
 * Driver view renders unified passenger+route cards directly inside Trip.jsx.
 * @param {{
 *   pickupPlan: {
 *     summary?: string,
 *     driver_destination?: string,
 *     stops?: Array<{
 *       index: number,
 *       label: string,
 *       driver_shift_m?: number,
 *       spread_m?: number,
 *       passengers?: Array<{
 *         user_id: number | string,
 *         name?: string,
 *         origin?: string,
 *         on_route?: boolean,
 *         walk_distance_m?: number,
 *         dropoff_walk_m?: number,
 *         dropoff_label?: string,
 *         dropoff_delta_m?: number,
 *       }>,
 *     }>,
 *   } | null,
 *   myPickupEntry: {
 *     stop: { index: number, label: string },
 *     pax: { walk_distance_m?: number, dropoff_walk_m?: number, dropoff_label?: string },
 *   } | null,
 *   currentUserId: number | null | undefined,
 *   pickupColorMap: Map<number, string>,
 *   selectedPassengerId: number | null,
 *   onSelectPassengerOnMap: (userId: number) => void,
 *   showMap?: boolean,
 *   driverDestination?: string,
 * }} props
 */
export default function TripPickupPlanSection({
  pickupPlan,
  myPickupEntry,
  currentUserId,
  pickupColorMap,
  selectedPassengerId,
  onSelectPassengerOnMap,
  driverDestination = '',
}) {
  const { t } = useTranslation();

  const stops = pickupPlan?.stops || [];
  if (!pickupPlan || stops.length === 0) return null;

  const myId = currentUserId != null ? Number(currentUserId) : null;
  const fellowItems = [];
  for (const stop of stops) {
    for (const p of stop.passengers || []) {
      const uid = Number(p.user_id);
      if (myId != null && uid === myId) continue;
      fellowItems.push({ stop, p, uid });
    }
  }

  const destRef = pickupPlan.driver_destination || driverDestination;

  return (
    <div className="trip-passenger-plan">
      {myPickupEntry && (
        <button
          type="button"
          className={`trip-my-stop-card${selectedPassengerId === myId ? ' is-selected' : ''}`}
          onClick={() => myId != null && onSelectPassengerOnMap(myId)}
          aria-pressed={selectedPassengerId === myId}
        >
          <span
            className="trip-stop-num-badge"
            style={{ background: (myId != null && pickupColorMap.get(myId)) || 'var(--primary)' }}
          >
            #{myPickupEntry.stop.index}
          </span>
          <span className="trip-my-stop-body">
            <span className="trip-my-stop-top">
              <strong className="trip-my-stop-label">{myPickupEntry.stop.label}</strong>
              <span className="trip-my-stop-walk">
                {t('trip.pickup_walk_min', {
                  meters: myPickupEntry.pax.walk_distance_m ?? 0,
                  minutes: estimateWalkMinutes(myPickupEntry.pax.walk_distance_m ?? 0),
                })}
              </span>
            </span>
            <span className="trip-my-stop-dropoff">
              <MapPin size={12} aria-hidden="true" />
              <span>
                {(myPickupEntry.pax.dropoff_walk_m ?? 0) >= 50 && myPickupEntry.pax.dropoff_label
                  ? t('trip.pickup_dropoff_stop', {
                    place: myPickupEntry.pax.dropoff_label,
                    meters: myPickupEntry.pax.dropoff_walk_m,
                  })
                  : (myPickupEntry.pax.dropoff_label && myPickupEntry.pax.dropoff_label !== destRef
                    ? myPickupEntry.pax.dropoff_label
                    : t('trip.to_destination'))}
              </span>
            </span>
          </span>
        </button>
      )}

      {fellowItems.length > 0 && (
        <details className="trip-fellow-details">
          <summary className="trip-fellow-summary">
            <span>{t('trip.fellow_passengers', { count: fellowItems.length })}</span>
            <ChevronDown size={15} className="trip-pickup-chevron" aria-hidden="true" />
          </summary>
          <div className="trip-fellow-list">
            {fellowItems.map(({ stop, p, uid }) => {
              const color = pickupColorMap.get(uid) || '#2563eb';
              const isSelected = selectedPassengerId === uid;
              const walkM = p.walk_distance_m ?? 0;
              const walkMin = estimateWalkMinutes(walkM);
              return (
                <button
                  key={uid}
                  type="button"
                  className={`trip-pickup-pax-row${isSelected ? ' is-selected' : ''}`}
                  onClick={() => onSelectPassengerOnMap(uid)}
                  aria-pressed={isSelected}
                >
                  <span className="trip-pickup-pax-dot" style={{ background: color }} aria-hidden="true">
                    {passengerInitial(p.name, uid)}
                  </span>
                  <span className="trip-pickup-pax-info">
                    <span className="trip-pickup-pax-top">
                      <span className="trip-pickup-pax-name">{p.name || `#${uid}`}</span>
                      <span className="trip-stop-tag">#{stop.index}</span>
                    </span>
                    <span className="trip-pickup-pax-meta">
                      {stop.label}
                      {' · '}
                      {walkMin > 0
                        ? t('trip.pickup_walk_min', { meters: walkM, minutes: walkMin })
                        : t('trip.pickup_walk', { meters: walkM })}
                    </span>
                  </span>
                </button>
              );
            })}
          </div>
        </details>
      )}
    </div>
  );
}
