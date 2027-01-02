import React, { useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  ArrowUpDown,
  Calendar,
  Car,
  Clock,
  Map as MapIcon,
  MapPin,
  Plus,
  Search,
  User,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import AddressInput from '../components/AddressInput';
import MapPickerModal from '../components/MapPickerModal';
import RouteMapPreview from '../components/RouteMapPreview';
import { api } from '../utils/api';
import { defaultBishkekDeparture, formatBishkekDate, localDateStr } from '../utils/date';
import { triggerHaptic } from '../utils/platform';
import DriverParameters from './dashboard/DriverParameters';
import HubsDisclosure from './dashboard/HubsDisclosure';
import './Dashboard.css';

export default function Dashboard({
  onSearch,
  currentUser,
  onShowSettings,
  routePrefill = null,
  onPrefillConsumed = () => {},
  hasActiveSearch = false,
  activeSearchCount = 0,
  pendingSearchAlerts = 0,
  onOpenMatches = null,
}) {
  const { t, i18n } = useTranslation();
  const firstName = currentUser?.name?.trim().split(/\s+/)[0] || '';
  const [role, setRole] = useState('passenger');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [fromCoords, setFromCoords] = useState(null);
  const [toCoords, setToCoords] = useState(null);
  const [tagTarget, setTagTarget] = useState('to');
  const [selectedCategory, setSelectedCategory] = useState('all');
  const [initialDeparture] = useState(() => defaultBishkekDeparture(20));
  const [time, setTime] = useState(initialDeparture.time);
  const [date, setDate] = useState(initialDeparture.date);
  const timeTouchedRef = useRef(false);
  const [seats, setSeats] = useState(1);
  const [price, setPrice] = useState(100);
  // «Договорная»: сумма не фиксируется, стороны согласуют её в чате.
  const [negotiable, setNegotiable] = useState(false);
  const [recurrenceDays, setRecurrenceDays] = useState([]);
  const [geoLoading, setGeoLoading] = useState(false);
  const [geoError, setGeoError] = useState('');
  /** @type {[{ from?: string, to?: string }, React.Dispatch<React.SetStateAction<{ from?: string, to?: string }>>]} */
  const [errors, setErrors] = useState({});
  const [showHubs, setShowHubs] = useState(false);
  const [showDriverDetails, setShowDriverDetails] = useState(false);
  const [showRoutePreview, setShowRoutePreview] = useState(false);
  const [mapPicker, setMapPicker] = useState(null);
  const formRef = useRef(null);
  const lastPrefillKeyRef = useRef(null);
  const mountedRef = useRef(true);
  const geoRequestSeqRef = useRef(0);
  const todayRef = useRef(localDateStr());

  React.useEffect(() => {
    const syncDefaultSchedule = () => {
      const current = localDateStr();
      if (current !== todayRef.current) {
        const previous = todayRef.current;
        todayRef.current = current;
        setDate((prev) => (prev === previous ? current : prev));
      }
      if (!timeTouchedRef.current) {
        const next = defaultBishkekDeparture(20);
        setDate((prev) => (prev === todayRef.current || prev === next.date ? next.date : prev));
        setTime(next.time);
      }
    };
    const timer = setInterval(syncDefaultSchedule, 60000);
    const onVisible = () => {
      if (document.visibilityState === 'visible') syncDefaultSchedule();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, []);

  React.useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  React.useEffect(() => {
    if (!routePrefill || !routePrefill.key || lastPrefillKeyRef.current === routePrefill.key) return;
    lastPrefillKeyRef.current = routePrefill.key;
    if (routePrefill.role) {
      setRole(routePrefill.role);
      if (routePrefill.seats == null) {
        setSeats(routePrefill.role === 'driver' ? 3 : 1);
      }
    }
    if (routePrefill.seats != null) setSeats(Number(routePrefill.seats) || 1);
    if (routePrefill.from != null) {
      geoRequestSeqRef.current += 1;
      setGeoLoading(false);
      setGeoError('');
      setFrom(routePrefill.from);
    }
    if (routePrefill.to != null) setTo(routePrefill.to);
    if (routePrefill.origin_lat != null && routePrefill.origin_lng != null) {
      setFromCoords([Number(routePrefill.origin_lat), Number(routePrefill.origin_lng)]);
    } else if (routePrefill.from != null) {
      setFromCoords(null);
    }
    if (routePrefill.dest_lat != null && routePrefill.dest_lng != null) {
      setToCoords([Number(routePrefill.dest_lat), Number(routePrefill.dest_lng)]);
    } else if (routePrefill.to != null) {
      setToCoords(null);
    }
    if (routePrefill.time) {
      timeTouchedRef.current = true;
      setTime(routePrefill.time);
    }
    if (routePrefill.date) {
      const todayStr = localDateStr();
      setDate(routePrefill.date >= todayStr ? routePrefill.date : todayStr);
    }
    setErrors({});
    formRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    onPrefillConsumed?.();
  }, [routePrefill, onPrefillConsumed]);

  const pickerInitialPoint = useMemo(() => {
    if (mapPicker === 'from') {
      return fromCoords ? { lat: fromCoords[0], lng: fromCoords[1] } : null;
    }
    if (mapPicker === 'to') {
      return toCoords ? { lat: toCoords[0], lng: toCoords[1] } : null;
    }
    return null;
  }, [mapPicker, fromCoords, toCoords]);

  const today = localDateStr();
  const pickerOtherPoint = useMemo(() => {
    if (mapPicker === 'from' && toCoords) {
      return { lat: toCoords[0], lng: toCoords[1], label: 'B', color: '#dc2626' };
    }
    if (mapPicker === 'to' && fromCoords) {
      return { lat: fromCoords[0], lng: fromCoords[1], label: 'A', color: '#0F6B57' };
    }
    return null;
  }, [mapPicker, fromCoords, toCoords]);
  const tomorrow = localDateStr(1);

  const formatDateLabel = (d) => {
    const target = d || today;
    if (target === today) return t('common.today');
    if (target === tomorrow) return t('common.tomorrow');
    const locale = i18n.language?.startsWith('ky') ? 'ky-KG' : 'ru-RU';
    return formatBishkekDate(target, locale, { weekday: 'short', day: 'numeric', month: 'short' });
  };

  const handleGeolocate = () => {
    if (!navigator.geolocation) {
      setGeoError(t('dash.geo_error'));
      return;
    }
    const reqSeq = ++geoRequestSeqRef.current;
    setGeoLoading(true);
    setGeoError('');
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        if (!mountedRef.current || reqSeq !== geoRequestSeqRef.current) return;
        try {
          const { latitude, longitude } = pos.coords;
          const data = await api.reverseGeocode(latitude, longitude);
          if (!mountedRef.current || reqSeq !== geoRequestSeqRef.current) return;
          if (data?.label) {
            setFrom(data.label);
            setFromCoords(
              data.lat != null && data.lng != null
                ? [Number(data.lat), Number(data.lng)]
                : [latitude, longitude],
            );
            setErrors((prev) => ({ ...prev, from: undefined }));
          } else {
            setGeoError(t('dash.geo_error'));
          }
        } catch {
          if (mountedRef.current && reqSeq === geoRequestSeqRef.current) {
            setGeoError(t('dash.geo_error'));
          }
        } finally {
          if (mountedRef.current && reqSeq === geoRequestSeqRef.current) setGeoLoading(false);
        }
      },
      () => {
        if (mountedRef.current && reqSeq === geoRequestSeqRef.current) {
          setGeoLoading(false);
          setGeoError(t('dash.geo_error'));
        }
      },
      { timeout: 8000 }
    );
  };

  const handleSwapAddresses = () => {
    void triggerHaptic('light');
    geoRequestSeqRef.current += 1;
    setGeoLoading(false);
    setGeoError('');
    setErrors({});
    setFrom(to);
    setTo(from);
    setFromCoords(toCoords);
    setToCoords(fromCoords);
  };

  const handleTagClick = (placeName, coords = null) => {
    void triggerHaptic('light');
    if (tagTarget === 'from') {
      geoRequestSeqRef.current += 1;
      setGeoLoading(false);
      setGeoError('');
      setFrom(placeName);
      setFromCoords(coords);
      setErrors((prev) => ({ ...prev, from: undefined }));
    } else {
      setTo(placeName);
      setToCoords(coords);
      setErrors((prev) => ({ ...prev, to: undefined }));
    }
  };

  const buildSearchPayload = () => ({
    role,
    from: from.trim(),
    to: to.trim(),
    time,
    date,
    // Водитель: свободные места. Пассажир: сколько человек едет.
    seats,
    price: negotiable ? 0 : price,
    price_negotiable: negotiable,
    ...(fromCoords ? { origin_lat: fromCoords[0], origin_lng: fromCoords[1] } : {}),
    ...(toCoords ? { dest_lat: toCoords[0], dest_lng: toCoords[1] } : {}),
    ...(role === 'driver' && recurrenceDays.length > 0
      ? { recurrence_days: recurrenceDays.join(',') }
      : {}),
  });

  const handleToggleRecurrenceDay = (dayIndex) => {
    const key = String(dayIndex);
    setRecurrenceDays((prev) =>
      prev.includes(key) ? prev.filter((d) => d !== key) : [...prev, key].sort()
    );
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    const newErrors = {};
    if (!from.trim()) newErrors.from = t('dash.err_from');
    if (!to.trim()) newErrors.to = t('dash.err_to');
    if (Object.keys(newErrors).length > 0) {
      setErrors(newErrors);
      return;
    }
    setErrors({});
    onSearch(buildSearchPayload());
  };

  return (
    <div className="dashboard screen-content">
      <div className="dashboard-heading">
        <h2 className="dashboard-title">
          {firstName ? t('dash.greeting_title', { name: firstName }) : t('dash.where_to')}
        </h2>
      </div>

      {hasActiveSearch && typeof onOpenMatches === 'function' && (
        <button
          type="button"
          className={`dashboard-active-search-pill${pendingSearchAlerts > 0 ? ' is-alert' : ''}`}
          onClick={() => {
            void triggerHaptic('light');
            onOpenMatches();
          }}
        >
          <Search size={15} aria-hidden="true" />
          <span className="dashboard-active-search-label">
            {pendingSearchAlerts > 0
              ? t('nav.search_requests_pill', { count: pendingSearchAlerts })
              : activeSearchCount > 0
                ? t('nav.search_results_pill', { count: activeSearchCount })
                : t('nav.search_open_matches')}
          </span>
          <ArrowRight size={15} aria-hidden="true" />
        </button>
      )}

      <div className="role-switch-container">
        <div className="role-switch" role="group" aria-label={t('dash.role_group_aria')}>
          <button
            type="button"
            className={`role-option ${role === 'passenger' ? 'active' : ''}`}
            onClick={() => {
              void triggerHaptic('light');
              setRole('passenger');
              setSeats(1);
            }}
            aria-pressed={role === 'passenger'}
          >
            <User size={16} aria-hidden="true" />
            <span>{t('dash.role_passenger')}</span>
          </button>
          <button
            type="button"
            className={`role-option ${role === 'driver' ? 'active' : ''}`}
            onClick={() => {
              void triggerHaptic('light');
              setRole('driver');
              setSeats(3);
            }}
            aria-pressed={role === 'driver'}
          >
            <Car size={16} aria-hidden="true" />
            <span>{t('dash.role_driver')}</span>
          </button>
        </div>
      </div>

      <form className="route-form-card" onSubmit={handleSubmit} ref={formRef}>
        <div className="form-header">
          <div className="form-header-title">
            <MapPin size={16} className="text-primary" />
            <span>{role === 'driver' ? t('dash.route_header_driver') : t('dash.route_header_passenger')}</span>
          </div>
          <div className="form-header-actions">
            {role === 'driver' && currentUser && !currentUser.car_model && (
              <button
                type="button"
                className="car-warning-chip"
                onClick={onShowSettings}
                title={t('dash.no_car_title')}
                aria-label={t('dash.no_car_aria')}
              >
                <AlertTriangle size={13} aria-hidden="true" />
                <span>{t('dash.no_car')}</span>
              </button>
            )}
          </div>
        </div>

        <div className="connected-route-card">
          <div className="route-track-indicator">
            <div className="track-node origin-node" />
            <div className="track-line" />
            <div className="track-node dest-node" />
          </div>

          <div className="route-inputs-col">
            <div className="route-input-cell">
              <AddressInput
                value={from}
                onChange={(v) => {
                  geoRequestSeqRef.current += 1;
                  setGeoLoading(false);
                  setFrom(v);
                  setFromCoords(null);
                  setErrors((prev) => ({ ...prev, from: undefined }));
                }}
                onSelectPlace={(place) => setFromCoords(
                  place?.lat != null && place?.lng != null ? [place.lat, place.lng] : null,
                )}
                placeholder={t('dash.from_placeholder')}
                iconColor={errors.from ? 'var(--danger)' : 'var(--primary)'}
                name="from"
                invalid={Boolean(errors.from)}
                describedBy={errors.from ? 'dashboard-from-error' : undefined}
                onGeolocate={handleGeolocate}
                geoLoading={geoLoading}
                geoLabel={t('map_picker.my_location')}
              />
              <button
                type="button"
                onClick={() => setMapPicker('from')}
                title={t('dash.pick_from_map')}
                aria-label={t('dash.pick_from_map')}
                className="inline-geo-btn inline-map-btn"
              >
                <MapIcon size={15} aria-hidden="true" />
              </button>
            </div>
            {errors.from && <p className="input-err-msg" id="dashboard-from-error" role="alert">{errors.from}</p>}
            {geoError && !errors.from && <p className="input-warn-msg" role="status" aria-live="polite">{geoError}</p>}

            <button
              type="button"
              onClick={handleSwapAddresses}
              title={t('dash.swap')}
              aria-label={t('dash.swap_aria')}
              className="route-swap-float-btn"
            >
              <ArrowUpDown size={14} aria-hidden="true" />
            </button>

            <div className="route-input-cell">
              <AddressInput
                value={to}
                onChange={(v) => {
                  setTo(v);
                  setToCoords(null);
                  setErrors((prev) => ({ ...prev, to: undefined }));
                }}
                onSelectPlace={(place) => setToCoords(
                  place?.lat != null && place?.lng != null ? [place.lat, place.lng] : null,
                )}
                placeholder={t('dash.to_placeholder')}
                iconColor={errors.to ? 'var(--danger)' : 'var(--text-subtle)'}
                name="to"
                invalid={Boolean(errors.to)}
                describedBy={errors.to ? 'dashboard-to-error' : undefined}
              />
              <button
                type="button"
                onClick={() => setMapPicker('to')}
                title={t('dash.pick_to_map')}
                aria-label={t('dash.pick_to_map')}
                className="inline-geo-btn inline-map-btn"
              >
                <MapIcon size={15} aria-hidden="true" />
              </button>
            </div>
            {errors.to && <p className="input-err-msg" id="dashboard-to-error" role="alert">{errors.to}</p>}
          </div>
        </div>

        {from.trim() && to.trim() && (
          <button
            type="button"
            className="route-preview-trigger"
            onClick={() => setShowRoutePreview(true)}
          >
            <MapIcon size={14} aria-hidden="true" />
            <span>{t('dash.show_map')}</span>
          </button>
        )}

        <HubsDisclosure
          showHubs={showHubs}
          onToggleHubs={() => setShowHubs((open) => !open)}
          tagTarget={tagTarget}
          onChangeTarget={setTagTarget}
          selectedCategory={selectedCategory}
          onChangeCategory={setSelectedCategory}
          from={from}
          to={to}
          onSelectHub={handleTagClick}
        />

        <div className="datetime-grid">
          <div className="datetime-cell">
            <div className="cell-label">
              <Calendar size={14} className="text-muted" />
              <span>{t('dash.date_label')}</span>
            </div>
            <div className="date-picker-box">
              <span className="date-display" aria-hidden="true">{formatDateLabel(date)}</span>
              <input
                type="date"
                aria-label={t('dash.date_aria')}
                value={date}
                min={today}
                onChange={(e) => setDate(e.target.value || today)}
                onClick={(e) => {
                  try {
                    /** @type {HTMLInputElement} */ (e.target).showPicker?.();
                  } catch {
                    // Ignore browsers where showPicker requires direct gesture rules.
                  }
                }}
                className="hidden-native-input"
              />
            </div>
          </div>

          <div className="datetime-cell">
            <div className="cell-label">
              <Clock size={14} className="text-muted" />
              <span>{t('dash.time_label')}</span>
            </div>
            <input
              type="time"
              aria-label={t('dash.time_aria')}
              value={time}
              onChange={(e) => {
                timeTouchedRef.current = true;
                setTime(e.target.value);
              }}
              required
              className="time-native-input"
            />
          </div>
        </div>

        <DriverParameters
          role={role}
          showDetails={showDriverDetails}
          onToggleDetails={() => setShowDriverDetails((open) => !open)}
          seats={seats}
          onChangeSeats={setSeats}
          price={price}
          onChangePrice={setPrice}
          negotiable={negotiable}
          onToggleNegotiable={setNegotiable}
          recurrenceDays={recurrenceDays}
          onToggleRecurrenceDay={role === 'driver' ? handleToggleRecurrenceDay : undefined}
        />

        <button type="submit" className="primary-btn submit-action-btn">
          {role === 'driver' ? <Plus size={18} aria-hidden="true" /> : <Search size={18} aria-hidden="true" />}
          <span>{role === 'driver' ? t('dash.find_passengers') : t('dash.find_driver')}</span>
          <ArrowRight size={16} aria-hidden="true" />
        </button>
      </form>

      {mapPicker && (
        <MapPickerModal
          mode={mapPicker}
          initialPoint={pickerInitialPoint}
          otherPoint={pickerOtherPoint}
          onClose={() => setMapPicker(null)}
          onConfirm={({ label, lat, lng }) => {
            if (mapPicker === 'from') {
              geoRequestSeqRef.current += 1;
              setGeoLoading(false);
              setGeoError('');
              setFrom(label);
              setFromCoords([lat, lng]);
              setErrors((prev) => ({ ...prev, from: undefined }));
            } else {
              setTo(label);
              setToCoords([lat, lng]);
              setErrors((prev) => ({ ...prev, to: undefined }));
            }
            setMapPicker(null);
          }}
        />
      )}

      {showRoutePreview && (
        <RouteMapPreview
          role={role}
          from={from.trim()}
          to={to.trim()}
          fromCoords={fromCoords}
          toCoords={toCoords}
          dateLabel={formatDateLabel(date)}
          time={time}
          seats={seats}
          price={negotiable ? 0 : price}
          negotiable={negotiable}
          onClose={() => setShowRoutePreview(false)}
          onSearch={() => onSearch(buildSearchPayload())}
        />
      )}
    </div>
  );
}
