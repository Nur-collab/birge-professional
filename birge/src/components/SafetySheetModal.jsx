import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Check, Copy, Phone, ShieldAlert, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useModalFocusTrap } from '../hooks/useModalFocusTrap';
import { copyToClipboardSafely } from '../utils/platform';
import './SafetySheetModal.css';

/**
 * Emergency safety sheet shown before dispatching a trip SOS alert.
 * Provides instant tel: links for Kyrgyzstan emergency services, route/vehicle copy,
 * and an explicit confirmation step to send the Telegram support alert.
 * @param {{
 *   trip: { id?: number, from?: string, origin?: string, to?: string, destination?: string, time?: string, driverName?: string, driverCarModel?: string, driverCarColor?: string, driverCarPlate?: string, user?: { name?: string } },
 *   isDriver: boolean,
 *   onSendSos: () => Promise<{ ok?: boolean, message?: string } | void>,
 *   onClose: () => void,
 * }} props
 */
export default function SafetySheetModal({ trip, isDriver, onSendSos, onClose }) {
  const { t } = useTranslation();
  const dialogRef = useRef(null);
  const [sending, setSending] = useState(false);
  const [status, setStatus] = useState(/** @type {{ kind: 'success' | 'error', text: string } | null} */ (null));
  const [copied, setCopied] = useState(false);
  const copiedTimerRef = useRef(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearTimeout(copiedTimerRef.current);
    };
  }, []);

  useModalFocusTrap({
    containerRef: dialogRef,
    onClose: () => {
      if (!sending) onClose();
    },
  });

  const fromLabel = trip?.from || trip?.origin || '—';
  const toLabel = trip?.to || trip?.destination || '—';
  const carBits = [trip?.driverCarModel, trip?.driverCarColor, trip?.driverCarPlate].filter(Boolean);
  const driverLabel = !isDriver ? (trip?.driverName || trip?.user?.name || '') : '';

  const shareSummary = [
    `BIRGE · #${trip?.id ?? '—'}`,
    `${fromLabel} → ${toLabel}${trip?.time ? ` (${trip.time})` : ''}`,
    driverLabel ? `${t('safety.driver_label')}: ${driverLabel}` : '',
    carBits.length > 0 ? `${t('safety.car_label')}: ${carBits.join(' · ')}` : '',
  ].filter(Boolean).join('\n');

  const handleCopy = async () => {
    const ok = await copyToClipboardSafely(shareSummary);
    if (ok && mountedRef.current) {
      setCopied(true);
      clearTimeout(copiedTimerRef.current);
      copiedTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setCopied(false);
      }, 2500);
    } else if (!ok && mountedRef.current) {
      setStatus({ kind: 'error', text: t('safety.copy_error') });
    }
  };

  const handleConfirmSos = async () => {
    if (sending) return;
    setSending(true);
    setStatus(null);
    try {
      const result = await onSendSos?.();
      if (!mountedRef.current) return;
      if (result && result.ok === false) {
        setStatus({ kind: 'error', text: result.message || t('app.panic_failed_desc') });
      } else {
        setStatus({ kind: 'success', text: (result && result.message) || t('app.panic_sent_desc') });
      }
    } catch {
      if (mountedRef.current) {
        setStatus({ kind: 'error', text: t('app.panic_failed_desc') });
      }
    } finally {
      if (mountedRef.current) setSending(false);
    }
  };

  return (
    <div
      className="safety-sheet-overlay"
      onClick={(event) => {
        if (event.target === event.currentTarget && !sending) onClose();
      }}
    >
      <div
        ref={dialogRef}
        className="safety-sheet-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="safety-sheet-title"
      >
        <div className="safety-sheet-head">
          <div className="safety-sheet-heading">
            <span className="safety-sheet-icon" aria-hidden="true">
              <ShieldAlert size={20} />
            </span>
            <div>
              <h3 id="safety-sheet-title">{t('safety.title')}</h3>
              <p>{t('safety.subtitle')}</p>
            </div>
          </div>
          <button
            type="button"
            className="safety-sheet-close"
            onClick={onClose}
            disabled={sending}
            aria-label={t('common.close')}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <div className="safety-sheet-trip-card">
          <div className="safety-sheet-trip-route">{fromLabel} → {toLabel}</div>
          {trip?.time && <div className="safety-sheet-trip-meta">{trip.time}</div>}
          {(driverLabel || carBits.length > 0) && (
            <div className="safety-sheet-trip-meta">
              {[driverLabel, ...carBits].filter(Boolean).join(' · ')}
            </div>
          )}
          <button type="button" className="safety-sheet-copy-btn" onClick={handleCopy}>
            {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
            <span>{copied ? t('safety.copied') : t('safety.copy_route')}</span>
          </button>
        </div>

        <div className="safety-sheet-calls" role="group" aria-label={t('safety.emergency_calls_aria')}>
          <a href="tel:102" className="safety-call-btn is-primary-emergency">
            <Phone size={16} aria-hidden="true" />
            <span>102</span>
            <small>{t('safety.police')}</small>
          </a>
          <a href="tel:103" className="safety-call-btn">
            <Phone size={16} aria-hidden="true" />
            <span>103</span>
            <small>{t('safety.ambulance')}</small>
          </a>
          <a href="tel:112" className="safety-call-btn">
            <Phone size={16} aria-hidden="true" />
            <span>112</span>
            <small>{t('safety.rescue')}</small>
          </a>
        </div>

        {status && (
          <p
            role={status.kind === 'error' ? 'alert' : 'status'}
            className={`safety-sheet-status is-${status.kind}`}
          >
            {status.text}
          </p>
        )}

        <button
          type="button"
          className="safety-sos-confirm-btn"
          onClick={handleConfirmSos}
          disabled={sending}
          aria-busy={sending}
        >
          <AlertTriangle size={17} aria-hidden="true" />
          <span>{sending ? t('safety.sending') : t('safety.send_sos_btn')}</span>
        </button>
        <p className="safety-sheet-note">{t('safety.note')}</p>
      </div>
    </div>
  );
}
