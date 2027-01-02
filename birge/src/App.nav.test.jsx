import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import './i18n';
import App from './App';

let mockActiveTrip = null;
let mockSearchState = {
  matches: [],
  isSearching: false,
  searchCriteria: null,
  myTripId: null,
};
let mockIncomingState = {
  incomingRequest: null,
  pendingRequestCount: 0,
};

vi.mock('./hooks/useAuth', () => ({
  default: () => ({
    isLoggedIn: true,
    authLoading: false,
    authError: null,
    currentUser: { id: 1, name: 'Азамат', phone: '+996555000001' },
    setCurrentUser: vi.fn(),
    orphanedTrip: null,
    setOrphanedTrip: vi.fn(),
    handleLoggedIn: vi.fn(),
    handleLogout: vi.fn(),
    handleAccountDeleted: vi.fn(),
    retryAuth: vi.fn(),
  }),
}));

vi.mock('./hooks/useActiveTrip', () => ({
  default: () => ({
    activeTrip: mockActiveTrip,
    setActiveTrip: vi.fn(),
    clearActiveTrip: vi.fn(),
  }),
}));

vi.mock('./hooks/useIncomingRequests', () => ({
  default: () => ({
    ...mockIncomingState,
    dismissIncomingRequest: vi.fn(),
    decrementPendingRequestCount: vi.fn(),
  }),
}));

vi.mock('./hooks/useTripSearch', () => ({
  default: () => ({
    ...mockSearchState,
    setMatches: vi.fn(),
    setSearchCriteria: vi.fn(),
    setMyTripId: vi.fn(),
    handleSearch: vi.fn(),
    handleCancelSearch: vi.fn(),
  }),
}));

vi.mock('./hooks/useTripActions', () => ({
  default: () => ({
    reviewPartner: null,
    handleConnectPassenger: vi.fn(),
    handleAcceptRequest: vi.fn(),
    handleDeclineRequest: vi.fn(),
    handleFinishTrip: vi.fn(),
    handleReviewSubmit: vi.fn(),
    handleReviewSkip: vi.fn(),
    handleTripCancelled: vi.fn(),
    handleResumeOrphan: vi.fn(),
    handleDiscardOrphan: vi.fn(),
  }),
}));

vi.mock('./utils/mobileLifecycle', () => ({
  hideSplashScreenSafely: vi.fn().mockResolvedValue(undefined),
  initMobileLifecycle: vi.fn(() => () => {}),
}));

vi.mock('./utils/api', () => ({
  api: {
    getTrip: vi.fn().mockResolvedValue(null),
    subscribeTripMessages: undefined,
    getTripInquiries: vi.fn().mockResolvedValue({
      trip_id: 42,
      is_owner: false,
      threads: [
        {
          asker_id: 99,
          messages: [
            { id: 2, trip_id: 42, asker_id: 99, sender_id: 7, sender_name: 'Водитель', text: 'Да, свободно' },
          ],
        },
      ],
    }),
  },
}));

vi.mock('./components/InstallPWA', () => ({
  default: () => null,
}));

vi.mock('./components/OfflineIndicator', () => ({
  default: () => null,
}));

vi.mock('./screens/Dashboard', () => ({
  default: ({ hasActiveSearch, onOpenMatches }) => (
    <div>
      <h2>Dashboard</h2>
      {hasActiveSearch && (
        <button type="button" onClick={onOpenMatches}>Вернуться к подбору</button>
      )}
    </div>
  ),
}));

vi.mock('./screens/dashboard/Feed', () => ({
  default: () => <h2>Лента поездок</h2>,
}));

vi.mock('./screens/Matches', async () => {
  const ReactModule = await import('react');
  const { default: TripInquiryModal } = await import('./components/TripInquiryModal');
  function MatchesMock({ inquiryUnread = null, onInquiryEvent = null, onMarkInquiryRead = null }) {
    const [open, setOpen] = ReactModule.useState(false);
    const trip = { id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ', time: '09:00' };
    const unreadByAsker = inquiryUnread?.byTrip?.[42]?.senders || null;
    return (
      <div>
        <h2>Попутчики</h2>
        <span data-testid="inquiry-unread-total">{inquiryUnread?.total ?? 0}</span>
        <button
          type="button"
          onClick={() => onInquiryEvent?.({
            trip_id: 42,
            asker_id: 99,
            sender_id: 7,
            sender_name: 'Водитель',
            text: 'Да, свободно',
          })}
        >
          inquiry-event
        </button>
        <button type="button" onClick={() => setOpen(true)}>open-inquiry</button>
        {open && (
          <TripInquiryModal
            trip={trip}
            currentUserId={99}
            unreadByAsker={unreadByAsker}
            onMarkRead={onMarkInquiryRead}
            onClose={() => setOpen(false)}
          />
        )}
      </div>
    );
  }
  return { default: MatchesMock };
});

vi.mock('./screens/ScheduledTrips', () => ({
  default: () => <h2>Мои поездки</h2>,
}));

vi.mock('./screens/Profile', () => ({
  default: () => <h2>Профиль</h2>,
}));

vi.mock('./screens/Settings', () => ({
  default: () => <h2>Настройки</h2>,
}));

vi.mock('./screens/TripHistory', () => ({
  default: () => <h2>История поездок</h2>,
}));

describe('App 3-tab bottom navigation shell', () => {
  beforeEach(() => {
    window.scrollTo = vi.fn();
    window.matchMedia = vi.fn().mockImplementation((query) => ({
      matches: false,
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    mockActiveTrip = null;
    mockSearchState = {
      matches: [],
      isSearching: false,
      searchCriteria: null,
      myTripId: null,
    };
    mockIncomingState = {
      incomingRequest: null,
      pendingRequestCount: 0,
    };
  });

  test('renders exactly 3 primary tabs (Главная, Лента, Мои) and highlights Главная on /matches', async () => {
    render(
      <MemoryRouter initialEntries={['/matches']}>
        <App />
      </MemoryRouter>,
    );

    const nav = screen.getByRole('navigation', { name: 'Основная навигация' });
    const navButtons = nav.querySelectorAll('button.nav-item');
    expect(navButtons).toHaveLength(3);
    expect(screen.getByRole('button', { name: /^Главная/ })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('button', { name: 'Лента' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Мои/ })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: 'Попутчики' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Лента' }));
    expect(await screen.findByRole('heading', { name: 'Лента поездок' })).toBeInTheDocument();
  });

  test('hides bottom navigation on secondary screens (/profile, /settings, /history)', async () => {
    render(
      <MemoryRouter initialEntries={['/profile']}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByRole('heading', { name: 'Профиль' })).toBeInTheDocument();
    expect(screen.queryByRole('navigation', { name: 'Основная навигация' })).not.toBeInTheDocument();
  });

  test('keeps bottom navigation visible on /scheduled (Мои поездки)', async () => {
    render(
      <MemoryRouter initialEntries={['/scheduled']}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByRole('navigation', { name: 'Основная навигация' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Главная/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Лента' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Мои/ })).toHaveAttribute('aria-current', 'page');
  });

  test('shows live-trip quick-return strip outside Trip tab and suppresses conflicting search pill', async () => {
    mockActiveTrip = {
      id: 77,
      origin: 'мкр. Асанбай',
      destination: 'ЦУМ',
      status: 'active',
    };

    render(
      <MemoryRouter initialEntries={['/feed']}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByRole('heading', { name: 'Лента поездок' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Активная поездка/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Главная/ }));
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Вернуться к подбору' })).not.toBeInTheDocument();
  });

  test('clears guest inquiry unread after a requester SSE event and opening the modal', async () => {
    render(
      <MemoryRouter initialEntries={['/matches']}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByRole('heading', { name: 'Попутчики' })).toBeInTheDocument();
    expect(screen.getByTestId('inquiry-unread-total')).toHaveTextContent('0');

    fireEvent.click(screen.getByRole('button', { name: 'inquiry-event' }));
    await waitFor(() => {
      expect(screen.getByTestId('inquiry-unread-total')).toHaveTextContent('1');
    });

    fireEvent.click(screen.getByRole('button', { name: 'open-inquiry' }));
    expect(await screen.findByText('Да, свободно')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByTestId('inquiry-unread-total')).toHaveTextContent('0');
    });
  });

  test('shows active-search pill on Dashboard when searching without active trip', async () => {
    mockSearchState = {
      matches: [{ id: 10 }],
      isSearching: false,
      searchCriteria: { role: 'passenger', from: 'А', to: 'Б' },
      myTripId: 5,
    };

    render(
      <MemoryRouter initialEntries={['/']}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Вернуться к подбору' })).toBeInTheDocument();
  });
});
