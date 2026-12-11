import React, { useState, useEffect, useRef } from 'react';
import { Star, X, Send, CheckCircle2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import './ReviewModal.css';

export default function ReviewModal({ partner, onSubmit, onSkip }) {
    const { t } = useTranslation();
    const [rating, setRating] = useState(0);
    const [hover, setHover] = useState(0);
    const [text, setText] = useState('');
    const [submitting, setSubmitting] = useState(false);
    const [submitted, setSubmitted] = useState(false);
    const [submitError, setSubmitError] = useState('');
    const dialogRef = useRef(null);
    const onSkipRef = useRef(onSkip);
    const submittedRef = useRef(submitted);

    useEffect(() => {
        onSkipRef.current = onSkip;
    }, [onSkip]);

    useEffect(() => {
        submittedRef.current = submitted;
    }, [submitted]);

    useEffect(() => {
        const previous = /** @type {HTMLElement | null} */ (document.activeElement);
        const dialog = dialogRef.current;
        (dialog?.querySelector('button:not([data-close-modal]), textarea')
            ?? dialog?.querySelector('button'))?.focus();
        const onKeyDown = (event) => {
            if (event.key === 'Escape') {
                event.preventDefault();
                onSkipRef.current?.();
                return;
            }
            if (event.key !== 'Tab' || !dialog) return;
            const focusable = [...dialog.querySelectorAll('button:not([disabled]), textarea, input, select, a[href]')]
                .filter((element) => element.offsetParent !== null);
            if (!focusable.length) return;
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
        document.addEventListener('keydown', onKeyDown);
        return () => {
            document.removeEventListener('keydown', onKeyDown);
            previous?.focus?.();
        };
    }, []);

    const handleSubmit = async () => {
        if (rating === 0 || submitting) return;
        setSubmitting(true);
        setSubmitError('');
        try {
            const result = await onSubmit(rating, text.trim());
            const ok = typeof result === 'object' && result !== null ? result.ok !== false : result !== false;
            if (ok) {
                setSubmitted(true);
            } else if (typeof result === 'object' && result?.error) {
                setSubmitError(result.error);
            }
        } catch (err) {
            setSubmitError(err?.message || t('common.error'));
        } finally {
            setSubmitting(false);
        }
    };

    if (submitted) {
        return (
            <div className="modal-overlay" onClick={(e) => /** @type {HTMLElement} */ (e.target).className === 'modal-overlay' && onSkip?.()}>
                <div ref={dialogRef} className="review-modal" role="dialog" aria-modal="true" aria-labelledby="review-title" style={{ textAlign: 'center', padding: '2.5rem 1.5rem' }}>
                    <div aria-hidden="true" style={{ width: 56, height: 56, borderRadius: '50%', background: 'var(--accent-border)', color: 'var(--primary)', display: 'flex', alignItems: 'center', justifyContent: 'center', margin: '0 auto 1rem auto' }}>
                        <CheckCircle2 size={32} />
                    </div>
                    <h3 id="review-title" role="status" style={{ color: 'var(--primary)', marginBottom: '0.5rem' }}>{t('review.thanks')}</h3>
                    <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem', marginBottom: '1.25rem' }}>{t('review.community')}</p>
                    <button
                        type="button"
                        onClick={() => onSkip?.()}
                        className="primary-btn"
                        style={{ width: 'auto', minWidth: 140, minHeight: 44, padding: '10px 24px' }}
                    >
                        {t('common.close')}
                    </button>
                </div>
            </div>
        );
    }

    return (
        <div className="modal-overlay" onClick={(e) => /** @type {HTMLElement} */ (e.target).className === 'modal-overlay' && onSkip()}>
            <div ref={dialogRef} className="review-modal" role="dialog" aria-modal="true" aria-labelledby="review-title">
                {/* Заголовок */}
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem' }}>
                    <h3 id="review-title" style={{ color: 'var(--text-main)', fontSize: '1.1rem' }}>{t('review.title')}</h3>
                    <button type="button" data-close-modal="true" onClick={onSkip} aria-label={t('cancel')} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)', padding: 10, minWidth: 44, minHeight: 44 }}>
                        <X size={20} aria-hidden="true" />
                    </button>
                </div>

                {/* Аватар попутчика */}
                <div style={{ textAlign: 'center', marginBottom: '1.5rem' }}>
                    <img
                        src={partner?.photo || `https://i.pravatar.cc/150?u=${partner?.id}`}
                        alt={partner?.name}
                        style={{ width: 70, height: 70, borderRadius: '50%', objectFit: 'cover', border: '3px solid var(--accent-soft)', marginBottom: '8px' }}
                    />
                    <div style={{ fontWeight: 600, color: 'var(--text-main)' }}>{partner?.name || t('matches.passenger')}</div>
                    <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>{t('review.how_was_trip')}</div>
                </div>

                {/* Звёзды */}
                <div role="group" aria-label={t('review.title')} style={{ display: 'flex', justifyContent: 'center', gap: '8px', marginBottom: '1.5rem' }}>
                    {[1, 2, 3, 4, 5].map((star) => (
                        <button
                            key={star}
                            type="button"
                            aria-label={`${star} / 5`}
                            aria-pressed={rating === star}
                            onClick={() => setRating(star)}
                            onMouseEnter={() => setHover(star)}
                            onMouseLeave={() => setHover(0)}
                            style={{
                                background: 'none',
                                border: 'none',
                                cursor: 'pointer',
                                padding: '4px',
                                transition: 'transform 0.1s',
                                transform: (hover || rating) >= star ? 'scale(1.2)' : 'scale(1)',
                            }}
                        >
                            <Star
                                size={36}
                                fill={(hover || rating) >= star ? 'var(--warning)' : 'none'}
                                color={(hover || rating) >= star ? 'var(--warning)' : 'var(--text-muted)'}
                                strokeWidth={1.5}
                            />
                        </button>
                    ))}
                </div>

                {/* Подпись к рейтингу */}
                {(hover || rating) > 0 && (
                    <div style={{ textAlign: 'center', color: 'var(--warning-strong)', fontWeight: 600, fontSize: '0.9rem', marginBottom: '1rem' }}>
                        {[t('review.rating.0'), t('review.terrible'), t('review.bad'), t('review.ok'), t('review.good'), t('review.great')][(hover || rating)]}
                    </div>
                )}

                {/* Комментарий */}
                <label htmlFor="review-comment" className="sr-only">{t('review.placeholder')}</label>
                <textarea
                    id="review-comment"
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    placeholder={t('review.placeholder')}
                    rows={3}
                    style={{
                        width: '100%',
                        padding: '10px 14px',
                        border: '1px solid var(--border-subtle)',
                        borderRadius: '10px',
                        fontSize: '0.9rem',
                        resize: 'none',
                        outline: 'none',
                        color: 'var(--text-main)',
                        background: 'var(--bg-input)',
                        transition: 'border-color 0.2s',
                        boxSizing: 'border-box',
                        marginBottom: '1rem',
                        fontFamily: 'inherit',
                    }}
                    onFocus={(e) => e.target.style.borderColor = 'var(--primary)'}
                    onBlur={(e) => e.target.style.borderColor = 'var(--border-subtle)'}
                />

                {submitError && (
                    <p role="alert" style={{ margin: '0 0 0.75rem', fontSize: '0.84rem', color: 'var(--danger)' }}>
                        {submitError}
                    </p>
                )}

                {/* Кнопки */}
                <div style={{ display: 'flex', gap: '10px' }}>
                    <button
                        type="button"
                        onClick={onSkip}
                        style={{
                            flex: 1,
                            padding: '12px',
                            border: '1px solid var(--border-subtle)',
                            borderRadius: '10px',
                            background: 'var(--bg-card)',
                            color: 'var(--text-muted)',
                            fontSize: '0.95rem',
                            cursor: 'pointer',
                        }}
                    >
                        {t('review.skip')}
                    </button>
                    <button
                        type="button"
                        onClick={handleSubmit}
                        disabled={rating === 0 || submitting}
                        aria-busy={submitting}
                        style={{
                            flex: 2,
                            minHeight: 46,
                            padding: '12px',
                            border: 'none',
                            borderRadius: '12px',
                            background: rating === 0 || submitting
                                ? 'var(--border-subtle)'
                                : 'var(--primary)',
                            color: rating === 0 || submitting ? 'var(--text-subtle)' : 'var(--on-primary)',
                            fontSize: '0.95rem',
                            fontWeight: 700,
                            cursor: rating === 0 || submitting ? 'not-allowed' : 'pointer',
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            gap: '6px',
                            transition: 'background-color 0.2s ease',
                        }}
                    >
                        <Send size={16} />
                        {t('review.submit')}
                    </button>
                </div>
            </div>

        </div>
    );
}
