import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import '../i18n';
import SafetySheetModal from './SafetySheetModal';

vi.mock('../utils/platform', () => ({
  copyToClipboardSafely: vi.fn().mockResolvedValue(true),
}));

describe('SafetySheetModal', () => {
  const sampleTrip = {
    id: 42,
    from: 'Политех',
    to: 'Дордой',
    time: '08:30',
    driverName: 'Азамат',
    driverCarModel: 'Toyota Camry',
    driverCarColor: 'Белый',
    driverCarPlate: '01KG 777 AAA',
  };

  test('renders KR emergency links and sends SOS on confirmation', async () => {
    const onSendSos = vi.fn().mockResolvedValue({ ok: true, message: 'Команда поддержки уведомлена.' });
    const onClose = vi.fn();

    render(<SafetySheetModal trip={sampleTrip} isDriver={false} onSendSos={onSendSos} onClose={onClose} />);

    expect(screen.getByRole('link', { name: /102/i })).toHaveAttribute('href', 'tel:102');
    expect(screen.getByRole('link', { name: /103/i })).toHaveAttribute('href', 'tel:103');
    expect(screen.getByRole('link', { name: /112/i })).toHaveAttribute('href', 'tel:112');

    fireEvent.click(screen.getByRole('button', { name: 'Скопировать маршрут и авто' }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Скопировано' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Отправить сигнал в поддержку BIRGE' }));
    await waitFor(() => {
      expect(onSendSos).toHaveBeenCalledTimes(1);
      expect(screen.getByRole('status')).toHaveTextContent('Команда поддержки уведомлена.');
    });
  });

  test('shows localized error alert when SOS dispatch fails', async () => {
    const onSendSos = vi.fn().mockResolvedValue({ ok: false, message: 'Чат поддержки временно не настроен.' });

    render(<SafetySheetModal trip={sampleTrip} isDriver={false} onSendSos={onSendSos} onClose={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: 'Отправить сигнал в поддержку BIRGE' }));
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Чат поддержки временно не настроен.');
    });
  });
});
