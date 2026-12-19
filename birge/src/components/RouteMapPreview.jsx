import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Calendar, Clock, CreditCard, Navigation, Users } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { lockBodyScroll } from '../hooks/useModalFocusTrap';
import './RouteMapPreview.css';

const RealMap = lazy(() => import('./RealMap'));

const HISTORY_ENTRY_KEY = '__birgeRoutePreview';
const PREVIEW_FIT_TOP_LEFT = [36, 86];
const PREVIEW_FIT_BOTTOM_RIGHT = [36, 290];

export default function RouteMapPreview({
  role,
  from,
  to,
  fromCoords = null,
  toCoords = null,
  dateLabel,
  time,
  seats,
  price,
  negotiable = false,
  onClose,
  onSearch,
}) {
  const { t } = useTranslation();
  const [routeInfo, setRouteInfo] = useState(null);
  const dialogRef = useRef(null);
  const closeRef = useRef(null);
  const onCloseRef = useRef(onClose);
  const onSearchRef = useRef(onSearch);
  const historyEntryRef = useRef(false);
  const pendingSearchRef = useRef(false);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    onSearchRef.current = onSearch;
  }, [onSearch]);

  const requestClose = useCallback((searchAfter = false) => {
    if (historyEntryRef.current) {
      if (searchAfter) pendingSearchRef.current = true;
      window.history.back();
      return;
    }
    onCloseRef.current();
    if (searchAfter) onSearchRef.current();
  }, []);

  useEffect(() => {
    if (!historyEntryRef.current) {
      try {
        window.history.pushState(
          { ...(window.history.state || {}), [HISTORY_ENTRY_KEY]: true },
          document.title
        );
        historyEntryRef.current = true;
      } catch {
        historyEntryRef.current = false;
      }
    }

    const handlePopState = () => {
      if (!historyEntryRef.current) return;
      historyEntryRef.current = false;
      onCloseRef.current();
      if (pendingSearchRef.current) {
        pendingSearchRef.current = false;
        onSearchRef.current();
      }
    };

    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  useEffect(() => {
    const previousFocus = /** @type {HTMLElement | null} */ (document.activeElement);
    const unlockScroll = lockBodyScroll();
    closeRef.current?.focus({ preventScroll: true });

    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        requestClose();
        return;
      }
      if (event.key !== 'Tab') return;

      const focusable = dialogRef.current?.querySelectorAll(
        'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
      );
      if (!focusable?.length) return;

      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      unlockScroll();
      if (typeof previousFocus?.focus === 'function') {
        previousFocus.focus({ preventScroll: true });
      }
    };
  }, [requestClose]);

  return (
    <div
      className="route-preview"
      role="dialog"
      aria-modal="true"
      aria-labelledby="route-preview-title"
      ref={dialogRef}
    >
      <div className="route-preview-map">
        <Suspense
          fallback={(
            <div style={{ height: '100%', display: 'grid', placeItems: 'center', color: 'var(--text-muted)', fontSize: '0.88rem' }}>
              {t('map.loading')}
            </div>
          )}
        >
          <RealMap
            from={from}
            to={to}
            fromCoords={fromCoords}
            toCoords={toCoords}
            height="100%"
            borderRadius="0"
            framed={false}
            showLegend={false}
            showEtaPill={false}
            showFallbackRoute={true}
            zoomPosition="topright"
            fitPaddingTopLeft={PREVIEW_FIT_TOP_LEFT}
            fitPaddingBottomRight={PREVIEW_FIT_BOTTOM_RIGHT}
            isOverlayPreview={true}
            onRouteInfo={setRouteInfo}
          />
        </Suspense>
      </div>

      <div className="route-preview-topbar">
        <button
          type="button"
          className="route-preview-icon-btn"
          onClick={() => requestClose()}
          aria-label={t('preview.back_to_search')}
          ref={closeRef}
        >
          <ArrowLeft size={19} aria-hidden="true" />
        </button>
        <span className="route-preview-topbar-title">{t('preview.topbar_title')}</span>
        <button type="button" className="route-preview-edit" onClick={() => requestClose()}>
          {t('preview.edit')}
        </button>
      </div>

      <section className="route-preview-sheet">
        <div className="route-preview-sheet-head">
          <h2 id="route-preview-title">{t('preview.sheet_title')}</h2>
          <span className="route-preview-role">{role === 'driver' ? t('matches.driver') : t('matches.passenger')}</span>
        </div>

        <div className="route-preview-route">
          <div className="route-preview-point">
            <span className="route-preview-dot route-preview-dot-from" aria-hidden="true" />
            <div className="route-preview-point-copy">
              <span className="route-preview-point-label">{t('search.from')}</span>
              <span className="route-preview-point-value">{from}</span>
            </div>
          </div>
          <div className="route-preview-connector" aria-hidden="true" />
          <div className="route-preview-point">
            <span className="route-preview-dot route-preview-dot-to" aria-hidden="true" />
            <div className="route-preview-point-copy">
              <span className="route-preview-point-label">{t('search.to')}</span>
              <span className="route-preview-point-value">{to}</span>
            </div>
          </div>
        </div>

        <div className="route-preview-meta">
          <span><Calendar size={14} aria-hidden="true" />{dateLabel}</span>
          <span><Clock size={14} aria-hidden="true" />{time}</span>
          {routeInfo && (
            <span>
              <Navigation size={14} aria-hidden="true" />
              {t('map.eta_badge', { distance: routeInfo.distance_km, minutes: routeInfo.eta_minutes })}
            </span>
          )}
          {role === 'driver' && (
            <>
              <span><Users size={14} aria-hidden="true" />{t('preview.seats_count', { count: seats })}</span>
              <span>
                <CreditCard size={14} aria-hidden="true" />
                {negotiable
                  ? t('common.by_agreement')
                  : price > 0
                    ? t('preview.price_som', { price })
                    : t('common.free')}
              </span>
            </>
          )}
        </div>

        <button type="button" className="primary-btn route-preview-cta" onClick={() => requestClose(true)}>
          <span>{role === 'driver' ? t('dash.find_passengers') : t('dash.find_driver')}</span>
          <ArrowRight size={17} aria-hidden="true" />
        </button>

        <p className="route-preview-attribution">
          {'© '}
          <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a>
          {' · '}
          <a href="https://openfreemap.org" target="_blank" rel="noopener noreferrer">OpenFreeMap</a>
        </p>
      </section>

    </div>
  );
}
