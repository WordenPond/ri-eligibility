/** The synthetic users' authenticator codes: RFC 6238, as scripts/totp.py. */
import { createHmac } from 'node:crypto';

const PERIOD = 30;
const DIGITS = 6;

export const step = () => Math.floor(Date.now() / 1000 / PERIOD);

export function code(secret: string, atStep: number): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(atStep));
  const digest = createHmac('sha1', secret).update(counter).digest();
  const offset = digest[digest.length - 1]! & 0x0f;
  const number = (digest.readUInt32BE(offset) & 0x7fffffff) % 10 ** DIGITS;
  return String(number).padStart(DIGITS, '0');
}
