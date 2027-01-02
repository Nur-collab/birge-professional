import React, { useState } from 'react';
import { ChevronDown, CreditCard, Minus, Plus, Repeat, Users } from 'lucide-react';
import { useTranslation } from 'react-i18next';

const WEEKDAY_INDICES = [0, 1, 2, 3, 4, 5, 6];
const KG_PRICE_PRESETS = [50, 80, 100, 150];
const MAX_CARPOOL_SEATS = 6;

export default function DriverParameters({
  role = 'driver',
  showDetails,
  onToggleDetails,
  seats,
  onChangeSeats,
  price,
  onChangePrice,
  negotiable = false,
  onToggleNegotiable,
  recurrenceDays = [],
  onToggleRecurrenceDay,
}) {
  const { t } = useTranslation();
  const isDriver = role === 'driver';
  const [showRecurrence, setShowRecurrence] = useState(() => recurrenceDays.length > 0);

  const seatWord = seats === 1
    ? t('dash.seat_one')
    : seats < 5
      ? t('dash.seat_few')
      : t('dash.seat_many');

  const seatsLabel = isDriver ? t('dash.seats_free') : t('dash.seats_passenger');
  const seatsCountAria = isDriver
    ? t('dash.seats_count_aria', { count: seats })
    : t('dash.seats_count_passenger_aria', { count: seats });
  const summaryPrice = negotiable
    ? t('dash.negotiable_short')
    : price > 0
      ? `${price} ${t('common.som')}`
      : t('dash.free_lower');

  const panelExpanded = isDriver ? true : showDetails;

  return (
    <>
      {!isDriver && (
        <button
          type="button"
          className="compact-disclosure driver-summary"
          onClick={onToggleDetails}
          aria-expanded={showDetails}
          aria-controls="driver-parameters-panel"
        >
          <span className="compact-disclosure-main">
            <Users size={16} aria-hidden="true" />
            <span>{t('dash.trip_details')}</span>
          </span>
          <span className="driver-summary-value">
            {seats} {seatWord} · {summaryPrice}
          </span>
          <ChevronDown
            size={17}
            className={`compact-disclosure-chevron ${showDetails ? 'open' : ''}`}
            aria-hidden="true"
          />
        </button>
      )}

      {panelExpanded && (
        <div className="driver-parameters-card" id="driver-parameters-panel">
          <div className="parameter-row">
            <div className="param-label-group">
              <Users size={16} className="text-muted" aria-hidden="true" />
              <span className="param-title">{seatsLabel}</span>
            </div>
            <div className="stepper-box">
              <button
                type="button"
                className="stepper-btn"
                onClick={() => onChangeSeats(Math.max(1, seats - 1))}
                disabled={seats <= 1}
                aria-label={t('dash.seats_dec_aria')}
              >
                <Minus size={14} aria-hidden="true" />
              </button>
              <span
                className="stepper-value"
                role="status"
                aria-live="polite"
                aria-label={seatsCountAria}
              >
                {seats}
              </span>
              <button
                type="button"
                className="stepper-btn"
                onClick={() => onChangeSeats(Math.min(MAX_CARPOOL_SEATS, seats + 1))}
                disabled={seats >= MAX_CARPOOL_SEATS}
                aria-label={t('dash.seats_inc_aria')}
              >
                <Plus size={14} aria-hidden="true" />
              </button>
            </div>
          </div>

          <div className="parameter-row">
            <div className="param-label-group">
              <CreditCard size={16} className="text-muted" aria-hidden="true" />
              <span className="param-title">
                {isDriver ? t('dash.price_per_seat') : t('dash.price_ready_to_pay')}
              </span>
            </div>
            {negotiable ? (
              <span className="param-title" style={{ color: 'var(--text-muted)' }}>
                {t('dash.negotiable_short')}
              </span>
            ) : (
              <div className="price-input-wrap">
                <input
                  type="number"
                  aria-label={isDriver ? t('dash.price_per_seat_aria') : t('dash.price_ready_to_pay_aria')}
                  min="0"
                  max="9999"
                  step="1"
                  value={price || ''}
                  onChange={(e) => onChangePrice(Math.min(9999, Math.max(0, parseInt(e.target.value, 10) || 0)))}
                  placeholder="0"
                  className="price-number-input"
                />
                <span className="currency-label">{t('common.som_upper')}</span>
              </div>
            )}
          </div>

          {typeof onToggleNegotiable === 'function' && (
            <div className="price-presets-row" role="group" aria-label={t('dash.price_presets_aria')}>
              {KG_PRICE_PRESETS.map((preset) => {
                const active = !negotiable && Number(price) === preset;
                return (
                  <button
                    key={preset}
                    type="button"
                    className={`price-preset-chip${active ? ' is-active' : ''}`}
                    aria-label={`${preset} ${t('common.som')}`}
                    aria-pressed={active}
                    onClick={() => {
                      if (negotiable) onToggleNegotiable(false);
                      onChangePrice(preset);
                    }}
                  >
                    {preset}
                  </button>
                );
              })}
              <button
                type="button"
                className={`price-preset-chip${negotiable ? ' is-active' : ''}`}
                aria-pressed={negotiable}
                onClick={() => onToggleNegotiable(!negotiable)}
              >
                {t('dash.negotiable_short')}
              </button>
            </div>
          )}

          {negotiable && (
            <p style={{ margin: 0, fontSize: '0.72rem', color: 'var(--text-muted)' }}>
              {t('dash.negotiable_hint')}
            </p>
          )}

          {typeof onToggleRecurrenceDay === 'function' && (
            <div className="recurrence-block">
              <button
                type="button"
                className="recurrence-toggle"
                onClick={() => setShowRecurrence((prev) => !prev)}
                aria-expanded={showRecurrence}
              >
                <span className="param-label-group">
                  <Repeat size={14} className="text-muted" aria-hidden="true" />
                  <span className="param-title">{t('dash.repeat_days')}</span>
                </span>
                <span className="recurrence-toggle-meta">
                  {recurrenceDays.length > 0 ? t('dash.repeat_days_count', { count: recurrenceDays.length }) : ''}
                  <ChevronDown
                    size={15}
                    className={`compact-disclosure-chevron ${showRecurrence ? 'open' : ''}`}
                    aria-hidden="true"
                  />
                </span>
              </button>
              {showRecurrence && (
                <>
                  <div className="recurrence-days-row" role="group" aria-label={t('dash.repeat_days')}>
                    {WEEKDAY_INDICES.map((idx) => {
                      const active = recurrenceDays.includes(String(idx));
                      return (
                        <button
                          key={idx}
                          type="button"
                          className={`recurrence-day-btn ${active ? 'active' : ''}`}
                          aria-pressed={active}
                          onClick={() => onToggleRecurrenceDay(idx)}
                        >
                          {t(`dash.weekday_${idx}`)}
                        </button>
                      );
                    })}
                  </div>
                  {recurrenceDays.length > 0 && (
                    <p className="recurrence-quota-hint">{t('dash.repeat_quota_hint')}</p>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      )}
    </>
  );
}
