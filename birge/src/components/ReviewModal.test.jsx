import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import '../i18n';
import ReviewModal from './ReviewModal';

describe('ReviewModal accessibility', () => {
  test('is a labelled modal and closes on Escape', () => {
    const onSkip = vi.fn();
    render(<ReviewModal partner={{ id: 1, name: 'Айбек' }} onSubmit={vi.fn()} onSkip={onSkip} />);

    const dialog = screen.getByRole('dialog', { name: 'Оцените поездку' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(screen.getByRole('button', { name: 'Пропустить' })).toBeInTheDocument();

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onSkip).toHaveBeenCalled();
  });

  test('focuses rating star first and renders Close button on thanks screen', async () => {
    const onSkip = vi.fn();
    const onSubmit = vi.fn().mockResolvedValue(true);
    render(<ReviewModal partner={{ id: 1, name: 'Айбек' }} onSubmit={onSubmit} onSkip={onSkip} />);

    // Initial focus goes to rating stars, not the close button.
    expect(document.activeElement).not.toHaveAttribute('data-close-modal', 'true');

    fireEvent.click(screen.getByRole('button', { name: '5 / 5' }));
    fireEvent.click(screen.getByRole('button', { name: 'Отправить' }));

    expect(await screen.findByText('Спасибо за отзыв!')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Закрыть' }));
    expect(onSkip).toHaveBeenCalled();
  });
});
