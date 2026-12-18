import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Star, Check, X, Clock, User } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useModalFocusTrap } from '../hooks/useModalFocusTrap';
import UserAvatar from './UserAvatar';
import './TripRequestModal.css';

const AUTO_DECLINE_SECONDS = 60;

export default function TripRequestModal({ request, onAccept, onDecline, onTimeout, onDismiss }) {
    const { t } = useTranslation();
    const [timeLeft, setTimeLeft] = useState(AUTO_DECLINE_SECONDS);
    const [submittingAction, setSubmittingAction] = useState(null);
    const dialogRef = useRef(null);
    const requestId = request?.id;
    const requestRef = useRef(request);
    const onDismissRef = useRef(onDismiss || onTimeout);
    const onExpireRef = useRef(onTimeout || onDecline);
    const timedOutRequestIdRef = useRef(null);

    useEffect(() => {
        requestRef.current = request;
        onDismissRef.current = onDismiss || onTimeout;
        onExpireRef.current = onTimeout || onDecline;
    }, [request, onDismiss, onTimeout, onDecline]);

    const handleEscape = useCallback(() => {
        const currentRequest = requestRef.current;
        if (currentRequest && !submittingAction) {
            onDismissRef.current?.(currentRequest.id);
        }
    }, [submittingAction]);

    useModalFocusTrap({
        containerRef: dialogRef,
        onClose: handleEscape,
        initialFocusSelector: ['[data-autofocus]', 'button:not([disabled])'],
        enabled: Boolean(request),
        resetKey: requestId,
    });

    // Таймер: если водитель не ответил за 60 сек — автоотклонение (или скрытие для отложенных поездок)
    useEffect(() => {
        if (requestId == null) return undefined;
        setTimeLeft(AUTO_DECLINE_SECONDS);
        setSubmittingAction(null);
        timedOutRequestIdRef.current = null;
        const timer = setInterval(() => {
            setTimeLeft((prev) => (prev <= 1 ? 0 : prev - 1));
        }, 1000);
        return () => clearInterval(timer);
    }, [requestId]);

    useEffect(() => {
        if (
            requestId != null
            && timeLeft === 0
            && !submittingAction
            && timedOutRequestIdRef.current !== requestId
        ) {
            timedOutRequestIdRef.current = requestId;
            onExpireRef.current?.(requestId);
        }
    }, [requestId, timeLeft, submittingAction]);

    if (!request) return null;

    const progress = (timeLeft / AUTO_DECLINE_SECONDS) * 100;
    const urgency = timeLeft <= 10;

    return (
        <div
            ref={dialogRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="trip-request-title"
            aria-describedby="trip-request-desc"
            style={{
                position: 'fixed', inset: 0,
                background: 'var(--surface-overlay)',
                zIndex: 1000,
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                padding: '1rem',
                backdropFilter: 'blur(6px)',
            }}
        >
            <div style={{
                background: 'var(--bg-card)', borderRadius: '24px', padding: '1.5rem',
                width: '100%', maxWidth: '360px',
                boxShadow: '0 24px 70px var(--shadow-strong)',
                animation: 'req-slide-up 0.3s cubic-bezier(0.34, 1.56, 0.64, 1)',
                position: 'relative', overflow: 'hidden',
            }}>

                {/* Прогресс-бар вверху (тает по мере истечения времени) */}
                <div style={{
                    position: 'absolute', top: 0, left: 0, right: 0, height: '4px',
                    background: 'var(--border-subtle)', borderRadius: '24px 24px 0 0',
                }}>
                    <div style={{
                        height: '100%', borderRadius: '24px 0 0 0',
                        background: urgency ? 'var(--danger)' : 'var(--primary)',
                        width: `${progress}%`,
                        transition: 'width 1s linear, background-color 0.5s ease',
                    }} />
                </div>

                {/* Иконка-пульс */}
                <div style={{ textAlign: 'center', marginBottom: '1.2rem', paddingTop: '0.5rem' }}>
                    <div style={{
                        width: 56, height: 56, borderRadius: '50%',
                        background: urgency ? 'var(--danger)' : 'var(--primary)',
                        display: 'flex', alignItems: 'center', justifyContent: 'center',
                        margin: '0 auto 0.75rem',
                        animation: urgency ? 'req-urgent-pulse 1s ease-in-out infinite' : 'req-ring-pulse 2s ease-in-out infinite',
                    }}>
                        <User size={26} color='var(--on-primary)' />
                    </div>
                    <h3 id="trip-request-title" style={{ color: 'var(--text-main)', margin: 0, fontSize: '1.15rem', fontWeight: 800 }}>
                        {t('modal.request_title')}
                    </h3>
                    <p id="trip-request-desc" style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginTop: '4px' }}>
                        {t('modal.request_desc')}
                    </p>
                    {/* Таймер */}
                    <div style={{
                        display: 'inline-flex', alignItems: 'center', gap: 5,
                        marginTop: '6px',
                        padding: '4px 12px', borderRadius: '20px',
                        background: urgency ? 'var(--danger-soft)' : 'var(--bg-subtle)',
                        color: urgency ? 'var(--danger-strong)' : 'var(--primary-hover)',
                        fontSize: '0.82rem', fontWeight: 700,
                    }}>
                        <Clock size={13} />
                        {urgency
                            ? t('modal.request_urgent', { seconds: timeLeft })
                            : t('modal.request_auto_decline', { seconds: timeLeft })}
                    </div>
                </div>

                {/* Информация о пассажире */}
                <div style={{
                    display: 'flex', alignItems: 'center', gap: '12px',
                    background: 'var(--bg-input)', borderRadius: '14px', padding: '14px',
                    marginBottom: '1rem',
                    border: '1.5px solid var(--border-subtle)',
                }}>
                    <UserAvatar
                        photo={request.requester_photo}
                        name={request.requester_name}
                        size={56}
                        style={{
                            width: 56, height: 56, borderRadius: '50%',
                            objectFit: 'cover', border: '2.5px solid var(--accent-soft)',
                            boxShadow: '0 2px 8px var(--shadow-medium)',
                        }}
                    />
                    <div style={{ flex: 1 }}>
                        <div style={{ fontWeight: 700, color: 'var(--text-main)', fontSize: '1.05rem' }}>
                            {request.requester_name}
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 4, color: 'var(--warning)', fontSize: '0.85rem', marginTop: '3px' }}>
                            <Star size={13} fill="var(--warning)" />
                            <span style={{ fontWeight: 600 }}>{(request.requester_rating || 5.0).toFixed(1)}</span>
                            <span style={{ color: 'var(--text-muted)', fontWeight: 400 }}>{t('profile.rating')}</span>
                        </div>
                    </div>
                </div>

                {/* Маршрут пассажира и оценка отклонения */}
                <div style={{
                    background: 'var(--accent-soft)', borderRadius: '12px', padding: '12px 14px',
                    marginBottom: '1.2rem', fontSize: '0.88rem',
                    border: '1px solid var(--accent-soft)',
                }}>
                    {request.passenger_origin && (
                        <div style={{ fontSize: '0.72rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--primary)', marginBottom: '6px' }}>
                            {t('modal.request_pax_route')}
                        </div>
                    )}
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: '8px', color: 'var(--text-main)' }}>
                        <div style={{ width: 8, height: 8, borderRadius: '50%', background: 'var(--primary)', flexShrink: 0 }} />
                        <span style={{ fontWeight: 600 }}>{request.passenger_origin || request.origin}</span>
                    </div>
                    <div style={{ width: 1, height: 12, background: 'var(--accent-border)', marginLeft: 3, marginBottom: 8 }} />
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: '8px', color: 'var(--text-main)' }}>
                        <div style={{ width: 8, height: 8, borderRadius: '50%', background: 'var(--danger)', flexShrink: 0 }} />
                        <span style={{ fontWeight: 600 }}>{request.passenger_destination || request.destination}</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, color: 'var(--text-muted)', marginTop: 4, flexWrap: 'wrap' }}>
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                            <Clock size={13} />
                            <span>{request.passenger_time || request.time}</span>
                        </span>
                        {request.seats_needed > 1 && (
                            <span style={{ fontWeight: 700, color: 'var(--primary)', fontSize: '0.8rem' }}>
                                {t('modal.request_seats_count', { count: request.seats_needed })}
                            </span>
                        )}
                    </div>
                    {(request.pickup_distance_m != null || request.dropoff_distance_m != null) && (() => {
                        const pickupM = request.pickup_distance_m ?? 0;
                        const dropoffM = request.dropoff_distance_m ?? 0;
                        const maxM = Math.max(pickupM, dropoffM);
                        const isFar = maxM >= 500;
                        return (
                            <div style={{
                                marginTop: '8px',
                                padding: '6px 9px',
                                borderRadius: '8px',
                                fontSize: '0.76rem',
                                fontWeight: 700,
                                background: isFar ? 'var(--warning-soft, rgba(245, 158, 11, 0.14))' : 'var(--bg-card)',
                                color: isFar ? 'var(--warning, #d97706)' : 'var(--primary)',
                                border: '1px solid var(--border-subtle)',
                            }}>
                                {maxM <= 150
                                    ? t('modal.request_fit_on_route', { meters: maxM })
                                    : t('modal.request_fit_offset', { pickup: pickupM, dropoff: dropoffM })}
                                {request.detour_minutes > 0 ? ` · ${t('modal.request_detour_min', { minutes: request.detour_minutes })}` : ''}
                            </div>
                        );
                    })()}
                </div>

                {/* Кнопки */}
                <div style={{ display: 'flex', gap: '10px' }}>
                    <button
                        type="button"
                        disabled={submittingAction !== null}
                        aria-busy={submittingAction === 'decline'}
                        onClick={async () => {
                            if (submittingAction !== null) return;
                            setSubmittingAction('decline');
                            try {
                                await Promise.resolve(onDecline(request.id));
                            } finally {
                                setSubmittingAction(null);
                            }
                        }}
                        style={{
                            flex: 1, padding: '13px', border: '1.5px solid var(--border-subtle)',
                            borderRadius: '14px', background: 'var(--bg-card)',
                            color: 'var(--text-muted)', fontWeight: 600,
                            cursor: submittingAction ? 'not-allowed' : 'pointer',
                            opacity: submittingAction ? 0.65 : 1,
                            display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                            fontSize: '0.95rem', transition: 'all 0.2s',
                        }}
                        onMouseEnter={e => { e.currentTarget.style.background = 'var(--danger-soft)'; e.currentTarget.style.borderColor = 'var(--danger-border)'; e.currentTarget.style.color = 'var(--danger)'; }}
                        onMouseLeave={e => { e.currentTarget.style.background = 'var(--bg-card)'; e.currentTarget.style.borderColor = 'var(--border-subtle)'; e.currentTarget.style.color = 'var(--text-muted)'; }}
                    >
                        <X size={18} /> {t('modal.decline')}
                    </button>
                    <button
                        type="button"
                        data-autofocus
                        disabled={submittingAction !== null}
                        aria-busy={submittingAction === 'accept'}
                        onClick={async () => {
                            if (submittingAction !== null) return;
                            setSubmittingAction('accept');
                            try {
                                await Promise.resolve(onAccept(request.id, request.trip_id, request.requester_id, request.requester_trip_id));
                            } finally {
                                setSubmittingAction(null);
                            }
                        }}
                        style={{
                            flex: 2, minHeight: 46, padding: '12px', border: 'none',
                            borderRadius: '14px',
                            background: 'var(--primary)',
                            color: 'var(--on-primary)', fontWeight: 800,
                            cursor: submittingAction ? 'not-allowed' : 'pointer',
                            opacity: submittingAction ? 0.7 : 1,
                            display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                            fontSize: '0.95rem', transition: 'background-color 0.2s ease',
                            letterSpacing: '0.3px',
                        }}
                        onMouseEnter={e => { e.currentTarget.style.background = 'var(--primary-hover)'; }}
                        onMouseLeave={e => { e.currentTarget.style.background = 'var(--primary)'; }}
                    >
                        <Check size={18} /> {t('modal.accept')}
                    </button>
                </div>
            </div>
        </div>
    );
}
