import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import Trip from './Trip';
import { api } from '../utils/api';

vi.mock('../utils/api', () => ({
  api: {
    getTripPassengers: vi.fn(),
    getPickupPlan: vi.fn(),
    getTripLocations: vi.fn(),
    updateTripLocation: vi.fn(),
    clearTripLocation: vi.fn(),
    getTripPayment: vi.fn(),
    getTrip: vi.fn(),
    getMessages: vi.fn(),
    sendChatMessage: vi.fn(),
  },
}));

vi.mock('../components/RealMap', () => ({
  default: ({ from, to, pickupStops, selectedPassengerId, showLegend }) => (
    <div data-testid="mock-real-map" data-show-legend={String(showLegend)}>
      {from} -&gt; {to} ({pickupStops?.length || 0} stops{selectedPassengerId != null ? `, selected:${selectedPassengerId}` : ''})
    </div>
  ),
}));

vi.mock('../components/Chat', () => ({
  default: ({ tripId, draftText }) => (
    <div data-testid="mock-chat" data-draft={draftText || ''}>Chat #{tripId}</div>
  ),
}));

describe('Trip screen unified cards, tabs, map, and controls', () => {
  const driverTrip = {
    id: 101,
    role: 'driver',
    user_id: 1,
    origin: 'мкр. Асанбай',
    destination: 'ЦУМ (Центр)',
    origin_lat: 42.824,
    origin_lng: 74.6305,
    dest_lat: 42.8757,
    dest_lng: 74.6131,
    time: '08:30',
    seats: 3,
    isDriver: true,
    companions: [{ id: 2, name: 'Алия', status: 'accepted' }],
  };

  const currentUser = { id: 1, name: 'Бакыт' };

  beforeEach(() => {
    vi.clearAllMocks();
    api.getTripPassengers.mockResolvedValue({
      passengers: [{ id: 2, name: 'Алия', phone: '+996555220001', seats: 1 }],
      seats: 3,
    });
    api.getPickupPlan.mockResolvedValue({
      mode: 'single_meeting_point',
      summary: '1 точка сбора для 1 попутчика',
      stops: [
        {
          index: 1,
          lat: 42.8248,
          lng: 74.6301,
          label: 'мкр. Асанбай',
          spread_m: 80,
          passengers: [{ user_id: 2, name: 'Алия', walk_distance_m: 120, on_route: true, dropoff_delta_m: 100 }],
        },
      ],
    });
    api.getTripLocations.mockResolvedValue({ locations: [] });
    api.updateTripLocation.mockResolvedValue({ locations: [] });
    api.clearTripLocation.mockResolvedValue({ cleared: true });
    api.getTrip.mockResolvedValue({ id: 101, status: 'matched' });
    api.getTripPayment.mockResolvedValue(null);
  });

  test('renders unified passenger+route card, honest waiting status, legend-free map, and tab switch with @mention', async () => {
    const watchPosition = vi.fn(() => 77);
    const clearWatch = vi.fn();
    Object.defineProperty(globalThis.navigator, 'geolocation', {
      configurable: true,
      value: { watchPosition, clearWatch },
    });

    render(
      <Trip
        trip={driverTrip}
        currentUser={currentUser}
        onPanic={vi.fn()}
        onFinish={vi.fn()}
        onCancelled={vi.fn()}
        onNewMessage={vi.fn()}
      />,
    );

    expect(screen.getByRole('heading', { name: /мкр\. Асанбай.*ЦУМ/ })).toBeInTheDocument();
    expect(screen.getByText('Ожидает старта')).toBeInTheDocument();

    // Map is visible on Trip tab with showLegend=false and can be collapsed.
    const mapEl = await screen.findByTestId('mock-real-map');
    expect(mapEl).toHaveAttribute('data-show-legend', 'false');
    expect(mapEl).toHaveTextContent('мкр. Асанбай -> ЦУМ (Центр) (1 stops)');

    // Unified passenger card merges identity + stop #1 + route + walk distance.
    expect(await screen.findByText('#1 мкр. Асанбай')).toBeInTheDocument();
    expect(screen.getByText(/~120 м/)).toBeInTheDocument();
    expect(screen.getByText('на маршруте')).toBeInTheDocument();

    // Primary CTA switches to Start Trip once passengers load.
    expect(await screen.findByRole('button', { name: 'Начать поездку' })).toBeInTheDocument();

    // Live-location toggle works in quick row.
    const liveBtn = screen.getByRole('button', { name: 'Геопозиция' });
    fireEvent.click(liveBtn);
    await waitFor(() => expect(watchPosition).toHaveBeenCalledTimes(1));
    expect(screen.getByRole('button', { name: 'Гео: вкл.' })).toHaveAttribute('aria-pressed', 'true');

    // Quick message button on passenger card opens Chat tab with @mention draft.
    fireEvent.click(screen.getByRole('button', { name: 'Написать Алия' }));
    expect(screen.getByRole('tab', { name: /Чат/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('mock-chat')).toHaveAttribute('data-draft', '@Алия ');

    // Collapse map from Trip tab.
    fireEvent.click(screen.getByRole('tab', { name: 'Поездка' }));
    fireEvent.click(screen.getByRole('button', { name: 'Свернуть карту' }));
    expect(screen.queryByTestId('mock-real-map')).not.toBeInTheDocument();
  });

  test('moves cancel into overflow menu with confirmation dialog and keeps safety button 1-tap', async () => {
    const onCancelled = vi.fn();
    api.updateTripStatus = vi.fn().mockResolvedValue({ status: 'cancelled' });

    render(
      <Trip
        trip={driverTrip}
        currentUser={currentUser}
        onPanic={vi.fn()}
        onFinish={vi.fn()}
        onCancelled={onCancelled}
        onNewMessage={vi.fn()}
      />,
    );

    expect(screen.getByRole('button', { name: 'Отправить сигнал тревоги' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Отменить поездку' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Меню поездки' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Отменить поездку' }));

    const dialog = await screen.findByRole('dialog', { name: 'Отменить поездку?' });
    expect(dialog).toHaveTextContent(/30 минут/);
    fireEvent.click(screen.getByRole('button', { name: 'Да, отменить' }));
    await waitFor(() => expect(api.updateTripStatus).toHaveBeenCalledWith(101, 'cancelled'));
    await waitFor(() => expect(onCancelled).toHaveBeenCalledTimes(1));
  });

  test('shows the inquiry item in chat header to the owner of a passenger trip', async () => {
    render(
      <Trip
        trip={{
          ...driverTrip,
          role: 'passenger',
          user_id: 5,
          isDriver: false,
          user: { id: 5, name: 'Айгерим' },
          companions: [],
        }}
        currentUser={{ id: 5, name: 'Айгерим' }}
        onPanic={vi.fn()}
        onFinish={vi.fn()}
        onCancelled={vi.fn()}
        onNewMessage={vi.fn()}
      />,
    );

    expect(await screen.findByRole('button', { name: 'Вопросы по объявлению' })).toBeInTheDocument();
    expect(api.getTripPayment).not.toHaveBeenCalled();
    expect(screen.queryByText('Разделить расходы')).not.toBeInTheDocument();
  });

  test('hides payment card cleanly when getTripPayment returns 403', async () => {
    const forbidden = Object.assign(new Error('Access denied to payment details'), { status: 403 });
    api.getTripPayment.mockRejectedValueOnce(forbidden);

    render(
      <Trip
        trip={{
          ...driverTrip,
          user_id: 9,
          isDriver: false,
          user: { id: 9, name: 'Азамат', trust_rating: 4.9, is_verified: true },
        }}
        currentUser={{ id: 2, name: 'Алия' }}
        onPanic={vi.fn()}
        onFinish={vi.fn()}
        onCancelled={vi.fn()}
        onNewMessage={vi.fn()}
      />,
    );

    await waitFor(() => expect(api.getTripPayment).toHaveBeenCalled());
    await waitFor(() => {
      expect(screen.queryByText('Разделить расходы')).not.toBeInTheDocument();
      expect(screen.queryByText('Access denied to payment details')).not.toBeInTheDocument();
    });
  });

  test('renders generic payment details for passenger and copies them without redundant chat button', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(globalThis.navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    });

    api.getTripPayment.mockResolvedValue({
      driver_id: 9,
      driver_name: 'Азамат',
      payment_bank: 'Bakai',
      payment_details: '+996 555 123 456',
    });

    const passengerViewTrip = {
      ...driverTrip,
      user_id: 9,
      isDriver: false,
      price_per_seat: 150,
      user: { id: 9, name: 'Азамат', trust_rating: 4.9, is_verified: true },
    };

    render(
      <Trip
        trip={passengerViewTrip}
        currentUser={{ id: 2, name: 'Алия' }}
        onPanic={vi.fn()}
        onFinish={vi.fn()}
        onCancelled={vi.fn()}
        onNewMessage={vi.fn()}
      />,
    );

    expect(screen.queryByRole('button', { name: 'Написать водителю' })).not.toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Чат/ })).toBeInTheDocument();
    expect(await screen.findByText('Банк: Bakai')).toBeInTheDocument();
    expect(screen.getByText('+996 555 123 456')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Скопировать реквизиты' }));
    expect(writeText).toHaveBeenCalledWith('+996 555 123 456');
    expect(await screen.findByText('Реквизиты скопированы')).toBeInTheDocument();
  });

  test('does not claim success when clipboard access fails', async () => {
    Object.defineProperty(globalThis.navigator, 'clipboard', {
      configurable: true,
      value: { writeText: vi.fn().mockRejectedValue(new Error('denied')) },
    });

    api.getTripPayment.mockResolvedValue({
      driver_id: 9,
      driver_name: 'Азамат',
      payment_bank: 'Bakai',
      payment_details: '+996 555 123 456',
    });

    render(
      <Trip
        trip={{ ...driverTrip, user_id: 9, isDriver: false, user: { id: 9, name: 'Азамат' } }}
        currentUser={{ id: 2, name: 'Алия' }}
        onPanic={vi.fn()}
        onFinish={vi.fn()}
        onCancelled={vi.fn()}
        onNewMessage={vi.fn()}
      />,
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Скопировать реквизиты' }));
    expect(await screen.findByText('Не удалось скопировать реквизиты')).toBeInTheDocument();
    expect(screen.queryByText('Реквизиты скопированы')).not.toBeInTheDocument();
  });

  test('hides copy button and shows fallback text when payment details are missing', async () => {
    api.getTripPayment.mockResolvedValue({
      driver_id: 9,
      driver_name: 'Азамат',
      payment_bank: 'MBank',
      payment_details: null,
    });

    render(
      <Trip
        trip={{
          ...driverTrip,
          user_id: 9,
          isDriver: false,
          price_per_seat: 150,
          user: { id: 9, name: 'Азамат', trust_rating: 4.9, is_verified: true },
        }}
        currentUser={{ id: 2, name: 'Алия' }}
        onPanic={vi.fn()}
        onFinish={vi.fn()}
        onCancelled={vi.fn()}
        onNewMessage={vi.fn()}
      />,
    );

    expect(await screen.findByText('Банк: MBank')).toBeInTheDocument();
    expect(await screen.findByText(/Водитель не указал реквизиты/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Скопировать реквизиты' })).not.toBeInTheDocument();
  });

  test('renders single deduplicated passenger pickup card and selects stop on map', async () => {
    api.getPickupPlan.mockResolvedValue({
      mode: 'ordered_stops',
      driver_origin: 'Национальный госпиталь',
      driver_destination: 'Парк Панфилова',
      driver_origin_lat: 42.8748,
      driver_origin_lng: 74.5936,
      driver_dest_lat: 42.8768,
      driver_dest_lng: 74.6156,
      summary: 'Точек посадки по маршруту: 2.',
      stops: [
        {
          index: 1,
          lat: 42.8748,
          lng: 74.5936,
          label: 'Национальный госпиталь',
          spread_m: 0,
          passengers: [
            {
              user_id: 2,
              name: 'Алия',
              walk_distance_m: 90,
              on_route: false,
              dropoff_delta_m: 400,
              dropoff_label: 'Парк Панфилова',
              dropoff_walk_m: 400,
            },
          ],
        },
        {
          index: 2,
          lat: 42.8758,
          lng: 74.6046,
          label: 'Бульвар Эркиндик',
          spread_m: 0,
          passengers: [
            {
              user_id: 3,
              name: 'Тимур',
              walk_distance_m: 650,
              on_route: false,
              dropoff_delta_m: 120,
              dropoff_label: 'Парк Панфилова',
              dropoff_walk_m: 30,
            },
          ],
        },
      ],
    });

    render(
      <Trip
        trip={{
          ...driverTrip,
          user_id: 9,
          isDriver: false,
          origin: 'ул. Киевская, 180',
          destination: 'пр. Чуй, 160',
          user: { id: 9, name: 'Азамат', trust_rating: 4.9, is_verified: true },
        }}
        currentUser={{ id: 2, name: 'Алия' }}
        onPanic={vi.fn()}
        onFinish={vi.fn()}
        onCancelled={vi.fn()}
        onNewMessage={vi.fn()}
      />,
    );

    // Single personal stop card (no duplicate "Ваш план посадки и высадки" header + #1 row).
    const myCard = await screen.findByRole('button', { name: /#1.*Национальный госпиталь/ });
    expect(screen.getAllByText(/Парк Панфилова \(\+400 м пешком до цели\)/)).toHaveLength(1);
    expect(screen.getByText('Попутчики (1)')).toBeInTheDocument();

    fireEvent.click(myCard);
    expect(await screen.findByTestId('mock-real-map')).toHaveTextContent(
      'Национальный госпиталь -> Парк Панфилова (2 stops, selected:2)',
    );
  });

  test('hides panic, live-sharing, inquiries, waiting text, and finish/cancel controls when trip is terminal', async () => {
    render(
      <Trip
        trip={{ ...driverTrip, status: 'completed' }}
        currentUser={currentUser}
        onPanic={vi.fn()}
        onFinish={vi.fn()}
        onCancelled={vi.fn()}
        onNewMessage={vi.fn()}
      />,
    );

    expect(await screen.findByText('Завершена')).toBeInTheDocument();
    await waitFor(() => expect(api.getTripPassengers).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole('button', { name: 'Отправить сигнал тревоги' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Завершить поездку' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Геопозиция' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Вопросы по объявлению' })).not.toBeInTheDocument();
    expect(screen.queryByText('Ожидаем пассажиров...')).not.toBeInTheDocument();
  });

  test('syncs in_progress from remote poll so passenger Finish button enables and status updates', async () => {
    api.getTrip.mockResolvedValue({ ...driverTrip, status: 'in_progress' });
    const onStatusChange = vi.fn();

    render(
      <Trip
        trip={{ ...driverTrip, isDriver: false, status: 'matched' }}
        currentUser={{ id: 2, name: 'Алия' }}
        onPanic={vi.fn()}
        onFinish={vi.fn()}
        onCancelled={vi.fn()}
        onStatusChange={onStatusChange}
        onNewMessage={vi.fn()}
      />,
    );

    expect(screen.getByRole('button', { name: 'Завершить поездку' })).toBeDisabled();
    await waitFor(() => {
      expect(onStatusChange).toHaveBeenCalledWith(driverTrip.id, 'in_progress');
    });
    expect(screen.getByRole('button', { name: 'Завершить поездку' })).not.toBeDisabled();
    expect(screen.getByText('В пути')).toBeInTheDocument();
  });
});
