import React from 'react';
import { act, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import Chat from './Chat';
import { api } from '../utils/api';

const state = vi.hoisted(() => ({ subscriber: null }));

vi.mock('../utils/api', () => ({
  api: {
    subscribeTripMessages: vi.fn((_tripId, callback) => {
      state.subscriber = callback;
      return vi.fn();
    }),
    getTripMessages: vi.fn(),
    sendChatMessage: vi.fn(),
  },
}));

function message(id, senderId = 1) {
  return {
    id,
    senderId,
    senderName: senderId === 1 ? 'Я' : 'Попутчик',
    text: `Сообщение ${id}`,
    time: '12:00',
  };
}

describe('Chat history pagination', () => {
  beforeEach(() => {
    state.subscriber = null;
    vi.clearAllMocks();
  });

  test('shows older-message control when initial history arrives after a WS message', () => {
    render(<Chat tripId={10} currentUser={{ id: 1, name: 'Я' }} />);

    act(() => state.subscriber([message(1)]));
    expect(screen.queryByRole('button', { name: 'Загрузить ранние сообщения' })).not.toBeInTheDocument();

    act(() => state.subscriber(Array.from({ length: 100 }, (_, index) => message(index + 1))));
    expect(screen.getByRole('button', { name: 'Загрузить ранние сообщения' })).toBeInTheDocument();

    act(() => state.subscriber([message(1)]));
    expect(screen.getByRole('button', { name: 'Загрузить ранние сообщения' })).toBeInTheDocument();
    expect(api.getTripMessages).not.toHaveBeenCalled();
  });

  test('notifies only for messages that arrive after the initial history', () => {
    const onNewMessage = vi.fn();
    render(<Chat tripId={10} currentUser={{ id: 1, name: 'Я' }} onNewMessage={onNewMessage} />);

    act(() => state.subscriber(
      Array.from({ length: 100 }, (_, index) => message(index + 1, 2)),
      { initial: true },
    ));
    expect(onNewMessage).not.toHaveBeenCalled();

    act(() => state.subscriber(
      [...Array.from({ length: 100 }, (_, index) => message(index + 1, 2)), message(101, 2)],
      { initial: false },
    ));
    expect(onNewMessage).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Сообщение 101')).toBeInTheDocument();
  });
});
