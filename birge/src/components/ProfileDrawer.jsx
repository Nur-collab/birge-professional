import React, { useEffect, useRef, useState } from 'react';
import {
  Car,
  ChevronRight,
  Clock,
  ExternalLink,
  FileText,
  LogOut,
  Moon,
  Settings,
  ShieldCheck,
  Star,
  Sun,
  User,
  X,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { lockBodyScroll } from '../hooks/useModalFocusTrap';
import { isNativeApp, openExternalUrl, triggerHaptic } from '../utils/platform';
import { formatUserRating } from '../utils/rating';
import './ProfileDrawer.css';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',');

export default function ProfileDrawer({
  open,
  onClose,
  currentUser,
  theme,
  onToggleTheme,
  onOpenProfile,
  onOpenHistory,
  onOpenSettings,
  onLogout,
  returnFocusRef,
}) {
  const { t } = useTranslation();
  const panelRef = useRef(null);
  const closeBtnRef = useRef(null);
  const touchStartRef = useRef(null);
  const swipeActiveRef = useRef(false);
  const skipRestoreFocusRef = useRef(false);
  const [dragX, setDragX] = useState(0);

  useEffect(() => {
    if (!open) {
      setDragX(0);
      skipRestoreFocusRef.current = false;
      return undefined;
    }

    const unlockScroll = lockBodyScroll();
    const returnFocusTarget = returnFocusRef?.current;

    const focusTimer = setTimeout(() => {
      closeBtnRef.current?.focus();
    }, 30);

    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key !== 'Tab' || !panelRef.current) return;
      const focusables = Array.from(panelRef.current.querySelectorAll(FOCUSABLE_SELECTOR));
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      clearTimeout(focusTimer);
      unlockScroll();
      document.removeEventListener('keydown', handleKeyDown);
      if (!skipRestoreFocusRef.current) {
        returnFocusTarget?.focus?.();
      }
    };
  }, [open, onClose, returnFocusRef]);

  if (!open) return null;

  const hasRealPhoto = Boolean(currentUser?.photo && !currentUser.photo.includes('i.pravatar.cc'));
  const initial = (currentUser?.name || 'B').trim().slice(0, 1).toUpperCase();
  const tripsToday = Math.min(Number(currentUser?.trips_today || 0), 3);

  const navigateAndClose = (cb) => {
    void triggerHaptic('light');
    skipRestoreFocusRef.current = true;
    onClose();
    cb?.();
  };

  const handleTouchStart = (e) => {
    const t0 = e.touches?.[0];
    touchStartRef.current = t0 ? { x: t0.clientX, y: t0.clientY } : null;
    swipeActiveRef.current = false;
  };

  const handleTouchMove = (e) => {
    const start = touchStartRef.current;
    const t0 = e.touches?.[0];
    if (!start || !t0) return;
    const deltaX = t0.clientX - start.x;
    const deltaY = Math.abs(t0.clientY - start.y);
    if (!swipeActiveRef.current) {
      if (deltaX > 14 && deltaX > deltaY * 1.3) {
        swipeActiveRef.current = true;
      } else {
        return;
      }
    }
    if (deltaX > 0) {
      setDragX(Math.min(deltaX, 180));
    }
  };

  const handleTouchEnd = () => {
    if (swipeActiveRef.current && dragX > 64) {
      void triggerHaptic('light');
      onClose();
    } else {
      setDragX(0);
    }
    touchStartRef.current = null;
    swipeActiveRef.current = false;
  };

  return (
    <div className="profile-drawer-backdrop" onClick={onClose}>
      <aside
        ref={panelRef}
        className="profile-drawer-panel"
        role="dialog"
        aria-modal="true"
        aria-label={t('drawer.aria')}
        onClick={(e) => e.stopPropagation()}
        onTouchStart={handleTouchStart}
        onTouchMove={handleTouchMove}
        onTouchEnd={handleTouchEnd}
        style={dragX > 0 ? { transform: `translateX(${dragX}px)`, transition: 'none' } : undefined}
      >
        <div className="drawer-top-bar">
          <span className="drawer-kicker">{t('drawer.aria')}</span>
          <button
            ref={closeBtnRef}
            type="button"
            className="drawer-close-btn"
            onClick={onClose}
            aria-label={t('drawer.close_aria')}
          >
            <X size={20} aria-hidden="true" />
          </button>
        </div>

        {currentUser && (
          <div className="drawer-user-card">
            <div className="drawer-user-row">
              {hasRealPhoto ? (
                <img src={currentUser.photo} alt={currentUser.name || t('nav.profile')} className="drawer-avatar" />
              ) : (
                <div className="drawer-avatar drawer-avatar-fallback" aria-hidden="true">
                  {initial}
                </div>
              )}
              <div className="drawer-user-meta">
                <div className="drawer-user-name-row">
                  <span className="drawer-user-name">{currentUser.name}</span>
                  {currentUser.is_verified && (
                    <ShieldCheck size={15} className="drawer-verified-icon" aria-label={t('drawer.verified')} />
                  )}
                </div>
                {currentUser.phone && <div className="drawer-user-phone">{currentUser.phone}</div>}
                <div className="drawer-user-stats">
                  <span className="drawer-stat-pill">
                    <Star size={12} fill="var(--warning)" color="var(--warning)" aria-hidden="true" />
                    {formatUserRating(
                      currentUser.trust_rating,
                      Array.isArray(currentUser.reviews) ? currentUser.reviews.length : currentUser.reviews_count,
                    ) || t('rating.new')}
                  </span>
                  {(currentUser.car_model || tripsToday > 0) && (
                    <span
                      className="drawer-stat-pill"
                      title={t('drawer.trips_today_title', { count: tripsToday })}
                      aria-label={t('drawer.trips_today_title', { count: tripsToday })}
                    >
                      <Car size={12} aria-hidden="true" />
                      {t('drawer.trips_today_short', { count: tripsToday })}
                    </span>
                  )}
                </div>
              </div>
            </div>

            {currentUser.car_model ? (
              <div className="drawer-car-strip">
                <Car size={14} aria-hidden="true" />
                <span>{currentUser.car_model}</span>
                {currentUser.car_plate && (
                  <span className="drawer-car-plate">{currentUser.car_plate.toUpperCase()}</span>
                )}
              </div>
            ) : (
              <button
                type="button"
                className="drawer-car-cta"
                onClick={() => navigateAndClose(onOpenSettings)}
              >
                <Car size={14} aria-hidden="true" />
                <span>{t('drawer.add_car')}</span>
                <ChevronRight size={15} aria-hidden="true" />
              </button>
            )}
          </div>
        )}

        <nav className="drawer-nav" aria-label={t('drawer.aria')}>
          <button
            type="button"
            className="drawer-nav-item"
            onClick={() => navigateAndClose(onOpenProfile)}
          >
            <span className="drawer-nav-icon"><User size={18} aria-hidden="true" /></span>
            <span className="drawer-nav-text">{t('drawer.profile_btn')}</span>
            <ChevronRight size={17} className="drawer-chevron" aria-hidden="true" />
          </button>

          <button
            type="button"
            className="drawer-nav-item"
            onClick={() => navigateAndClose(onOpenHistory)}
          >
            <span className="drawer-nav-icon"><Clock size={18} aria-hidden="true" /></span>
            <span className="drawer-nav-text">{t('profile.history')}</span>
            <ChevronRight size={17} className="drawer-chevron" aria-hidden="true" />
          </button>

          <button
            type="button"
            className="drawer-nav-item"
            onClick={() => navigateAndClose(onOpenSettings)}
          >
            <span className="drawer-nav-icon"><Settings size={18} aria-hidden="true" /></span>
            <span className="drawer-nav-text">{t('profile.settings')}</span>
            <ChevronRight size={17} className="drawer-chevron" aria-hidden="true" />
          </button>

          <button
            type="button"
            className="drawer-nav-item"
            onClick={() => {
              void triggerHaptic('light');
              onToggleTheme?.();
            }}
            aria-pressed={theme === 'dark'}
          >
            <span className="drawer-nav-icon">
              {theme === 'dark' ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
            </span>
            <span className="drawer-nav-text">
              {theme === 'dark' ? t('drawer.theme_light') : t('drawer.theme_dark')}
            </span>
          </button>
        </nav>

        <div className="drawer-legal">
          <a
            href="/terms.html"
            target="_blank"
            rel="noopener noreferrer"
            className="drawer-legal-link"
            onClick={(e) => {
              if (isNativeApp()) {
                e.preventDefault();
                void openExternalUrl('/terms.html', { staticWebPath: true });
              }
            }}
          >
            <FileText size={16} aria-hidden="true" />
            <span>{t('legal.terms')}</span>
            <ExternalLink size={14} className="drawer-chevron" aria-hidden="true" />
          </a>
          <a
            href="/privacy.html"
            target="_blank"
            rel="noopener noreferrer"
            className="drawer-legal-link"
            onClick={(e) => {
              if (isNativeApp()) {
                e.preventDefault();
                void openExternalUrl('/privacy.html', { staticWebPath: true });
              }
            }}
          >
            <ShieldCheck size={16} aria-hidden="true" />
            <span>{t('legal.privacy')}</span>
            <ExternalLink size={14} className="drawer-chevron" aria-hidden="true" />
          </a>
        </div>

        <div className="drawer-footer">
          <button
            type="button"
            className="drawer-logout-btn"
            onClick={() => navigateAndClose(onLogout)}
          >
            <LogOut size={18} aria-hidden="true" />
            <span>{t('profile.logout')}</span>
          </button>
        </div>
      </aside>
    </div>
  );
}
