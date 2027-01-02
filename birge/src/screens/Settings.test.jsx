import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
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
    sendPhoneBindCode: vi.fn(),
    confirmPhoneBindCode: vi.fn(),
  },
}));

describe('Settings hub and sub-screens', () => {
  const user = {
    id: 1,
    name: 'Айбек',
    phone: '+996555123456',
    is_verified: true,
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('renders compact root hub with grouped rows, inline language select, and registers back handler for sub-screens', () => {
    const onBack = vi.fn();
    let registeredHandler = null;
    const onRegisterBackHandler = vi.fn((fn) => {
      registeredHandler = fn;
    });

    render(
      <Settings
        currentUser={user}
        onBack={onBack}
        onUpdate={vi.fn()}
        onAccountDeleted={vi.fn()}
        onRegisterBackHandler={onRegisterBackHandler}
      />,
    );

    expect(screen.getByText('Поездки')).toBeInTheDocument();
    expect(screen.getByText('Безопасность')).toBeInTheDocument();
    expect(screen.getByText('Приложение')).toBeInTheDocument();
    expect(screen.getByLabelText('Язык приложения')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Удалить аккаунт' })).toBeInTheDocument();
    expect(screen.getByText('Не указано')).toBeInTheDocument();
    expect(screen.getByText('Не указаны')).toBeInTheDocument();
    expect(registeredHandler).toBeNull();

    // Open a sub-screen; hardware back handler must return to root instead of leaving Settings.
    fireEvent.click(screen.getByRole('button', { name: /Автомобиль/ }));
    expect(screen.getByRole('heading', { name: 'Данные автомобиля' })).toBeInTheDocument();
    expect(typeof registeredHandler).toBe('function');

    let handled = false;
    act(() => {
      handled = registeredHandler();
    });
    expect(handled).toBe(true);
    expect(onBack).not.toHaveBeenCalled();
    expect(screen.getByRole('heading', { name: 'Настройки' })).toBeInTheDocument();
  });

  test('exports user data from privacy sub-screen without showing delete button there', async () => {
    api.exportMyData.mockResolvedValue({ exported_at: '2026-11-27T00:00:00Z', profile: user });
    const originalCreate = URL.createObjectURL;
    const originalRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:birge-export');
    URL.revokeObjectURL = vi.fn();
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    try {
      render(<Settings currentUser={user} onBack={vi.fn()} onUpdate={vi.fn()} onAccountDeleted={vi.fn()} />);
      fireEvent.click(screen.getByRole('button', { name: 'Данные и конфиденциальность' }));

      expect(screen.queryByRole('button', { name: 'Удалить аккаунт' })).not.toBeInTheDocument();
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

  test('requires explicit confirmation before deleting account from root and handles 409 error', async () => {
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

  test('saves bio, socials, WhatsApp same-phone toggle, URL toggle, and syncs refreshed currentUser in profile sub-screen', async () => {
    const onUpdate = vi.fn();
    api.updateProfile.mockResolvedValue({
      ...user,
      bio: 'Не курю',
      whatsapp_phone: '+996 555 123 456',
      telegram_username: 'aibek_kg',
      show_socials_in_profile: true,
    });

    const { rerender, container } = render(
      <Settings currentUser={user} onBack={vi.fn()} onUpdate={onUpdate} onAccountDeleted={vi.fn()} />,
    );
    fireEvent.click(screen.getByRole('button', { name: /Айбек/ }));

    // URL input is hidden by default and revealed on toggle click.
    expect(screen.queryByLabelText('URL Фотографии')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Вставить ссылку' }));
    expect(screen.getByLabelText('URL Фотографии')).toBeInTheDocument();

    // Non-dirty form syncs when parent refreshes currentUser.
    rerender(
      <Settings
        currentUser={{ ...user, bio: 'Обновлено с сервера' }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />,
    );
    expect(screen.getByLabelText('О себе и правилах в поездке')).toHaveValue('Обновлено с сервера');

    fireEvent.change(screen.getByLabelText('О себе и правилах в поездке'), { target: { value: 'Не курю' } });
    fireEvent.click(screen.getByLabelText('WhatsApp на этом же номере'));
    expect(screen.getByLabelText('WhatsApp номер')).toHaveValue('+996 555 123 456');

    fireEvent.change(screen.getByLabelText('Telegram (@username)'), { target: { value: '@aibek_kg' } });
    fireEvent.click(screen.getByLabelText('Показывать контакты в публичном профиле (до принятия поездки)'));

    // While dirty, incoming prop updates must not clobber user's edits.
    rerender(
      <Settings
        currentUser={{ ...user, bio: 'Не должно перезаписать' }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />,
    );
    expect(screen.getByLabelText('О себе и правилах в поездке')).toHaveValue('Не курю');

    fireEvent.submit(container.querySelector('form'));
    await waitFor(() => {
      expect(api.updateProfile).toHaveBeenCalledWith(
        expect.objectContaining({
          bio: 'Не курю',
          whatsapp_phone: '+996 555 123 456',
          telegram_username: '@aibek_kg',
          show_socials_in_profile: true,
        }),
      );
    });
    expect(onUpdate).toHaveBeenCalled();
  });

  test('uploads car photo, uses localized placeholder, hides URL input by default, and toggles custom color', async () => {
    const onUpdate = vi.fn();
    api.uploadCarPhoto.mockResolvedValue({
      ...user,
      car_photo: 'https://i.ibb.co/demo/my-car.jpg',
    });

    const { container, rerender } = render(
      <Settings currentUser={user} onBack={vi.fn()} onUpdate={onUpdate} onAccountDeleted={vi.fn()} />,
    );
    fireEvent.click(screen.getByRole('button', { name: /Автомобиль/ }));

    expect(screen.getByPlaceholderText('Например: Toyota Camry')).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Цвет авто' })).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText('https://...')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Вставить ссылку' }));
    expect(screen.getByPlaceholderText('https://...')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Белый' }));
    expect(screen.getByRole('button', { name: 'Белый' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByPlaceholderText(/Например: белый|Белый/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Другой' }));
    const colorInput = screen.getByRole('textbox', { name: 'Цвет авто' });
    expect(colorInput).toBeInTheDocument();
    fireEvent.change(colorInput, { target: { value: 'Хамелеон' } });

    // Dirty state prevents overwrite by incoming prop refresh.
    rerender(
      <Settings
        currentUser={{ ...user, car_color: 'Чёрный' }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />,
    );
    expect(screen.getByRole('textbox', { name: 'Цвет авто' })).toHaveValue('Хамелеон');

    const fileInput = container.querySelector('input[type="file"]');
    const carFile = new File([new Uint8Array([0xff, 0xd8, 0xff])], 'car.jpg', { type: 'image/jpeg' });
    fireEvent.change(fileInput, { target: { files: [carFile] } });
    await waitFor(() => {
      expect(api.uploadCarPhoto).toHaveBeenCalledTimes(1);
    });
  });

  test('applies KG payment rail presets and reveals custom bank input only for Другой', async () => {
    api.updateProfile.mockResolvedValue({ ...user, payment_bank: 'MBank' });

    const { rerender, container } = render(
      <Settings currentUser={user} onBack={vi.fn()} onUpdate={vi.fn()} onAccountDeleted={vi.fn()} />,
    );
    fireEvent.click(screen.getByRole('button', { name: /Реквизиты/ }));

    expect(screen.queryByRole('textbox', { name: 'Банк' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'MBank' }));
    expect(screen.getByRole('button', { name: 'MBank' })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Другой' }));
    expect(screen.getByRole('textbox', { name: 'Банк' })).toHaveValue('MBank');

    rerender(
      <Settings
        currentUser={{ ...user, payment_bank: 'Optima' }}
        onBack={vi.fn()}
        onUpdate={vi.fn()}
        onAccountDeleted={vi.fn()}
      />,
    );
    expect(screen.getByRole('textbox', { name: 'Банк' })).toHaveValue('MBank');

    fireEvent.submit(container.querySelector('form'));
    await waitFor(() => {
      expect(api.updateProfile).toHaveBeenCalledWith(expect.objectContaining({ payment_bank: 'MBank' }));
    });
  });

  test('shows unified phone+verification card above backup password and handles missing/unverified/verified states', async () => {
    const onUpdate = vi.fn();
    api.setBackupPassword.mockResolvedValue({ has_password: true });
    api.removeBackupPassword.mockResolvedValue({ has_password: false });

    const { rerender } = render(
      <Settings
        currentUser={{ ...user, phone: '', is_verified: false, has_password: false }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /Телефон и пароль/ }));

    // Phone card sits ABOVE backup password card and embeds PhoneBindSection when phone is missing.
    const phoneHeading = screen.getByText('Телефон и верификация');
    const needPhoneText = screen.getByText(/Сначала привяжите номер телефона выше/);
    expect(phoneHeading.compareDocumentPosition(needPhoneText) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(phoneHeading.closest('section')).toHaveClass('is-needs-action');

    // Has phone, unverified -> warning style + verify instruction.
    rerender(
      <Settings
        currentUser={{ ...user, is_verified: false, has_password: false }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />,
    );
    expect(screen.getByText(/Сначала подтвердите номер через @BirgeAuthBot/)).toBeInTheDocument();
    expect(screen.getByText('Телефон и верификация').closest('section')).toHaveClass('is-needs-action');

    // Verified -> green/primary border and working password form.
    rerender(
      <Settings
        currentUser={{ ...user, is_verified: true, has_password: false }}
        onBack={vi.fn()}
        onUpdate={onUpdate}
        onAccountDeleted={vi.fn()}
      />,
    );
    expect(screen.getByText('Телефон и верификация').closest('section')).toHaveClass('is-verified');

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
      />,
    );
    fireEvent.change(screen.getByLabelText('Текущий пароль'), { target: { value: 'BirgePass123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Отключить пароль' }));

    await waitFor(() => {
      expect(api.removeBackupPassword).toHaveBeenCalledWith('BirgePass123');
      expect(onUpdate).toHaveBeenCalledWith(expect.objectContaining({ has_password: false }));
    });
    expect(await screen.findByText('Резервный пароль отключён')).toBeInTheDocument();
  });

  test('saves only active section fields and does not leak unsaved edits from another sub-screen', async () => {
    api.updateProfile.mockResolvedValue({ ...user, payment_bank: 'Bakai', payment_details: '+996555000111' });

    render(
      <Settings
        currentUser={{ ...user, car_model: 'Honda Fit', payment_bank: 'MBank', payment_details: '+996555111222' }}
        onBack={vi.fn()}
        onUpdate={vi.fn()}
        onAccountDeleted={vi.fn()}
      />,
    );

    // Edit car_model without saving, then go back to root and save payment.
    fireEvent.click(screen.getByRole('button', { name: /Автомобиль/ }));
    fireEvent.change(screen.getByLabelText('Марка авто'), { target: { value: 'Unsaved Toyota' } });
    fireEvent.click(screen.getByRole('button', { name: 'Назад' }));

    fireEvent.click(screen.getByRole('button', { name: /Реквизиты/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Bakai' }));
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить' }));

    await waitFor(() => {
      expect(api.updateProfile).toHaveBeenCalledTimes(1);
      expect(api.updateProfile).toHaveBeenCalledWith({
        payment_bank: 'Bakai',
        payment_details: '+996555111222',
      });
    });
    const sentPayload = api.updateProfile.mock.calls[0][0];
    expect(sentPayload).not.toHaveProperty('car_model');
  });

  test('matches canonical car_color presets across EN/RU/KY values', () => {
    render(
      <Settings
        currentUser={{ ...user, car_color: 'white' }}
        onBack={vi.fn()}
        onUpdate={vi.fn()}
        onAccountDeleted={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /Автомобиль/ }));
    expect(screen.getByRole('button', { name: 'Белый' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByRole('textbox', { name: 'Цвет авто' })).not.toBeInTheDocument();
  });
});
