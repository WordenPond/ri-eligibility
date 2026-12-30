/** Where the system is, and how its synthetic users sign in. `make e2e` sets these. */
function needed(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set: run make e2e or make e2e-dev`);
  return value;
}

export const BASE = process.env.BASE ?? 'http://localhost:8080';
export const password = () => needed('TEST_USER_PASSWORD');
export const otpSecret = () => needed('TEST_OTP_SECRET');

/** worker1's session at the identity provider, kept by session.setup.ts for the journeys. */
export const WORKER_SESSION = '.auth/worker1.json';
