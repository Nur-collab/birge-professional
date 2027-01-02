import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  ArrowLeft,
  Calendar,
  Car,
  ChevronDown,
  Clock,
  User,
  X,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useModalFocusTrap } from '../hooks/useModalFocusTrap';
import { api } from '../utils/api';
import { formatBishkekDate, formatTripDateShort, localDateStr } from '../utils/date';
import './TripHistory.css';

const PAGE_SIZE = 20;
const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

function compareTripsDesc(a, b) {
  const da = String(a?.date || '').trim();
  const db = String(b?.date || '').trim();
  if (da !== db) {
    if (!da) return 1;
    if (!db) return -1;
    return db.localeCompare(da);
  }
  const ta = String(a?.time || '').trim();
  const tb = String(b?.time || '').trim();
  if (ta !== tb) {
    if (!ta) return 1;
    if (!tb) return -1;
    return tb.localeCompare(ta);
  }
  return (Number(b?.id) || 0) - (Number(a?.id) || 0);
}

function isTripDriver(trip, currentUser) {
  if (currentUser?.id != null && trip?.user_id != null) {
    return Number(trip.user_id) === Number(currentUser.id) && trip.role === 'driver';
  }
  return trip?.role === 'driver';
}

function getMonthBounds(todayStr, offsetMonths = 0) {
  const match = ISO_DATE_RE.exec(todayStr);
  if (!match) return { from: '', to: '' };
  const year = Number(match[1]);
  const monthIdx = Number(match[2]) - 1 + offsetMonths;
  const start = new Date(Date.UTC(year, monthIdx, 1));
  const end = new Date(Date.UTC(year, monthIdx + 1, 0));
  const fmt = (d) =>
    `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`;
  return { from: fmt(start), to: fmt(end) };
}

function getMonthLabel(monthKey, intlLocale, fallback) {
  if (!/^\d{4}-\d{2}$/.test(monthKey)) return fallback;
  const raw = formatBishkekDate(`${monthKey}-15`, intlLocale, {
    month: 'long',
    year: 'numeric',
  });
  const cleaned = String(raw || monthKey).replace(/\s*г\.?$/i, '').trim();
  return cleaned ? cleaned.charAt(0).toUpperCase() + cleaned.slice(1) : monthKey;
}

function getTripPrice(trip) {
  const raw = Number(trip?.price_per_seat ?? trip?.price ?? 0);
  return Number.isFinite(raw) && raw > 0 ? raw : 0;
}

export default function TripHistory({ currentUser = null, onBack }) {
  const { t, i18n } = useTranslation();
  const intlLocale = i18n.language === 'ky' ? 'ky-KG' : 'ru-RU';

  const [trips, setTrips] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState('');

  const [roleFilter, setRoleFilter] = useState('all');
  const [datePreset, setDatePreset] = useState('all');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [isDateSheetOpen, setIsDateSheetOpen] = useState(false);

  const initialLoadStartedRef = useRef(false);
  const inFlightRef = useRef(false);
  const mountedRef = useRef(true);
  const dateSheetRef = useRef(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useModalFocusTrap({
    containerRef: dateSheetRef,
    onClose: () => setIsDateSheetOpen(false),
    enabled: isDateSheetOpen,
  });

  const loadTrips = useCallback(async ({ append = false } = {}) => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    const nextOffset = append ? offset : 0;
    try {
      setError('');
      if (append) setLoadingMore(true);
      else setLoading(true);
      const data = await api.getMyTrips({
        limit: PAGE_SIZE,
        offset: nextOffset,
        statuses: 'completed,matched',
      });
      if (!mountedRef.current) return;
      const page = Array.isArray(data) ? data : [];
      setTrips((prev) => {
        const byId = new Map(append ? prev.map((trip) => [trip.id, trip]) : []);
        page.forEach((trip) => byId.set(trip.id, trip));
        return [...byId.values()].sort(compareTripsDesc);
      });
      setOffset(nextOffset + page.length);
      setHasMore(page.length === PAGE_SIZE);
    } catch (err) {
      if (mountedRef.current) setError(err?.message || t('history.load_error'));
    } finally {
      inFlightRef.current = false;
      if (mountedRef.current) {
        setLoading(false);
        setLoadingMore(false);
      }
    }
  }, [offset, t]);

  useEffect(() => {
    if (initialLoadStartedRef.current) return;
    initialLoadStartedRef.current = true;
    void loadTrips();
  }, [loadTrips]);

  const todayStr = useMemo(() => localDateStr(0), []);

  const effectiveRange = useMemo(() => {
    if (datePreset === 'this_month') {
      const bounds = getMonthBounds(todayStr, 0);
      return { from: bounds.from, to: todayStr };
    }
    if (datePreset === 'last_month') {
      return getMonthBounds(todayStr, -1);
    }
    if (datePreset === 'last_30d') {
      return { from: localDateStr(-29), to: todayStr };
    }
    if (datePreset === 'custom') {
      if (dateFrom && dateTo && dateFrom > dateTo) {
        return { from: dateTo, to: dateFrom };
      }
      return { from: dateFrom, to: dateTo };
    }
    return { from: '', to: '' };
  }, [datePreset, dateFrom, dateTo, todayStr]);

  const filteredTrips = useMemo(() => {
    return trips.filter((trip) => {
      if (roleFilter !== 'all') {
        const driver = isTripDriver(trip, currentUser);
        if (roleFilter === 'driver' && !driver) return false;
        if (roleFilter === 'passenger' && driver) return false;
      }
      if (effectiveRange.from || effectiveRange.to) {
        const tripDate = String(trip?.date || '').trim();
        if (!ISO_DATE_RE.test(tripDate)) return false;
        if (effectiveRange.from && tripDate < effectiveRange.from) return false;
        if (effectiveRange.to && tripDate > effectiveRange.to) return false;
      }
      return true;
    });
  }, [trips, roleFilter, currentUser, effectiveRange]);

  const groupedByMonth = useMemo(() => {
    const groups = [];
    const byKey = new Map();
    for (const trip of filteredTrips) {
      const rawDate = String(trip?.date || '').trim();
      const key = ISO_DATE_RE.test(rawDate) ? rawDate.slice(0, 7) : 'unknown';
      let group = byKey.get(key);
      if (!group) {
        group = {
          key,
          label: getMonthLabel(key, intlLocale, t('common.no_date')),
          items: [],
        };
        byKey.set(key, group);
        groups.push(group);
      }
      group.items.push(trip);
    }
    return groups;
  }, [filteredTrips, intlLocale, t]);

  const hasActiveFilters = roleFilter !== 'all' || datePreset !== 'all';
  const hasDateFilter = datePreset !== 'all' && Boolean(effectiveRange.from || effectiveRange.to);

  const filteredTotalSum = useMemo(() => {
    // Only aggregate fares when filtered to passenger trips so driver per-seat prices
    // are never mixed with passenger spending.
    if (roleFilter !== 'passenger') return 0;
    return filteredTrips.reduce(
      (sum, trip) => (trip?.price_negotiable ? sum : sum + getTripPrice(trip)),
      0,
    );
  }, [filteredTrips, roleFilter]);

  const activeDatePeriodLabel = useMemo(() => {
    if (datePreset === 'this_month') return t('history.period_this_month');
    if (datePreset === 'last_month') return t('history.period_last_month');
    if (datePreset === 'last_30d') return t('history.period_30d');
    if (datePreset === 'custom' && (effectiveRange.from || effectiveRange.to)) {
      const fromShort = effectiveRange.from
        ? formatTripDateShort(effectiveRange.from, intlLocale, t)
        : '…';
      const toShort = effectiveRange.to
        ? formatTripDateShort(effectiveRange.to, intlLocale, t)
        : '…';
      return `${fromShort} – ${toShort}`;
    }
    return '';
  }, [datePreset, effectiveRange.from, effectiveRange.to, intlLocale, t]);

  const applyQuickPreset = (preset) => {
    setDatePreset(preset);
    if (preset !== 'custom') {
      setDateFrom('');
      setDateTo('');
      setIsDateSheetOpen(false);
    }
  };

  const resetAllFilters = () => {
    setRoleFilter('all');
    setDatePreset('all');
    setDateFrom('');
    setDateTo('');
  };

  const handleDateFromChange = (value) => {
    setDateFrom(value);
    setDatePreset(value || dateTo ? 'custom' : 'all');
  };

  const handleDateToChange = (value) => {
    setDateTo(value);
    setDatePreset(dateFrom || value ? 'custom' : 'all');
  };

  return (
    <div className="history screen-content">
      <div className="history-header">
        <button type="button" className="back-btn" onClick={onBack} aria-label={t('back')}>
          <ArrowLeft size={22} aria-hidden="true" />
        </button>
        <h2>{t('history.title')}</h2>
        <div className="history-header-spacer" aria-hidden="true" />
      </div>

      {!loading && trips.length > 0 && (
        <div className="history-controls">
          <div className="history-filters-row">
            <div className="history-role-group" role="group" aria-label={t('history.filters_aria')}>
              {[
                { key: 'all', label: t('history.filter_all') },
                { key: 'driver', label: t('matches.driver') },
                { key: 'passenger', label: t('matches.passenger') },
              ].map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  className={`history-role-btn${roleFilter === opt.key ? ' active' : ''}`}
                  aria-pressed={roleFilter === opt.key}
                  onClick={() => setRoleFilter(opt.key)}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <button
              type="button"
              className={`history-date-trigger${hasDateFilter ? ' active' : ''}`}
              aria-haspopup="dialog"
              aria-expanded={isDateSheetOpen}
              onClick={() => setIsDateSheetOpen(true)}
            >
              <Calendar size={14} aria-hidden="true" />
              <span>{t('history.dates_btn')}</span>
              {hasDateFilter && <span className="history-date-dot" aria-hidden="true" />}
              <ChevronDown size={14} aria-hidden="true" />
            </button>
          </div>

          {hasActiveFilters && (
            <div className="history-summary-strip" role="status" aria-live="polite">
              <span className="history-summary-text">
                {activeDatePeriodLabel && (
                  <>
                    <strong>{activeDatePeriodLabel}</strong>
                    {' · '}
                  </>
                )}
                {t('history.summary_count', { count: filteredTrips.length })}
                {filteredTotalSum > 0 && (
                  <>
                    {' · '}
                    <strong>{`${filteredTotalSum} ${t('common.som')}`}</strong>
                  </>
                )}
              </span>
              <button type="button" className="history-reset-btn" onClick={resetAllFilters}>
                {t('history.reset_filters')}
              </button>
            </div>
          )}
        </div>
      )}

      <div className="history-list">
        {loading ? (
          <div className="history-loading" role="status" aria-live="polite">
            <div className="loader" aria-hidden="true" />
            <p>{t('loading')}</p>
          </div>
        ) : error && trips.length === 0 ? (
          <div className="empty-state glass-panel" role="alert">
            <Clock size={38} color="var(--danger)" aria-hidden="true" />
            <h3>{error}</h3>
            <button
              type="button"
              className="secondary-btn history-retry-btn"
              onClick={() => void loadTrips({ append: false })}
            >
              {t('common.retry')}
            </button>
          </div>
        ) : trips.length === 0 ? (
          <div className="empty-state glass-panel">
            <Clock size={42} color="var(--text-subtle)" aria-hidden="true" />
            <h3>{t('history.empty')}</h3>
          </div>
        ) : filteredTrips.length === 0 ? (
          <div className="empty-state glass-panel">
            <Calendar size={38} color="var(--text-subtle)" aria-hidden="true" />
            <h3>{t('history.empty_filtered')}</h3>
            <button type="button" className="secondary-btn history-retry-btn" onClick={resetAllFilters}>
              {t('history.reset_filters')}
            </button>
          </div>
        ) : (
          groupedByMonth.map((group) => (
            <section key={group.key} className="history-month-group">
              <div className="history-month-head">
                <h3 className="history-month-title">{group.label}</h3>
                <span className="history-month-count">{group.items.length}</span>
              </div>
              <div className="history-month-cards">
                {group.items.map((trip) => {
                  const driver = isTripDriver(trip, currentUser);
                  const price = getTripPrice(trip);
                  const shortDate = trip.date
                    ? formatTripDateShort(trip.date, intlLocale, t)
                    : t('common.no_date');
                  const dateTimeLabel = trip.time ? `${shortDate} · ${trip.time}` : shortDate;
                  const isCompleted = trip.status === 'completed';

                  return (
                    <article key={trip.id} className="history-card glass-panel">
                      <div className="history-card-top">
                        <span className="history-date">{dateTimeLabel}</span>
                        {!isCompleted && (
                          <span className="history-status active">
                            {t('matches.status.active')}
                          </span>
                        )}
                      </div>

                      <div className="history-route">
                        <div className="history-route-track" aria-hidden="true">
                          <span className="history-dot is-origin" />
                          <span className="history-dash" />
                          <span className="history-dot is-dest" />
                        </div>
                        <div className="history-route-labels">
                          <span className="point-text">{trip.origin}</span>
                          <span className="point-text">{trip.destination}</span>
                        </div>
                      </div>

                      <div className="history-footer">
                        <span className={`history-role${driver ? ' is-driver' : ''}`}>
                          {driver ? (
                            <>
                              <Car size={13} aria-hidden="true" />
                              <span>{t('matches.driver')}</span>
                            </>
                          ) : (
                            <>
                              <User size={13} aria-hidden="true" />
                              <span>{t('matches.passenger')}</span>
                            </>
                          )}
                        </span>
                        <span className="history-price">
                          {trip.price_negotiable
                            ? t('common.by_agreement')
                            : price > 0
                              ? driver
                                ? `${price} ${t('common.som')} · ${t('history.per_seat')}`
                                : `${price} ${t('common.som')}`
                              : t('common.free')}
                        </span>
                      </div>
                    </article>
                  );
                })}
              </div>
            </section>
          ))
        )}

        {!loading && hasMore && (
          <button
            type="button"
            className="history-load-more"
            onClick={() => void loadTrips({ append: true })}
            disabled={loadingMore}
          >
            {loadingMore ? t('history.loading_more') : t('history.load_more')}
          </button>
        )}
      </div>

      {isDateSheetOpen && (
        <div
          className="history-date-backdrop"
          onClick={(e) => {
            if (e.target === e.currentTarget) setIsDateSheetOpen(false);
          }}
        >
          <div
            ref={dateSheetRef}
            className="history-date-sheet"
            role="dialog"
            aria-modal="true"
            aria-labelledby="history-date-sheet-title"
          >
            <div className="history-date-sheet-handle" aria-hidden="true" />
            <div className="history-date-sheet-head">
              <h3 id="history-date-sheet-title">{t('history.date_sheet_title')}</h3>
              <button
                type="button"
                className="history-date-sheet-close"
                aria-label={t('common.close')}
                onClick={() => setIsDateSheetOpen(false)}
              >
                <X size={18} aria-hidden="true" />
              </button>
            </div>

            <div className="history-date-quick-grid">
              {[
                { key: 'all', label: t('history.period_all') },
                { key: 'this_month', label: t('history.period_this_month') },
                { key: 'last_month', label: t('history.period_last_month') },
                { key: 'last_30d', label: t('history.period_30d') },
              ].map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  className={`history-date-quick-btn${datePreset === opt.key ? ' active' : ''}`}
                  aria-pressed={datePreset === opt.key}
                  onClick={() => applyQuickPreset(opt.key)}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="history-date-range-grid">
              <label className="history-date-field">
                <span>{t('history.date_from')}</span>
                <input
                  type="date"
                  className="history-date-input"
                  value={dateFrom}
                  max={todayStr}
                  onChange={(e) => handleDateFromChange(e.target.value)}
                />
              </label>
              <label className="history-date-field">
                <span>{t('history.date_to')}</span>
                <input
                  type="date"
                  className="history-date-input"
                  value={dateTo}
                  max={todayStr}
                  onChange={(e) => handleDateToChange(e.target.value)}
                />
              </label>
            </div>

            <div className="history-date-sheet-actions">
              {hasDateFilter && (
                <button
                  type="button"
                  className="secondary-btn history-sheet-reset"
                  onClick={() => {
                    setDatePreset('all');
                    setDateFrom('');
                    setDateTo('');
                  }}
                >
                  {t('history.reset_filters')}
                </button>
              )}
              <button
                type="button"
                className="primary-btn history-sheet-apply"
                onClick={() => setIsDateSheetOpen(false)}
              >
                {t('history.apply_period')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
