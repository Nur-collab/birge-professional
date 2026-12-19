import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../../i18n';
import TripPaymentCard from './TripPaymentCard';
import { api } from '../../utils/api';

vi.mock('../../utils/api', () => ({
  api: {
    getTripPayment: vi.fn(),
    sendChatMessage: vi.fn(),
  },
}));

vi.mock('../../utils/platform', () => ({
  copyToClipboardSafely: vi.fn().mockResolvedValue(true),
}));

describe('TripPaymentCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('sends paid chat message once and shows confirmation state', async () => {
    api.getTripPayment.mockResolvedValue({ payment_bank: 'MBank', payment_details: '+996555000111' });
    api.sendChatMessage.mockResolvedValue({ id: 1 });

    render(<TripPaymentCard trip={{ id: 10, role: 'driver', price_per_seat: 100 }} isDriver={false} currentUserId={2} />);

    const paidBtn = await screen.findByRole('button', { name: 'Перевёл(а) — написать в чат' });
    fireEvent.click(paidBtn);

    await waitFor(() => {
      expect(api.sendChatMessage).toHaveBeenCalledWith(10, 'Перевёл(а) за поездку, проверьте пожалуйста.');
      expect(screen.getByRole('button', { name: 'Сообщение отправлено в чат' })).toBeDisabled();
    });
  });

  test('shows error instead of false success when paid message fails', async () => {
    api.getTripPayment.mockResolvedValue({ payment_bank: 'Optima', payment_details: '+996555000222' });
    api.sendChatMessage.mockRejectedValue(new Error('network error'));

    render(<TripPaymentCard trip={{ id: 11, role: 'driver', price_per_seat: 80 }} isDriver={false} currentUserId={2} />);

    const paidBtn = await screen.findByRole('button', { name: 'Перевёл(а) — написать в чат' });
    fireEvent.click(paidBtn);

    expect(await screen.findByText('Не удалось отправить сообщение в чат')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Перевёл(а) — написать в чат' })).not.toBeDisabled();
  });

  test('renders cash fallback guidance when payment details are missing', async () => {
    api.getTripPayment.mockResolvedValue({ payment_bank: '', payment_details: '' });

    render(<TripPaymentCard trip={{ id: 12, role: 'driver', price_per_seat: 100 }} isDriver={false} currentUserId={2} />);

    expect(await screen.findByText(/можно оплатить наличными при встрече/i)).toBeInTheDocument();
    expect(await screen.findByText(/оплатите наличными при посадке/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Перевёл(а) — написать в чат' })).not.toBeInTheDocument();
  });
});
