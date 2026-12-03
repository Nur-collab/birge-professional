import { describe, expect, test } from 'vitest';
import { assertPreviewBuildAllowed } from './deployment';

describe('Vercel deployment guard', () => {
  test('allows production and development builds', () => {
    expect(() => assertPreviewBuildAllowed({ vercelEnv: 'production' })).not.toThrow();
    expect(() => assertPreviewBuildAllowed({ vercelEnv: 'development' })).not.toThrow();
    expect(() => assertPreviewBuildAllowed({})).not.toThrow();
  });

  test('refuses Preview while vercel.json targets production', () => {
    expect(() => assertPreviewBuildAllowed({ vercelEnv: 'preview' }))
      .toThrow(/fail-closed/);
  });
});
