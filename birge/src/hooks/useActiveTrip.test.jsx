import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, test } from 'vitest';
import useActiveTrip from './useActiveTrip';
import { loadTrip, saveTrip } from '../utils/tripStorage';

describe('useActiveTrip and tripStorage', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  test('supports functional updater without corrupting localStorage', () => {
    const initial = { id: 42, status: 'matched', role: 'passenger', storageUserId: 7 };
    const { result } = renderHook(() => useActiveTrip());

    act(() => {
      result.current.setActiveTrip(initial);
    });
    expect(loadTrip(7)).toMatchObject({ id: 42, status: 'matched', storageUserId: 7 });

    act(() => {
      result.current.setActiveTrip((prev) => (
        prev?.id === 42 ? { ...prev, status: 'in_progress' } : prev
      ));
    });

    expect(result.current.activeTrip).toMatchObject({ id: 42, status: 'in_progress' });
    expect(loadTrip(7)).toMatchObject({ id: 42, status: 'in_progress', storageUserId: 7 });
  });

  test('ignores function/invalid saveTrip values and drops corrupted records on load', () => {
    saveTrip(() => ({ id: 99 }));
    expect(localStorage.getItem('birge_active_trip')).toBeNull();

    localStorage.setItem('birge_active_trip', JSON.stringify({ storageUserId: null }));
    expect(loadTrip()).toBeNull();
    expect(localStorage.getItem('birge_active_trip')).toBeNull();
  });

  test('rejects a legacy cached trip without storageUserId for an expected user', () => {
    localStorage.setItem('birge_active_trip', JSON.stringify({
      id: 42,
      storageUserId: null,
    }));
    expect(loadTrip(2)).toBeNull();
    expect(localStorage.getItem('birge_active_trip')).toBeNull();

    localStorage.setItem('birge_active_trip', JSON.stringify({ id: 42 }));
    expect(loadTrip(2)).toBeNull();
    expect(localStorage.getItem('birge_active_trip')).toBeNull();

    localStorage.setItem('birge_active_trip', JSON.stringify({
      id: 42,
      storageUserId: 'not-a-number',
    }));
    expect(loadTrip(2)).toBeNull();
    expect(localStorage.getItem('birge_active_trip')).toBeNull();
  });
});
