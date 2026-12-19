import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import '../i18n';
import RouteMapPreview from './RouteMapPreview';

vi.mock('./RealMap', () => ({
  default: () => <div data-testid="mock-map" />,
}));

describe('RouteMapPreview', () => {
  test('renders negotiable price label and visible OpenStreetMap/OpenFreeMap attribution', async () => {
    render(
      <RouteMapPreview
        role="driver"
        from="БГУ"
        to="Дордой"
        dateLabel="Сегодня"
        time="09:00"
        seats={3}
        price={0}
        negotiable
        onClose={vi.fn()}
        onSearch={vi.fn()}
      />,
    );

    expect(await screen.findByTestId('mock-map')).toBeInTheDocument();
    expect(screen.getByText('По договорённости')).toBeInTheDocument();
    expect(screen.queryByText('Бесплатно')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'OpenStreetMap' })).toHaveAttribute(
      'href',
      'https://www.openstreetmap.org/copyright',
    );
    expect(screen.getByRole('link', { name: 'OpenFreeMap' })).toHaveAttribute(
      'href',
      'https://openfreemap.org',
    );
  });
});
