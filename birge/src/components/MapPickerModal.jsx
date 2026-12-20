import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import { Loader2, LocateFixed, MapPin, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../utils/api';
import { useModalFocusTrap } from '../hooks/useModalFocusTrap';
import './MapPickerModal.css';

const RealMap = lazy(() => import('./RealMap'));

/**
 * Full-screen map picker for the route form. A tap resolves the coordinates
 * through the backend reverse-geocode endpoint, so the field receives the same
 * street/landmark label users would type manually.
 */
export default function MapPickerModal({
  mode = 'from',
  initialPoint = null,
  onConfirm,
  onClose,
}) {
  const { t } = useTranslation();
  const dialogRef = useRef(null);
  const requestIdRef = useRef(0);
  const [point, setPoint] = useState(initialPoint || null);
  const [address, setAddress] = useState('');
  const [customLabel, setCustomLabel] = useState('');
  const [resolving, setResolving] = useState(false);
  const [locating, setLocating] = useState(false);
  const [error, setError] = useState('');
  const [focusRequest, setFocusRequest] = useState(null);
  const userPickedRef = useRef(false);

  const resolvePoint = useCallback(async (next) => {
    if (!next || next.lat == null || next.lng == null) return;
    const requestId = requestIdRef.current + 1;
    requestIdRef.current = requestId;
    setPoint({ lat: Number(next.lat), lng: Number(next.lng) });
    setAddress('');
    setCustomLabel('');
    setError('');
    setResolving(true);
    try {
      const data = await api.reverseGeocode(next.lat, next.lng);
      if (requestIdRef.current !== requestId) return;
      const label = String(data?.label || '').trim();
      if (!label) {
        setError(t('map_picker.no_address'));
        return;
      }
      setAddress(label);
      if (data?.lat != null && data?.lng != null) {
        setPoint({ lat: Number(data.lat), lng: Number(data.lng) });
      }
    } catch (_) {
      if (requestIdRef.current === requestId) setError(t('map_picker.error'));
    } finally {
      if (requestIdRef.current === requestId) setResolving(false);
    }
  }, [t]);

  const initialPointRef = useRef(initialPoint);
  const resolvePointRef = useRef(resolvePoint);

  useEffect(() => {
    initialPointRef.current = initialPoint;
    resolvePointRef.current = resolvePoint;
  }, [initialPoint, resolvePoint]);

  useModalFocusTrap({
    containerRef: dialogRef,
    onClose,
  });

  const handleMapPick = useCallback((next) => {
    userPickedRef.current = true;
    void resolvePoint(next);
  }, [resolvePoint]);

  // The map is interactive immediately. GPS only recenters it in the background
  // and never overrides a point the user has already tapped. The parent remounts
  // this dialog for every pick, so the props are stable for the whole mount.
  useEffect(() => {
    const startingPoint = initialPointRef.current;
    if (startingPoint) {
      void resolvePointRef.current(startingPoint);
      return undefined;
    }
    if (typeof navigator === 'undefined' || !navigator.geolocation) return undefined;
    let cancelled = false;
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        if (cancelled || userPickedRef.current) return;
        const next = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        setFocusRequest({ ...next, at: Date.now() });
        void resolvePointRef.current(next);
      },
      () => {},
      { timeout: 6000 },
    );
    return () => {
      cancelled = true;
    };
  }, []);

  const locateMe = () => {
    userPickedRef.current = true;
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      setError(t('map_picker.geo_error'));
      return;
    }
    setLocating(true);
    setError('');
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const next = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        setLocating(false);
        setFocusRequest({ ...next, at: Date.now() });
        void resolvePoint(next);
      },
      () => {
        setLocating(false);
        setError(t('map_picker.geo_error'));
      },
      { timeout: 8000, enableHighAccuracy: true },
    );
  };

  const handleConfirm = () => {
    if (!point || resolving) return;
    const fallbackLabel = customLabel.trim() || t('map_picker.pinned_point_fallback', {
      lat: point.lat.toFixed(4),
      lng: point.lng.toFixed(4),
    });
    const finalLabel = address || fallbackLabel;
    onConfirm?.({ label: finalLabel, lat: point.lat, lng: point.lng });
  };

  return (
    <div
      className="map-picker-overlay"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        className="map-picker-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="map-picker-title"
      >
        <div className="map-picker-head">
          <div className="map-picker-heading">
            <h3 id="map-picker-title">
              {mode === 'to' ? t('map_picker.title_to') : t('map_picker.title_from')}
            </h3>
            <p>{t('map_picker.hint')}</p>
          </div>
          <button
            type="button"
            className="map-picker-close"
            onClick={onClose}
            aria-label={t('common.close')}
          >
            <X size={20} aria-hidden="true" />
          </button>
        </div>

        <div className="map-picker-canvas">
          <Suspense fallback={<div className="map-picker-loading">{t('map.loading')}</div>}>
            <RealMap
              interactive
              initialCenter={initialPoint || null}
              initialZoom={15}
              focusPoint={focusRequest}
              pickedPoint={point}
              pickLabel={mode === 'to' ? 'B' : 'A'}
              onPickPoint={handleMapPick}
              height="100%"
              borderRadius="0"
              framed={false}
              showLegend={false}
              showEtaPill={false}
              showRecenter={false}
            />
          </Suspense>
        </div>

        <div className="map-picker-result" role="status" aria-live="polite">
          {resolving ? (
            <span className="map-picker-resolving">
              <Loader2 size={15} className="spin" aria-hidden="true" />
              {t('map_picker.resolving')}
            </span>
          ) : address ? (
            <div className="map-picker-fallback-wrap">
              <span className="map-picker-address">
                <MapPin size={15} aria-hidden="true" />
                {address}
              </span>
              {error && <span className="map-picker-error">{error}</span>}
            </div>
          ) : error && point ? (
            <div className="map-picker-fallback-wrap">
              <span className="map-picker-error">{error}</span>
              <input
                type="text"
                className="map-picker-fallback-input"
                value={customLabel}
                onChange={(e) => setCustomLabel(e.target.value)}
                placeholder={t('map_picker.custom_label_placeholder')}
                aria-label={t('map_picker.custom_label_placeholder')}
                maxLength={120}
              />
              <span className="map-picker-hint">{t('map_picker.confirm_pin_hint')}</span>
            </div>
          ) : error ? (
            <span className="map-picker-error">{error}</span>
          ) : (
            <span className="map-picker-hint">{t('map_picker.tap_hint')}</span>
          )}
        </div>

        <div className="map-picker-actions">
          <button
            type="button"
            className="secondary-btn map-picker-locate"
            onClick={locateMe}
            disabled={locating || resolving}
          >
            {locating ? (
              <Loader2 size={16} className="spin" aria-hidden="true" />
            ) : (
              <LocateFixed size={16} aria-hidden="true" />
            )}
            <span>{t('map_picker.my_location')}</span>
          </button>
          <button
            type="button"
            className="primary-btn map-picker-confirm"
            onClick={handleConfirm}
            disabled={!point || resolving}
          >
            {t('map_picker.confirm')}
          </button>
        </div>
      </div>
    </div>
  );
}
