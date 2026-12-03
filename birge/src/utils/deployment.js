/**
 * Vercel sets VERCEL_ENV to "preview" for Preview deployments.
 *
 * vercel.json still routes /api/auth and the CSP to the production API. Until
 * that file has a staging auth proxy and a staging CSP, a Preview build must
 * fail instead of silently calling production with preview users.
 *
 * @param {{ vercelEnv?: string }} [env]
 */
export function assertPreviewBuildAllowed({ vercelEnv } = {}) {
  if (vercelEnv !== 'preview') return;
  throw new Error(
    'Refusing Vercel Preview build: Preview is fail-closed because ' +
    'vercel.json still targets the production API and auth proxy. ' +
    'Configure a staging API, auth proxy and CSP before enabling Preview.',
  );
}
