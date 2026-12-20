import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import AdminModerationPanel from './AdminModerationPanel';
import { api } from '../utils/api';

vi.mock('../utils/api', () => ({
  api: {
    getAdminReports: vi.fn(),
    getAdminFunnel: vi.fn(),
    moderateReport: vi.fn(),
  },
}));

describe('AdminModerationPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('renders localized report statuses, accessible tabs, and updates report after moderation', async () => {
    api.getAdminReports.mockResolvedValue([
      {
        id: 7,
        target_user_id: 22,
        target_name: 'Тест Водитель',
        reason: 'rude_behavior',
        details: 'Опоздал',
        status: 'open',
        target_is_blocked: false,
      },
    ]);
    api.moderateReport.mockResolvedValue({
      id: 7,
      target_user_id: 22,
      target_name: 'Тест Водитель',
      reason: 'rude_behavior',
      details: 'Опоздал',
      status: 'resolved',
      target_is_blocked: false,
    });
    api.getAdminFunnel.mockResolvedValue({
      days: 7,
      stages: [{ stage: 'search', events_count: 10, conversion_from_search_pct: 100 }],
    });

    render(<AdminModerationPanel />);

    expect(screen.getByRole('tablist')).toBeInTheDocument();
    expect(await screen.findByText('Открыта')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Решить' }));
    await waitFor(() => {
      expect(api.moderateReport).toHaveBeenCalledWith(7, { status: 'resolved', block_target: null });
      expect(screen.getByText('Решена')).toBeInTheDocument();
    });

    const funnelTab = screen.getByRole('tab', { name: 'Воронка' });
    fireEvent.click(funnelTab);
    expect(funnelTab).toHaveAttribute('aria-selected', 'true');
    expect(await screen.findByText('100%')).toBeInTheDocument();
  });

  test('guards against duplicate clicks and ignores malformed null moderation responses', async () => {
    let resolveMod;
    api.getAdminReports.mockResolvedValue([
      {
        id: 11,
        target_user_id: 33,
        target_name: 'Нурбек',
        reason: 'rude_behavior',
        status: 'open',
        target_is_blocked: false,
      },
    ]);
    api.moderateReport.mockImplementation(() => new Promise((resolve) => {
      resolveMod = resolve;
    }));

    render(<AdminModerationPanel />);
    const resolveBtn = await screen.findByRole('button', { name: 'Решить' });
    fireEvent.click(resolveBtn);
    fireEvent.click(resolveBtn);
    expect(api.moderateReport).toHaveBeenCalledTimes(1);

    resolveMod(null);
    await waitFor(() => expect(resolveBtn).not.toBeDisabled());
    expect(screen.getByText('Открыта')).toBeInTheDocument();
  });
});
