import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, test } from 'vitest';
import UserAvatar from './UserAvatar';

describe('UserAvatar', () => {
  test('renders initial fallback instead of legacy pravatar URLs', () => {
    render(<UserAvatar photo="https://i.pravatar.cc/150?u=7" name="Нурболот" />);
    expect(screen.queryByRole('img', { hidden: true })).toHaveTextContent('Н');
    expect(document.querySelector('img')).toBeNull();
  });

  test('renders uploaded photo and falls back to initial on image load error', () => {
    render(<UserAvatar photo="https://cdn.example.com/u7.jpg" name="Айдай" />);
    const img = document.querySelector('img');
    expect(img).not.toBeNull();
    expect(img).toHaveAttribute('src', 'https://cdn.example.com/u7.jpg');

    if (img) fireEvent.error(img);
    expect(document.querySelector('img')).toBeNull();
    expect(screen.getByRole('img', { name: 'Айдай' })).toHaveTextContent('А');
  });
});
