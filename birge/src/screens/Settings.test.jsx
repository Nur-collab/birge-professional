import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import Settings from './Settings';
import { api } from '../utils/api';

vi.mock('../utils/api', () => ({
  api: {
    updateProfile: vi.fn(),
    uploadProfilePhoto: vi.fn(),
    uploadCarPhoto: vi.fn(),
    exportMyData: vi.fn(),
    deleteAccount: vi.fn(),
    setBackupPassword: vi.fn(),
    removeBackupPassword: vi.fn(),
  },
}));

describe('Settings privacy export and account deletion', () => {
  const user = {
    id: 1,
    name: 'Айбек',
    phone: '+996555123456',
    is_verified: true,
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('exports user data and revokes created object URL', async () => {
    api.exportMyData.mockResolvedValue({ exported_at: '2026-11-27T00:00:00Z', profile: user });
    const originalCreate = URL.createObjectURL;
    const originalRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:birge-export');
    URL.revokeObjectURL = vi.fn();
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    try {
      render(<Settings currentUser={user} onBack={vi.fn()} onUpdate={vi.fn()} onAccountDeleted={vi.fn()} />);
      fireEvent.click(screen.getByRole('button', { name: 'Скачать мои данные (JSON)' }));

      expect(await screen.findByText('Архив данных в формате JSON скачан')).toBeInTheDocument();
      expect(api.exportMyData).toHaveBeenCalledTimes(1);
      expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
      await waitFor(() => {
        expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:birge-export');
      }, { timeout: 2500 });
    } finally {
      clickSpy.mockRestore();
      URL.createObjectURL = originalCreate;
      URL.revokeObjectURL = originalRevoke;
    }
  });

  test('requires explicit confirmation before deleting account and handles 409 error', async () => {
    const onAccountDeleted = vi.fn();
    const err409 = Object.assign(new Error('Active trip in progress'), { status: 409 });
    api.deleteAccount.mockRejectedValueOnce(err409).mockResolvedValueOnce({ ok: true, deleted: true });

    render(<Settings currentUser={user} onBack={vi.fn()} onUpdate={vi.fn()} onAccountDeleted={onAccountDeleted} />);

    fireEvent.click(screen.getByRole('button', { name: 'Удалить аккаунт' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    const confirmBtn = screen.getByRole('button', { name: 'Удалить навсегда' });
    expect(confirmBtn).toBeDisabled();

    fireEvent.click(screen.getByLabelText('Я понимаю, что восстановить удалённый аккаунт невозможно'));
    expect(confirmBtn).not.toBeDisabled();

    fireEvent.click(confirmBtn);
    expect(await screen.findByText('Сначала завершите или отмените текущую поездку в пути')).toBeInTheDocument();
    expect(onAccountDeleted).not.toHaveBeenCalled();

    fireEvent.click(confirmBtn);
    await waitFor(() => {
      expect(onAccountDeleted).toHaveBeenCalledTimes(1);
    });
  });

  test('saves bio, socials, syncs refreshed currentUser, and uploads car photo', async () => {
    const onUpdate = vi.fn();
    api.updateProfile.mockResolvedValue({
      ...user,
      bio: 'Не курю',
      telegram_username: 'aibek_kg',
      show_socials_in_profile: true,
    });
    api.uploadCarPhoto.mockResolvedValue({
      ...user,
      car_photo: 'https://i.ibb.co/demo/my-car.jpg',
    });

    const { rerender, container } = render(
      <Settings currentUser={user} onBack={vi.fn()} onUpdate={onUpdate} onAccountDeleted={vi.fn()} />
    );

    // Non-dirty form syncs when parent refreshes currentUser.
    rerender(
      <Settings
        currentUser={{ ...user, bio: 'Обновлено с сервера' }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />
    );
    expect(screen.getByLabelText('О себе и правилах в поездке')).toHaveValue('Обновлено с сервера');

    fireEvent.change(screen.getByLabelText('О себе и правилах в поездке'), { target: { value: 'Не курю' } });
    fireEvent.change(screen.getByLabelText('Telegram (@username)'), { target: { value: '@aibek_kg' } });
    fireEvent.click(screen.getByLabelText('Показывать контакты в публичном профиле (до принятия поездки)'));

    // While dirty, incoming prop updates must not clobber user's edits.
    rerender(
      <Settings
        currentUser={{ ...user, bio: 'Не должно перезаписать' }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />
    );
    expect(screen.getByLabelText('О себе и правилах в поездке')).toHaveValue('Не курю');

    fireEvent.submit(container.querySelector('form'));
    await waitFor(() => {
      expect(api.updateProfile).toHaveBeenCalledWith(
        expect.objectContaining({
          bio: 'Не курю',
          telegram_username: '@aibek_kg',
          show_socials_in_profile: true,
        })
      );
    });
    expect(onUpdate).toHaveBeenCalled();

    const fileInputs = container.querySelectorAll('input[type="file"]');
    const carFile = new File([new Uint8Array([0xff, 0xd8, 0xff])], 'car.jpg', { type: 'image/jpeg' });
    fireEvent.change(fileInputs[1], { target: { files: [carFile] } });
    await waitFor(() => {
      expect(api.uploadCarPhoto).toHaveBeenCalledTimes(1);
    });
  });

  test('sets and removes backup password for verified user, and locks form for unverified user', async () => {
    const onUpdate = vi.fn();
    api.setBackupPassword.mockResolvedValue({ has_password: true });
    api.removeBackupPassword.mockResolvedValue({ has_password: false });

    const { rerender } = render(
      <Settings
        currentUser={{ ...user, is_verified: false, has_password: false }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />
    );
    expect(screen.getByText(/Сначала подтвердите номер через @BirgeAuthBot/)).toBeInTheDocument();

    rerender(
      <Settings
        currentUser={{ ...user, is_verified: true, has_password: false }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText('Новый пароль'), { target: { value: 'BirgePass123' } });
    fireEvent.change(screen.getByLabelText('Повторите пароль'), { target: { value: 'BirgePass123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить пароль' }));

    await waitFor(() => {
      expect(api.setBackupPassword).toHaveBeenCalledWith('BirgePass123', '');
      expect(onUpdate).toHaveBeenCalledWith(expect.objectContaining({ has_password: true }));
    });
    expect(await screen.findByText('Резервный пароль сохранён')).toBeInTheDocument();

    rerender(
      <Settings
        currentUser={{ ...user, is_verified: true, has_password: true }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />
    );
    fireEvent.change(screen.getByLabelText('Текущий пароль'), { target: { value: 'BirgePass123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Отключить пароль' }));

    await waitFor(() => {
      expect(api.removeBackupPassword).toHaveBeenCalledWith('BirgePass123');
      expect(onUpdate).toHaveBeenCalledWith(expect.objectContaining({ has_password: false }));
    });
    expect(await screen.findByText('Резервный пароль отключён')).toBeInTheDocument();
  });

  test('applies KG payment rail and car color quick-select presets and marks form dirty', () => {
    const { rerender } = render(
      <Settings currentUser={user} onBack={vi.fn()} onUpdate={vi.fn()} onAccountDeleted={vi.fn()} />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'MBank' }));
    expect(screen.getByLabelText('Банк')).toHaveValue('MBank');

    fireEvent.click(screen.getByRole('button', { name: 'Белый' }));
    expect(screen.getByLabelText('Цвет авто')).toHaveValue('Белый');

    rerender(
      <Settings
        currentUser={{ ...user, payment_bank: 'Optima', car_color: 'Чёрный' }}
        onBack={vi.fn()}
        onUpdate={vi.fn()}
        onAccountDeleted={vi.fn()}
      />,
    );
    expect(screen.getByLabelText('Банк')).toHaveValue('MBank');
    expect(screen.getByLabelText('Цвет авто')).toHaveValue('Белый');
  });
});
