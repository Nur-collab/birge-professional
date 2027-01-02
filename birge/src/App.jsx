import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { Home, Compass, Calendar, Sun, Moon, WifiOff, Menu, ChevronRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import Dashboard from './screens/Dashboard';
import Login from './screens/Login';
import InstallPWA from './components/InstallPWA';
import ProfileDrawer from './components/ProfileDrawer';
import PushNotification from './components/PushNotification';
import ReviewModal from './components/ReviewModal';
import TripRequestModal from './components/TripRequestModal';
import ResumeTripBanner from './components/ResumeTripBanner';
import ErrorBoundary from './components/ErrorBoundary';
import OfflineIndicator from './components/OfflineIndicator';

const Feed = lazy(() => import('./screens/dashboard/Feed'));
const Matches = lazy(() => import('./screens/Matches'));
const Trip = lazy(() => import('./screens/Trip'));
const Profile = lazy(() => import('./screens/Profile'));
const Settings = lazy(() => import('./screens/Settings'));
const TripHistory = lazy(() => import('./screens/TripHistory'));
const ScheduledTrips = lazy(() => import('./screens/ScheduledTrips'));
import useActiveTrip from './hooks/useActiveTrip';
import useAuth from './hooks/useAuth';
import useIncomingRequests from './hooks/useIncomingRequests';
import { resolvePanicOutcome } from './utils/panic';
import useNotifications from './hooks/useNotifications';
import usePassengerAcceptance from './hooks/usePassengerAcceptance';
import useTheme from './hooks/useTheme';
import useTripActions from './hooks/useTripActions';
import useTripSearch from './hooks/useTripSearch';
import { api } from './utils/api';
import { localDateStr } from './utils/date';
import { hideSplashScreenSafely, initMobileLifecycle } from './utils/mobileLifecycle';
import { shouldHideBottomNav } from './utils/keyboard';
import { isNativeApp, triggerHaptic } from './utils/platform';
import { isKnownPath, pathToTab, tabToPath, tripIdFromPath } from './utils/routes';
import './App.css';

function App() {
  const { t } = useTranslation();
  const { theme, toggleTheme } = useTheme();
  const { activeTrip, setActiveTrip, clearActiveTrip } = useActiveTrip();
  const { notification, showNotification, closeNotification } = useNotifications();
  const location = useLocation();
  const navigate = useNavigate();
  const activeTab = pathToTab(location.pathname);
  const routeTripId = tripIdFromPath(location.pathname);
  const initialRouteHandled = useRef(false);
  const mainRef = useRef(null);
  const profileTriggerRef = useRef(null);
  const pathnameRef = useRef(location.pathname);
  const lastPrimaryPathRef = useRef('/');
  const bgChatSeenIdsRef = useRef(new Set());
  const bgChatInitRef = useRef(false);
  const [viewedTrip, setViewedTrip] = useState(null);
  const [unreadCount, setUnreadCount] = useState(0);
  const [inquiryUnread, setInquiryUnread] = useState({ total: 0, byTrip: {} });
  const [showReview, setShowReview] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [routePrefill, setRoutePrefill] = useState(null);
  const [keyboardOpen, setKeyboardOpen] = useState(false);
  const [hasScheduledDriverTrip, setHasScheduledDriverTrip] = useState(false);
  const [isDesktop, setIsDesktop] = useState(() => (
    typeof window !== 'undefined' && Boolean(window.matchMedia?.('(min-width: 768px)')?.matches)
  ));
  const keyboardOpenRef = useRef(false);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return undefined;
    const mq = window.matchMedia('(min-width: 768px)');
    const onChange = (event) => setIsDesktop(event.matches);
    setIsDesktop(mq.matches);
    if (typeof mq.addEventListener === 'function') {
      mq.addEventListener('change', onChange);
      return () => mq.removeEventListener('change', onChange);
    }
    mq.addListener?.(onChange);
    return () => mq.removeListener?.(onChange);
  }, []);
  const loginBackHandlerRef = useRef(null);
  const settingsBackHandlerRef = useRef(null);
  const showNotificationRef = useRef(showNotification);
  const tRef = useRef(t);
  showNotificationRef.current = showNotification;
  tRef.current = t;

  useEffect(() => {
    pathnameRef.current = location.pathname;
    if (['/', '/matches', '/feed', '/scheduled'].includes(location.pathname)) {
      lastPrimaryPathRef.current = location.pathname;
    }
  }, [location.pathname]);

  // Hide the floating tab bar when a virtual keyboard shrinks the mobile viewport.
  // With `interactive-widget=resizes-content` (and Android adjustResize) the layout
  // viewport shrinks together with visualViewport, so their difference stays near
  // zero. Compare against the tallest height seen while the keyboard was closed.
  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const vv = window.visualViewport;
    if (!vv) return undefined;
    let baseline = 0;
    let lastWidth = window.innerWidth;
    let wasViewportShrunk = false;
    const apply = (open) => {
      keyboardOpenRef.current = open;
      setKeyboardOpen(open);
    };
    let blurTimer = null;
    const isTouchOrNarrow = () => (
      window.innerWidth <= 640
      || Boolean(window.matchMedia?.('(pointer: coarse)')?.matches)
    );
    const handleViewportResize = () => {
      const layoutHeight = window.innerHeight || 0;
      const viewportHeight = Math.min(layoutHeight, vv.height || layoutHeight) || layoutHeight;
      const rotated = Math.abs(window.innerWidth - lastWidth) > 40;
      lastWidth = window.innerWidth;
      if (rotated || baseline === 0) baseline = viewportHeight;
      if (!keyboardOpenRef.current) baseline = Math.max(baseline, viewportHeight);
      const viewportShrunk = baseline - viewportHeight > 120;
      const dismissedByBack = wasViewportShrunk && !viewportShrunk;
      wasViewportShrunk = viewportShrunk;
      const open = dismissedByBack
        ? false
        : shouldHideBottomNav({
          activeElement: document.activeElement,
          viewportShrunk,
          touchOrNarrow: isTouchOrNarrow(),
        });
      apply(open);
      if (dismissedByBack && document.activeElement instanceof HTMLElement) {
        const tag = document.activeElement.tagName?.toUpperCase();
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
          document.activeElement.blur();
        }
      }
      if (!open) baseline = Math.max(baseline, viewportHeight);
    };
    const handleFocusIn = (e) => {
      clearTimeout(blurTimer);
      const open = shouldHideBottomNav({
        activeElement: e.target,
        touchOrNarrow: isTouchOrNarrow(),
      });
      if (open) apply(true);
    };
    const handleFocusOut = () => {
      clearTimeout(blurTimer);
      blurTimer = setTimeout(handleViewportResize, 120);
    };
    handleViewportResize();
    vv.addEventListener('resize', handleViewportResize);
    window.addEventListener('resize', handleViewportResize);
    window.addEventListener('orientationchange', handleViewportResize);
    document.addEventListener('focusin', handleFocusIn);
    document.addEventListener('focusout', handleFocusOut);
    return () => {
      clearTimeout(blurTimer);
      vv.removeEventListener('resize', handleViewportResize);
      window.removeEventListener('resize', handleViewportResize);
      window.removeEventListener('orientationchange', handleViewportResize);
      document.removeEventListener('focusin', handleFocusIn);
      document.removeEventListener('focusout', handleFocusOut);
    };
  }, []);

  // Native iOS/Android bridge: hardware back button, Capacitor Keyboard, deep links.
  useEffect(() => initMobileLifecycle({
    onKeyboardChange: (open) => {
      keyboardOpenRef.current = open;
      setKeyboardOpen(open);
      if (!open && document.activeElement instanceof HTMLElement) {
        const tag = document.activeElement.tagName?.toUpperCase();
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
          document.activeElement.blur();
        }
      }
    },
    onBackButton: ({ canGoBack }) => {
      if (document.querySelector('[role="dialog"]')) {
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        return true;
      }
      if (loginBackHandlerRef.current?.()) {
        return true;
      }
      if (settingsBackHandlerRef.current?.()) {
        return true;
      }
      if (tripIdFromPath(pathnameRef.current) != null) {
        navigate('/scheduled', { replace: true });
        return true;
      }
      if (['/feed', '/scheduled'].includes(pathnameRef.current)) {
        navigate('/', { replace: true });
        return true;
      }
      if (pathnameRef.current !== '/') {
        if (canGoBack) {
          navigate(-1);
        } else {
          navigate('/', { replace: true });
        }
        return true;
      }
      return false;
    },
    onDeepLink: (path) => navigate(path),
  }), [navigate]);

  // Hooks call this immediately after setActiveTrip, when React has not
  // re-rendered with the new trip yet. Trip navigation therefore goes through
  // `/scheduled`; the effect above canonicalizes it to `/trips/:id` once the
  // new activeTrip is available. `handleTabChange` can pass the id directly.
  const setActiveTab = useCallback((tab, tripId = null, options = undefined) => {
    navigate(tabToPath(tab, tripId), options);
  }, [navigate]);

  // Instant keeps the global smooth-scroll rule from animating the jump.
  const scrollToTop = useCallback(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' });
  }, []);

  const clearRoutePrefill = useCallback(() => {
    setRoutePrefill(null);
  }, []);

  const clearViewedTrip = useCallback(() => {
    setViewedTrip(null);
  }, []);

  const handleTripStatusChange = useCallback((tripId, nextStatus) => {
    if (!tripId || !nextStatus) return;
    setActiveTrip((prev) => (prev?.id === tripId && prev.status !== nextStatus ? { ...prev, status: nextStatus } : prev));
    setViewedTrip((prev) => (prev?.id === tripId && prev.status !== nextStatus ? { ...prev, status: nextStatus } : prev));
  }, [setActiveTrip]);

  const {
    isLoggedIn,
    authLoading,
    authError,
    currentUser,
    setCurrentUser,
    orphanedTrip,
    setOrphanedTrip,
    handleLoggedIn,
    handleLogout: logout,
    handleAccountDeleted: rawHandleAccountDeleted,
    retryAuth,
  } = useAuth({ setActiveTrip, clearActiveTrip });

  const {
    matches,
    setMatches,
    isSearching,
    searchCriteria,
    setSearchCriteria,
    myTripId,
    setMyTripId,
    handleSearch,
    handleCancelSearch,
  } = useTripSearch({
    currentUser,
    setCurrentUser,
    setActiveTrip,
    setActiveTab,
    showNotification,
  });

  // Driver SSE is only useful while this user has a driver-side trip. The
  // backend now rejects a ticket when the role is wrong, so do not create a
  // reconnect loop for passengers.
  const hasOrphanDriverTrip = Boolean(
    orphanedTrip
    && (orphanedTrip.is_driver || orphanedTrip.role === 'driver' || orphanedTrip.my_role === 'driver')
  );
  const isDriverMode =
    searchCriteria?.role === 'driver' ||
    activeTrip?.isDriver === true ||
    (activeTrip?.role === 'driver' && activeTrip?.user_id === currentUser?.id) ||
    hasOrphanDriverTrip ||
    hasScheduledDriverTrip;

  const recordInquiryEvent = useCallback((payload) => {
    const senderName = payload?.sender_name || t('matches.passenger');
    const tripId = Number(payload?.trip_id);
    const askerKey = Number(payload?.asker_id ?? payload?.sender_id);
    const textPreview = payload?.text || '';
    showNotification(
      t('inquiry.notif_from', { name: senderName }),
      textPreview,
    );
    if (!Number.isFinite(tripId) || tripId <= 0) return;
    setInquiryUnread((prev) => {
      const prevTrip = prev.byTrip[tripId] || { count: 0, lastAskerId: null, lastSenderName: null, senders: {} };
      const prevSender = Number.isFinite(askerKey)
        ? (prevTrip.senders[askerKey] || { name: senderName, count: 0 })
        : null;
      const nextSenders = Number.isFinite(askerKey)
        ? {
          ...prevTrip.senders,
          [askerKey]: { name: senderName, count: (prevSender?.count || 0) + 1 },
        }
        : prevTrip.senders;
      const nextTrip = {
        count: prevTrip.count + 1,
        lastAskerId: Number.isFinite(askerKey) ? askerKey : prevTrip.lastAskerId,
        lastSenderName: senderName,
        senders: nextSenders,
      };
      const nextByTrip = { ...prev.byTrip, [tripId]: nextTrip };
      const total = Object.values(nextByTrip).reduce((sum, item) => sum + (item?.count || 0), 0);
      return { total, byTrip: nextByTrip };
    });
  }, [showNotification, t]);

  const markInquiryRead = useCallback((tripId, askerId = null) => {
    const tid = Number(tripId);
    if (!Number.isFinite(tid) || tid <= 0) return;
    setInquiryUnread((prev) => {
      const tripEntry = prev.byTrip[tid];
      if (!tripEntry) return prev;
      const nextByTrip = { ...prev.byTrip };
      if (askerId != null) {
        const aid = Number(askerId);
        if (!tripEntry.senders?.[aid]) return prev;
        const nextSenders = { ...tripEntry.senders };
        delete nextSenders[aid];
        const remaining = Object.values(nextSenders);
        if (remaining.length === 0) {
          delete nextByTrip[tid];
        } else {
          const nextCount = remaining.reduce((sum, s) => sum + (s?.count || 0), 0);
          const lastRemaining = remaining[remaining.length - 1];
          nextByTrip[tid] = {
            ...tripEntry,
            count: nextCount,
            lastSenderName: lastRemaining?.name || tripEntry.lastSenderName,
            senders: nextSenders,
          };
        }
      } else {
        delete nextByTrip[tid];
      }
      const total = Object.values(nextByTrip).reduce((sum, item) => sum + (item?.count || 0), 0);
      return { total, byTrip: nextByTrip };
    });
  }, []);

  const {
    incomingRequest,
    pendingRequestCount,
    dismissIncomingRequest,
    decrementPendingRequestCount,
    reopenIncomingRequests,
  } = useIncomingRequests({
    currentUser,
    myTripId,
    activeTrip,
    hasDriverTrip: hasOrphanDriverTrip || hasScheduledDriverTrip,
    isDriver: isDriverMode,
    onInquiryEvent: recordInquiryEvent,
  });

  const displayedTrip = (
    (routeTripId && activeTrip?.id === routeTripId && activeTrip?.hydrated && activeTrip)
    || (routeTripId && viewedTrip?.id === routeTripId && viewedTrip?.hydrated && viewedTrip)
    || null
  );

  const {
    reviewPartner,
    handleConnectPassenger,
    handleAcceptRequest,
    handleDeclineRequest,
    handleFinishTrip,
    handleReviewSubmit,
    handleReviewSkip,
    handleTripCancelled,
    handleResumeOrphan,
    handleDiscardOrphan,
  } = useTripActions({
    activeTrip,
    viewedTrip: displayedTrip,
    clearViewedTrip,
    currentUser,
    incomingRequest,
    orphanedTrip,
    setActiveTrip,
    setActiveTab,
    setCurrentUser,
    setMatches,
    setMyTripId,
    setOrphanedTrip,
    setSearchCriteria,
    setShowReview,
    setUnreadCount,
    dismissIncomingRequest,
    decrementPendingRequestCount,
    showNotification,
  });

  usePassengerAcceptance({
    enabled: Boolean(
      isLoggedIn
      && !activeTrip
      && searchCriteria?.role === 'passenger'
      && myTripId
      && activeTab !== 'matches'
    ),
    currentUserId: currentUser?.id,
    myTripId,
    searchCriteria,
    matches,
    onConnect: handleConnectPassenger,
  });

  // Колбэк из Chat — новое входящее сообщение
  const handleNewChatMessage = useCallback((msg = null) => {
    if (activeTab !== 'trip') {
      setUnreadCount((n) => n + 1);
      if (msg?.senderName) {
        showNotification(
          t('app.unread_chat_from', { name: msg.senderName }),
          msg.text || '',
        );
      }
    }
  }, [activeTab, showNotification, t]);

  // Keep driver SSE alive even when driving only upcoming scheduled trips.
  useEffect(() => {
    if (!isLoggedIn || typeof api.getScheduledTrips !== 'function') {
      setHasScheduledDriverTrip(false);
      return undefined;
    }
    let cancelled = false;
    api.getScheduledTrips()
      .then((rows) => {
        if (cancelled) return;
        const hasDriver = Array.isArray(rows) && rows.some(
          (row) => (row?.role === 'driver' || row?.my_role === 'driver')
            && row?.status !== 'completed'
            && row?.status !== 'cancelled',
        );
        setHasScheduledDriverTrip(hasDriver);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [isLoggedIn, activeTrip?.id, myTripId]);

  const isViewingActiveChat = Boolean(
    isLoggedIn && activeTrip?.id && activeTab === 'trip' && routeTripId === activeTrip?.id
  );

  useEffect(() => {
    if (isViewingActiveChat) setUnreadCount(0);
  }, [isViewingActiveChat]);

  const needsBgChat = Boolean(
    isLoggedIn && activeTrip?.id && !isViewingActiveChat
  );

  // Пока пользователь вне экрана активной поездки, держим лёгкую подписку на её чат,
  // чтобы бейдж непрочитанных и уведомления о сообщениях работали с любой вкладки.
  useEffect(() => {
    const activeId = activeTrip?.id;
    if (!needsBgChat || !activeId || typeof api.subscribeTripMessages !== 'function') {
      return undefined;
    }
    bgChatSeenIdsRef.current = new Set();
    bgChatInitRef.current = false;
    const unsubscribe = api.subscribeTripMessages(activeId, (msgs, meta = {}) => {
      const list = Array.isArray(msgs) ? msgs : [];
      const unseen = [];
      for (const msg of list) {
        if (msg?.id == null || bgChatSeenIdsRef.current.has(msg.id)) continue;
        bgChatSeenIdsRef.current.add(msg.id);
        unseen.push(msg);
      }
      const isInitial = meta.initial === true || (meta.initial === undefined && !bgChatInitRef.current);
      bgChatInitRef.current = true;
      if (isInitial) return;
      const incoming = unseen.filter((msg) => msg.senderId !== currentUser?.id);
      if (incoming.length > 0) {
        const last = incoming[incoming.length - 1];
        setUnreadCount((n) => n + incoming.length);
        if (last?.senderName) {
          showNotificationRef.current(
            tRef.current('app.unread_chat_from', { name: last.senderName }),
            last.text || '',
          );
        }
      }
    });
    return () => {
      unsubscribe?.();
    };
  }, [needsBgChat, activeTrip?.id, currentUser?.id]);

  useEffect(() => {
    if (!isKnownPath(location.pathname)) {
      navigate('/', { replace: true });
    }
  }, [location.pathname, navigate]);

  // SPA route changes should move focus out of the tab bar into the new view.
  useEffect(() => {
    if (isLoggedIn) mainRef.current?.focus({ preventScroll: true });
  }, [location.pathname, isLoggedIn]);

  // Each screen opens at its own top instead of inheriting the previous scroll.
  useEffect(() => {
    scrollToTop();
  }, [location.pathname, scrollToTop]);

  // Preserve the old behavior: a stored active trip wins on a bare `/` load.
  useEffect(() => {
    if (authLoading || initialRouteHandled.current) return;
    initialRouteHandled.current = true;
    if (isLoggedIn && activeTrip && location.pathname === '/') {
      navigate(`/trips/${activeTrip.id}`, { replace: true });
    }
  }, [authLoading, isLoggedIn, activeTrip, location.pathname, navigate]);

  // Keep `/scheduled` accessible even while an active trip exists so users can
  // manage both their live trip and upcoming scheduled trips in one hub.

  // Deep links load only trips where the current user is the driver or an
  // accepted participant; the backend returns 404 for everyone else.
  // The guard is deliberately not "same id": a hand-built UI object can carry
  // the right id but no coordinates, status or payment data, so it must still
  // be replaced by the server model (AUD-024/AUD-025).
  useEffect(() => {
    if (!isLoggedIn || !routeTripId || displayedTrip) return undefined;
    let cancelled = false;
    api.getTrip(routeTripId)
      .then((trip) => {
        if (cancelled || !trip) return;
        const today = localDateStr();
        const isTerminal = ['completed', 'cancelled', 'passenger_cancelled'].includes(trip.status);
        const isLive = !isTerminal && (
          trip.status === 'in_progress'
          || !trip.date
          || trip.date <= today
        );
        if (isTerminal) {
          if (activeTrip?.id === trip.id) clearActiveTrip();
          setViewedTrip({ ...trip, hydrated: true });
        } else if (isLive) {
          setViewedTrip(null);
          setActiveTrip({ ...trip, hydrated: true, storageUserId: currentUser?.id ?? null });
        } else {
          if (activeTrip?.id === trip.id) clearActiveTrip();
          setViewedTrip({ ...trip, hydrated: true });
        }
      })
      .catch((err) => {
        if (!cancelled) {
          const st = Number(err?.status);
          if ((st === 404 || st === 403) && activeTrip?.id === routeTripId) {
            clearActiveTrip();
          }
          showNotification(t('app.trip_unavailable'), t('app.trip_unavailable_desc'), 'error');
          navigate('/', { replace: true });
        }
      });
    return () => { cancelled = true; };
  }, [routeTripId, isLoggedIn, displayedTrip, activeTrip?.id, currentUser?.id, setActiveTrip, clearActiveTrip, showNotification, navigate, t]);

  useEffect(() => {
    if (isLoggedIn) return;
    setViewedTrip(null);
    setUnreadCount(0);
    setInquiryUnread({ total: 0, byTrip: {} });
    setShowReview(false);
    setDrawerOpen(false);
    setRoutePrefill(null);
    setMatches([]);
    setSearchCriteria(null);
    setMyTripId(null);
  }, [isLoggedIn, setMatches, setSearchCriteria, setMyTripId, setShowReview]);

  const handleLogout = async () => {
    await logout();
    setActiveTab('home', null, { replace: true });
  };

  const handleAccountDeleted = () => {
    rawHandleAccountDeleted();
    setActiveTab('home', null, { replace: true });
  };

  useEffect(() => {
    if (!authLoading) {
      void hideSplashScreenSafely();
    }
  }, [authLoading]);

  if (authLoading) {
    return (
      <div role="status" aria-live="polite" style={{ minHeight: '100dvh', background: 'var(--bg-app)', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 16, padding: 24, textAlign: 'center' }}>
        <div style={{ width: 48, height: 48, borderRadius: 13, background: 'var(--primary)', color: 'var(--bg-page)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 23, fontWeight: 800, letterSpacing: -0.5 }}>B</div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem', fontWeight: 600 }}>{t('app.session_init')}</p>
      </div>
    );
  }

  if (authError) {
    return (
      <div role="alert" style={{ minHeight: '100dvh', background: 'var(--bg-app)', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 14, padding: 24, textAlign: 'center' }}>
        <div style={{ width: 52, height: 52, borderRadius: 16, background: 'var(--danger-soft)', color: 'var(--danger)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <WifiOff size={24} />
        </div>
        <h2 style={{ margin: 0, color: 'var(--text-main)', fontSize: '1.2rem', fontWeight: 800 }}>{t('app.server_offline_title')}</h2>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.88rem', maxWidth: 320, lineHeight: 1.5 }}>
          {t('app.server_offline_desc')}
        </p>
        <button
          className="primary-btn"
          style={{ width: 'auto', padding: '11px 28px', marginTop: 8 }}
          onClick={retryAuth}
        >
          {t('app.retry_attempt')}
        </button>
      </div>
    );
  }

  if (!isLoggedIn) {
    return (
      <Login
        onLoggedIn={handleLoggedIn}
        onRegisterBackHandler={(fn) => { loginBackHandlerRef.current = fn; }}
      />
    );
  }

  const handleTabChange = (tab, tripId = null) => {
    void triggerHaptic('light');
    if (tabToPath(tab, tripId) === location.pathname) {
      // Re-tapping the active tab returns that screen to the top.
      scrollToTop();
    } else {
      // Replace history between top-level tabs so Android/browser Back does not replay tabs.
      setActiveTab(tab, tripId, { replace: true });
    }
    if (tab === 'trip' && tripId) setUnreadCount(0); // сброс непрочитанных при открытии чата
  };

  const handleGoBackFromSecondary = () => {
    if (location.key && location.key !== 'default') {
      navigate(-1);
      return;
    }
    navigate(lastPrimaryPathRef.current || '/', { replace: true });
  };

  const handlePrefillToDashboard = (preset = {}) => {
    setRoutePrefill({ ...preset, key: `${Date.now()}-${Math.random()}` });
    setActiveTab('home');
  };

  const hasPendingDriverModal = Boolean(pendingRequestCount > 0 && !incomingRequest);
  const hasSearchSession = Boolean(!activeTrip && (searchCriteria || isSearching || matches.length > 0));
  const hasActiveSearch = Boolean(
    hasPendingDriverModal || hasSearchSession || inquiryUnread.total > 0
  );

  const handleOpenActiveSearchPill = () => {
    if (hasPendingDriverModal) {
      void reopenIncomingRequests();
      return;
    }
    if (activeTrip?.id && inquiryUnread.total > 0 && !hasSearchSession) {
      setActiveTab('trip', activeTrip.id);
      return;
    }
    setActiveTab('matches');
  };

  const renderScreen = () => {
    switch (activeTab) {
      case 'home':
        return (
          <Dashboard
            onSearch={handleSearch}
            currentUser={currentUser}
            onShowSettings={() => setActiveTab('settings')}
            routePrefill={routePrefill}
            onPrefillConsumed={clearRoutePrefill}
            hasActiveSearch={hasActiveSearch}
            activeSearchCount={matches.length}
            pendingSearchAlerts={pendingRequestCount > 0 ? pendingRequestCount : inquiryUnread.total}
            onOpenMatches={handleOpenActiveSearchPill}
          />
        );
      case 'feed':
        return (
          <Feed
            standalone
            currentUserId={currentUser?.id ?? null}
            onUseRoute={handlePrefillToDashboard}
            onAddTrip={handlePrefillToDashboard}
          />
        );
      case 'matches':
        return (
          <Matches
            matches={matches}
            setMatches={setMatches}
            onConnect={handleConnectPassenger}
            onCancel={handleCancelSearch}
            isLoading={isSearching}
            searchCriteria={searchCriteria}
            currentUser={currentUser}
            myTripId={myTripId}
            activeTrip={activeTrip}
            inquiryUnread={inquiryUnread}
            onMarkInquiryRead={markInquiryRead}
            onInquiryEvent={recordInquiryEvent}
            onGoToActiveTrip={() => setActiveTab('trip', activeTrip?.id)}
            onSaveAndWait={() => setActiveTab('trip')}
            onOpenFeed={() => setActiveTab('feed')}
          />
        );
      case 'trip':
        // Deep link is loading, or points at a different trip than the stored one.
        if (routeTripId && displayedTrip?.id !== routeTripId) {
          return (
            <div role="status" aria-live="polite" style={{ minHeight: '50vh', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-muted)', fontSize: '0.9rem', fontWeight: 600 }}>
              {t('app.loading_trip')}
            </div>
          );
        }
        // Детальная комната конкретной поездки `/trips/:id`
        if (routeTripId && displayedTrip) {
          return (
            <Trip
              key={displayedTrip.id}
              trip={displayedTrip}
              currentUser={currentUser}
              onBack={() => setActiveTab('trip', null, { replace: true })}
              onNewMessage={handleNewChatMessage}
              inquiryUnread={inquiryUnread}
              onMarkInquiryRead={markInquiryRead}
              onPanic={async () => {
                // Отправляем реальный тревожный сигнал в Telegram поддержки по текущей открытой поездке
                try {
                  const result = await api.sendPanic(displayedTrip?.id);
                  const outcome = resolvePanicOutcome(result, null, t);
                  if (outcome.ok) {
                    showNotification(outcome.title, outcome.message);
                  } else {
                    showNotification(outcome.title, outcome.message, 'error');
                  }
                  return { ok: outcome.ok, message: outcome.message };
                } catch (err) {
                  const outcome = resolvePanicOutcome(null, err, t);
                  showNotification(outcome.title, outcome.message, 'error');
                  return { ok: outcome.ok, message: outcome.message };
                }
              }}
              onFinish={handleFinishTrip}
              onCancelled={handleTripCancelled}
              onStatusChange={handleTripStatusChange}
            />
          );
        }
        // Объединённый хаб "Мои поездки": Активная сейчас (LIVE) + Запланированные
        return (
          <ScheduledTrips
            currentUser={currentUser}
            activeTrip={activeTrip}
            onCancel={() => setActiveTab('home')}
            onAddTrip={handlePrefillToDashboard}
            onActiveTripCleared={clearActiveTrip}
            onOpenActiveTrip={(liveTrip) => {
              // The server stays the source of truth: /trips/:id re-reads it.
              setUnreadCount(0);
              navigate(`/trips/${liveTrip.id}`);
            }}
            onOpenTrip={(scheduledTrip) => {
              // Open by id only. A hand-built stub has no coordinates, status
              // or payment details and used to skip server hydration, which
              // broke the trip screen and the passenger map (AUD-024/025).
              setUnreadCount(0);
              navigate(`/trips/${scheduledTrip.trip_id}`);
            }}
          />
        );
      case 'profile':
        return (
          <Profile
            currentUser={currentUser}
            onBack={handleGoBackFromSecondary}
            onUpdate={setCurrentUser}
            onShowSettings={() => setActiveTab('settings')}
            onShowHistory={() => setActiveTab('history')}
          />
        );
      case 'settings':
        return (
          <Settings
            currentUser={currentUser}
            onBack={handleGoBackFromSecondary}
            onUpdate={(updatedUser) => setCurrentUser(updatedUser)}
            onAccountDeleted={handleAccountDeleted}
            onRegisterBackHandler={(fn) => { settingsBackHandlerRef.current = fn; }}
          />
        );
      case 'history':
        return (
          <TripHistory
            currentUser={currentUser}
            onBack={handleGoBackFromSecondary}
          />
        );
      default:
        return <Dashboard onSearch={handleSearch} currentUser={currentUser} onShowSettings={() => setActiveTab('settings')} routePrefill={routePrefill} />;
    }
  };

  const renderScreenWithSuspense = () => (
    <Suspense
      fallback={(
        <div role="status" aria-live="polite" style={{ minHeight: '40vh', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-muted)', fontSize: '0.9rem', fontWeight: 600 }}>
          {t('loading')}
        </div>
      )}
    >
      {renderScreen()}
    </Suspense>
  );

  const hideHeader = activeTab === 'profile' || activeTab === 'settings' || activeTab === 'history';
  const hideBottomNav = hideHeader;
  const hideMobileBottomNav = hideHeader || Boolean(routeTripId);
  const isSearchTabActive = activeTab === 'home' || activeTab === 'matches';
  const isIncomingSearchAlert = pendingRequestCount > 0 || inquiryUnread.total > 0;
  const searchTabBadge = pendingRequestCount > 0
    ? pendingRequestCount
    : inquiryUnread.total > 0
      ? inquiryUnread.total
      : matches.length;
  const headerUserName = currentUser?.name?.split(' ')[0] || t('nav.profile');

  return (
    <div className={`app-container${hideHeader ? ' no-header' : ''}${hideMobileBottomNav && !hideHeader ? ' no-bottom-nav' : ''}${keyboardOpen ? ' keyboard-open' : ''}${isNativeApp() ? ' native-app' : ''}`}>
      <a className="skip-link" href="#main-content">{t('app.skip_to_content')}</a>
      <PushNotification
        show={notification.show}
        title={notification.title}
        message={notification.message}
        variant={notification.variant}
        onClose={closeNotification}
      />
      <OfflineIndicator />

      {showReview && (
        <ReviewModal
          key={reviewPartner?.id ?? 'review'}
          partner={reviewPartner}
          onSubmit={handleReviewSubmit}
          onSkip={handleReviewSkip}
        />
      )}

      <header className="header" style={{ display: (activeTab === 'profile' || activeTab === 'settings' || activeTab === 'history') ? 'none' : 'block' }}>
        <div className="header-inner">
          <button type="button" className="header-brand" onClick={() => handleTabChange('home')}>
            <span className="header-brand-mark" aria-hidden="true">B</span>
            <span className="header-brand-text">
              <span className="header-brand-title">BIRGE</span>
              <span className="header-brand-subtitle">{t('app.brand_subtitle')}</span>
            </span>
            <span className="sr-only">{t('app.brand_home_sr')}</span>
          </button>
          {isDesktop && !hideBottomNav && (
            <nav className="desktop-nav" aria-label={t('app.main_nav')}>
              <button
                type="button"
                className={`desktop-nav-item ${isSearchTabActive ? 'active' : ''}`}
                onClick={() => handleTabChange('home')}
                aria-current={isSearchTabActive ? 'page' : undefined}
                aria-label={`${t('nav.find')}${pendingRequestCount > 0 ? t('app.new_requests_aria', { count: pendingRequestCount }) : ''}`}
              >
                <Home size={16} aria-hidden="true" />
                <span>{t('nav.find')}</span>
                {searchTabBadge > 0 && (
                  <span className={`desktop-nav-badge ${isIncomingSearchAlert ? 'incoming-badge' : ''}`} aria-hidden="true">
                    {searchTabBadge}
                  </span>
                )}
              </button>
              <button
                type="button"
                className={`desktop-nav-item ${activeTab === 'feed' ? 'active' : ''}`}
                onClick={() => handleTabChange('feed')}
                aria-current={activeTab === 'feed' ? 'page' : undefined}
                aria-label={t('nav.feed')}
              >
                <Compass size={16} aria-hidden="true" />
                <span>{t('nav.feed')}</span>
              </button>
              <button
                type="button"
                className={`desktop-nav-item ${activeTab === 'trip' ? 'active' : ''}`}
                onClick={() => handleTabChange('trip')}
                aria-current={activeTab === 'trip' ? 'page' : undefined}
                aria-label={`${t('nav.trips_short')}${unreadCount > 0 ? t('app.unread_aria', { count: unreadCount }) : ''}`}
              >
                <Calendar size={16} aria-hidden="true" />
                <span>{t('nav.trips_short')}</span>
                {unreadCount > 0 && <span className="desktop-nav-badge" aria-hidden="true">{unreadCount}</span>}
                {activeTrip && unreadCount === 0 && <span className="desktop-nav-dot" aria-hidden="true" />}
              </button>
            </nav>
          )}
          <div className="header-actions">
            <button
              type="button"
              className="theme-toggle-btn"
              onClick={toggleTheme}
              title={theme === 'dark' ? t('app.theme_to_light') : t('app.theme_to_dark')}
              aria-label={t('app.theme_toggle_aria')}
              aria-pressed={theme === 'dark'}
            >
              {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
            </button>
            <button
              ref={profileTriggerRef}
              type="button"
              className="header-user-badge header-drawer-trigger"
              onClick={() => {
                void triggerHaptic('light');
                setDrawerOpen(true);
              }}
              aria-haspopup="dialog"
              aria-expanded={drawerOpen}
              aria-label={`${headerUserName} — ${t('drawer.open_aria')}`}
              title={t('drawer.open_aria')}
            >
              <span className="status-indicator-dot" aria-hidden="true" />
              <span className="header-user-name">{headerUserName}</span>
              <Menu size={15} className="header-drawer-menu-icon" aria-hidden="true" />
            </button>
          </div>
        </div>
      </header>

      <ProfileDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        currentUser={currentUser}
        theme={theme}
        onToggleTheme={toggleTheme}
        onOpenProfile={() => setActiveTab('profile')}
        onOpenHistory={() => setActiveTab('history')}
        onOpenSettings={() => setActiveTab('settings')}
        onLogout={handleLogout}
        returnFocusRef={profileTriggerRef}
      />

      <main className="main-content" id="main-content" ref={mainRef} tabIndex={-1} aria-label={t('app.main_content')}>
        <h1 className="sr-only">{t('app.sr_title')}</h1>
        {activeTrip && activeTab !== 'trip' && !hideHeader && (
          <button
            type="button"
            className="live-trip-strip"
            onClick={() => handleTabChange('trip', activeTrip.id)}
          >
            <span className="live-trip-strip-dot" aria-hidden="true" />
            <span className="live-trip-strip-text">
              <strong>{t('app.live_trip_bar_label')}:</strong>{' '}
              {(activeTrip.origin || activeTrip.from || '')} → {(activeTrip.destination || activeTrip.to || '')}
            </span>
            <span className="live-trip-strip-cta">
              <span>{t('app.live_trip_bar_open')}</span>
              <ChevronRight size={14} aria-hidden="true" />
            </span>
          </button>
        )}
        {orphanedTrip && activeTab === 'home' && (
          <ResumeTripBanner
            trip={orphanedTrip}
            onResume={handleResumeOrphan}
            onDiscard={handleDiscardOrphan}
          />
        )}
        <ErrorBoundary key={activeTab}>
          {renderScreenWithSuspense()}
        </ErrorBoundary>
      </main>

      <InstallPWA />

      {!isDesktop && !hideMobileBottomNav && (
        <nav className="bottom-nav" aria-label={t('app.main_nav')}>
          <button
            type="button"
            className={`nav-item ${isSearchTabActive ? 'active' : ''}`}
            onClick={() => handleTabChange('home')}
            aria-current={isSearchTabActive ? 'page' : undefined}
            aria-label={`${t('nav.find')}${pendingRequestCount > 0 ? t('app.new_requests_aria', { count: pendingRequestCount }) : ''}`}
          >
            <Home size={22} aria-hidden="true" />
            {searchTabBadge > 0 && (
              <span
                className={`badge ${isIncomingSearchAlert ? 'incoming-badge' : ''}`}
                aria-hidden="true"
              >
                {searchTabBadge}
              </span>
            )}
            <span>{t('nav.find')}</span>
          </button>
          <button
            type="button"
            className={`nav-item ${activeTab === 'feed' ? 'active' : ''}`}
            onClick={() => handleTabChange('feed')}
            aria-current={activeTab === 'feed' ? 'page' : undefined}
            aria-label={t('nav.feed')}
          >
            <Compass size={22} aria-hidden="true" />
            <span>{t('nav.feed')}</span>
          </button>
          <button
            type="button"
            className={`nav-item ${activeTab === 'trip' ? 'active' : ''}`}
            onClick={() => handleTabChange('trip')}
            aria-current={activeTab === 'trip' ? 'page' : undefined}
            aria-label={`${t('nav.trips_short')}${unreadCount > 0 ? t('app.unread_aria', { count: unreadCount }) : ''}`}
          >
            <Calendar size={22} aria-hidden="true" />
            {unreadCount > 0 && <span className="badge" aria-hidden="true">{unreadCount}</span>}
            {activeTrip && unreadCount === 0 && <span className="badge dot" aria-hidden="true" />}
            <span>{t('nav.trips_short')}</span>
          </button>
        </nav>
      )}

      {/* Модал входящего запроса для водителя */}
      {incomingRequest && (
        <TripRequestModal
          request={incomingRequest}
          onAccept={handleAcceptRequest}
          onDecline={handleDeclineRequest}
          onDismiss={dismissIncomingRequest}
          onTimeout={incomingRequest.date && incomingRequest.date > localDateStr() ? dismissIncomingRequest : undefined}
        />
      )}
    </div>
  );
}

export default App;
