import React, { useEffect, useRef, useState } from 'react';
import { Check, Copy, CreditCard, Send } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../../utils/api';
import { copyToClipboardSafely } from '../../utils/platform';

/**
 * Payment instructions and driver transfer details card for passengers.
 * @param {{
 *   trip: { id?: number, role?: string, user_id?: number, userId?: number, price_negotiable?: boolean, price_per_seat?: number, price?: number },
 *   isDriver: boolean,
 *   currentUserId?: number | string | null,
 * }} props
 */
export default function TripPaymentCard({ trip, isDriver, currentUserId = null }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  const [driverPayment, setDriverPayment] = useState({ bank: '', details: '' });
  const [paymentLoaded, setPaymentLoaded] = useState(false);
  const [paymentError, setPaymentError] = useState('');
  const [accessDenied, setAccessDenied] = useState(false);
  const [notifyingPaid, setNotifyingPaid] = useState(false);
  const [paidSent, setPaidSent] = useState(false);
  const copiedTimerRef = useRef(null);
  const activeTripIdRef = useRef(trip?.id ?? null);
  const tRef = useRef(t);
  activeTripIdRef.current = trip?.id ?? null;
  tRef.current = t;

  const tripOwnerId = trip?.user_id ?? trip?.userId;
  const isOwnPassengerTrip = !isDriver
    && trip?.role === 'passenger'
    && currentUserId != null
    && tripOwnerId != null
    && Number(tripOwnerId) === Number(currentUserId);
  const shouldHideCard = isDriver || isOwnPassengerTrip || accessDenied;

  useEffect(() => () => {
    clearTimeout(copiedTimerRef.current);
  }, []);

  // Реквизиты водителя выдаются только участникам конкретной поездки.
  useEffect(() => {
    setDriverPayment({ bank: '', details: '' });
    setPaymentError('');
    setPaymentLoaded(false);
    setAccessDenied(false);
    setCopied(false);
    setPaidSent(false);
    setNotifyingPaid(false);

    if (isDriver || isOwnPassengerTrip || !trip?.id) return undefined;

    let active = true;
    api.getTripPayment(trip.id).then((p) => {
      if (!active) return;
      if (p) {
        setDriverPayment({
          bank: p.payment_bank || '',
          details: p.payment_details || '',
        });
        setPaymentError('');
      }
      setPaymentLoaded(true);
    }).catch((e) => {
      if (!active) return;
      if (Number(e?.status) === 403) {
        setAccessDenied(true);
        setPaymentError('');
      } else {
        setPaymentError(tRef.current('payment.load_error'));
      }
      setPaymentLoaded(true);
    });

    return () => {
      active = false;
    };
  }, [isDriver, isOwnPassengerTrip, trip?.id]);

  if (shouldHideCard) return null;

  const handleCopyPayment = async () => {
    const targetDetails = driverPayment.details;
    if (!targetDetails) {
      setPaymentError(t('payment.not_specified'));
      return;
    }
    setPaymentError('');
    const copiedOk = await copyToClipboardSafely(targetDetails);
    if (!copiedOk) {
      setCopied(false);
      setPaymentError(t('payment.copy_error'));
      return;
    }
    setCopied(true);
    clearTimeout(copiedTimerRef.current);
    copiedTimerRef.current = setTimeout(() => setCopied(false), 3500);
  };

  const handleNotifyPaid = async () => {
    const requestTripId = trip?.id;
    if (!requestTripId || notifyingPaid || paidSent) return;
    setNotifyingPaid(true);
    setPaymentError('');
    try {
      await api.sendChatMessage(requestTripId, t('payment.paid_chat_msg'));
      if (activeTripIdRef.current === requestTripId) {
        setPaidSent(true);
      }
    } catch {
      if (activeTripIdRef.current === requestTripId) {
        setPaymentError(t('payment.paid_error'));
      }
    } finally {
      if (activeTripIdRef.current === requestTripId) {
        setNotifyingPaid(false);
      }
    }
  };

  return (
    <div className="trip-payment-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div className="trip-payment-icon">
            <CreditCard size={18} />
          </div>
          <div>
            <span style={{ fontWeight: 700, fontSize: '0.9rem', color: 'var(--text-main)' }}>
              {t('payment.title')}
            </span>
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
              {trip.price_negotiable
                ? t('payment.negotiable')
                : (trip.price_per_seat || trip.price || 0) > 0
                  ? `${trip.price_per_seat || trip.price} ${t('common.som')} ${t('payment.per_seat')}`
                  : t('payment.free_voluntary')}
            </div>
          </div>
        </div>
        {!trip.price_negotiable && (trip.price_per_seat || trip.price || 0) > 0 && (
          <span style={{ fontSize: '1.15rem', fontWeight: 800, color: 'var(--primary)', fontVariantNumeric: 'tabular-nums' }}>
            {trip.price_per_seat || trip.price} <span style={{ fontSize: '0.82rem' }}>{t('common.som')}</span>
          </span>
        )}
      </div>

      {paymentError && (
        <p style={{ fontSize: '0.78rem', color: 'var(--warning-strong)', margin: '0 0 4px', fontWeight: 600 }}>
          {paymentError}
        </p>
      )}

      {(driverPayment.bank || driverPayment.details) && (
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            gap: 2,
            background: 'var(--bg-subtle)',
            borderRadius: 10,
            padding: '8px 10px',
          }}
        >
          {driverPayment.bank && (
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>
              {t('payment.bank_label')}: {driverPayment.bank}
            </span>
          )}
          {driverPayment.details && (
            <span style={{ fontSize: '0.9rem', color: 'var(--text-main)', fontWeight: 700, wordBreak: 'break-word' }}>
              {driverPayment.details}
            </span>
          )}
        </div>
      )}

      {driverPayment.details ? (
        <div className="trip-payment-actions">
          <button type="button" onClick={handleCopyPayment} className="trip-payment-btn">
            {copied ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}
            <span>{copied ? t('payment.copied') : t('payment.copy_btn')}</span>
          </button>
          <button
            type="button"
            onClick={handleNotifyPaid}
            disabled={notifyingPaid || paidSent}
            className="trip-payment-btn"
          >
            {paidSent ? <Check size={15} aria-hidden="true" /> : <Send size={15} aria-hidden="true" />}
            <span>{paidSent ? t('payment.paid_sent') : t('payment.paid_btn')}</span>
          </button>
        </div>
      ) : (
        paymentLoaded && !paymentError && (
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: 0 }}>
            {t('payment.not_specified')}. {t('payment.cash_fallback')}
          </p>
        )
      )}
    </div>
  );
}
