import React from 'react';
import { ChevronDown, Map as MapIcon } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { estimateWalkMinutes, passengerInitial } from '../../utils/pickupColors';

/**
 * Collapsible pickup cluster plan with driver broadcast and per-passenger walk breakdown.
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
 *   isDriver: boolean,
 *   pickupSent: boolean,
 *   pickupShareError?: string,
 *   onSharePickupInChat: () => void,
 *   currentUserId: number | null | undefined,
 *   pickupColorMap: Map<number, string>,
 *   selectedPassengerId: number | null,
 *   onFocusPassengerOnMap: (userId: number) => void,
 *   onSelectPassengerOnMap: (userId: number) => void,
 * }} props
 */
export default function TripPickupPlanSection({
  pickupPlan,
  myPickupEntry,
  isDriver,
  pickupSent,
  pickupShareError = '',
  onSharePickupInChat,
  currentUserId,
  pickupColorMap,
  selectedPassengerId,
  onFocusPassengerOnMap,
  onSelectPassengerOnMap,
}) {
  const { t } = useTranslation();

  if (!pickupPlan || !pickupPlan.stops?.length) return null;

  return (
    <details className="trip-pickup-card">
      <summary className="trip-pickup-summary">
        <span className="trip-pickup-summary-main">
          <span>{t('trip.pickup_title')}</span>
          <span className="trip-pickup-summary-pill">
            {myPickupEntry
              ? t('trip.pickup_summary_my', {
                index: myPickupEntry.stop.index,
                meters: myPickupEntry.pax.walk_distance_m ?? 0,
              })
              : t('trip.pickup_summary_stops', { count: pickupPlan.stops.length })}
          </span>
        </span>
        <ChevronDown size={16} className="trip-pickup-chevron" aria-hidden="true" />
      </summary>
      <div className="trip-pickup-body">
        {isDriver && (
          <>
            <button
              type="button"
              className="secondary-btn trip-pickup-send"
              disabled={pickupSent}
              onClick={onSharePickupInChat}
            >
              {pickupSent ? t('trip.pickup_sent') : t('trip.pickup_send_chat')}
            </button>
            {pickupShareError && (
              <p className="trip-cancel-error" role="alert" style={{ margin: '4px 0 0' }}>
                {pickupShareError}
              </p>
            )}
          </>
        )}
        {pickupPlan.summary && (
          <div className="trip-pickup-summary-text">{pickupPlan.summary}</div>
        )}
        {myPickupEntry && (
          <div className="trip-pickup-my-card">
            <div className="trip-pickup-my-title">{t('trip.pickup_my_plan_title')}</div>
            <div className="trip-pickup-my-row">
              <strong>{t('trip.pickup_my_board', { index: myPickupEntry.stop.index, place: myPickupEntry.stop.label })}</strong>
              <span>
                {t('trip.pickup_walk_min', {
                  meters: myPickupEntry.pax.walk_distance_m ?? 0,
                  minutes: estimateWalkMinutes(myPickupEntry.pax.walk_distance_m ?? 0),
                })}
              </span>
            </div>
            {(myPickupEntry.pax.dropoff_label || pickupPlan.driver_destination) && (
              <div className="trip-pickup-my-dropoff">
                {(myPickupEntry.pax.dropoff_walk_m ?? 0) >= 50
                  ? t('trip.pickup_dropoff_stop', {
                    place: myPickupEntry.pax.dropoff_label || pickupPlan.driver_destination,
                    meters: myPickupEntry.pax.dropoff_walk_m,
                  })
                  : t('trip.pickup_dropoff_same', {
                    place: myPickupEntry.pax.dropoff_label || pickupPlan.driver_destination,
                  })}
              </div>
            )}
            <button
              type="button"
              className="secondary-btn trip-pickup-map-btn"
              onClick={() => onFocusPassengerOnMap(Number(currentUserId))}
            >
              <MapIcon size={13} aria-hidden="true" />
              <span>{t('trip.pickup_show_on_map')}</span>
            </button>
          </div>
        )}
        <div className="trip-pickup-stops">
          {pickupPlan.stops.map((stop) => (
            <div key={stop.index} className="trip-pickup-stop">
              <div className="trip-pickup-stop-head">
                <strong>#{stop.index} · {stop.label}</strong>
                {stop.driver_shift_m >= 40 ? (
                  <span className="trip-pickup-spread">
                    {t('trip.pickup_driver_shift', { meters: stop.driver_shift_m })}
                  </span>
                ) : (
                  <span className="trip-pickup-spread">
                    {t('trip.pickup_on_driver_way')}
                  </span>
                )}
                {stop.spread_m > 0 && (
                  <span className="trip-pickup-spread">
                    {t('trip.pickup_spread', { meters: stop.spread_m })}
                  </span>
                )}
              </div>
              <div className="trip-pickup-pax-list">
                {(stop.passengers || []).map((p) => {
                  const uid = Number(p.user_id);
                  const color = pickupColorMap.get(uid) || '#2563eb';
                  const isSelected = selectedPassengerId === uid;
                  const walkM = p.walk_distance_m ?? 0;
                  const walkMin = estimateWalkMinutes(walkM);
                  const isFar = walkM >= 500;
                  const dropWalkM = p.dropoff_walk_m ?? 0;
                  const dropLabel = p.dropoff_label || pickupPlan.driver_destination;
                  return (
                    <button
                      key={uid}
                      type="button"
                      className={`trip-pickup-pax-row ${isSelected ? 'is-selected' : ''}`}
                      onClick={() => onSelectPassengerOnMap(uid)}
                      aria-pressed={isSelected}
                    >
                      <span className="trip-pickup-pax-dot" style={{ background: color }} aria-hidden="true">
                        {passengerInitial(p.name, uid)}
                      </span>
                      <div className="trip-pickup-pax-info">
                        <div className="trip-pickup-pax-top">
                          <span className="trip-pickup-pax-name">{p.name || `#${uid}`}</span>
                          {p.on_route && (
                            <span className="trip-pickup-badge is-good">{t('trip.pickup_on_route')}</span>
                          )}
                          {isFar && (
                            <span className="trip-pickup-badge is-far">{t('trip.pickup_far_badge')}</span>
                          )}
                        </div>
                        {p.origin && (
                          <div className="trip-pickup-pax-meta">
                            {t('trip.pickup_from_label', { place: p.origin })}
                          </div>
                        )}
                        <div className="trip-pickup-pax-metrics">
                          <span>
                            {walkMin > 0
                              ? t('trip.pickup_walk_min', { meters: walkM, minutes: walkMin })
                              : t('trip.pickup_walk', { meters: walkM })}
                          </span>
                        </div>
                        <div className="trip-pickup-pax-meta">
                          {dropLabel
                            ? (dropWalkM >= 50
                              ? t('trip.pickup_dropoff_stop', { place: dropLabel, meters: dropWalkM })
                              : t('trip.pickup_dropoff_same', { place: dropLabel }))
                            : (p.dropoff_delta_m >= 50
                              ? t('trip.pickup_dropoff_delta', { meters: p.dropoff_delta_m })
                              : null)}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </div>
    </details>
  );
}
