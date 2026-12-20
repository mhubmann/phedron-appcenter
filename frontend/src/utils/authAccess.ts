export type AuthBlockReason = 'crowdsec_ban' | 'bad_origin' | 'integrity_failed';

export type AuthAccessEvent =
  | { type: 'unauthorized'; status: 401; message: string }
  | { type: 'blocked'; status: 403; reason: AuthBlockReason; message: string };

type AuthAccessListener = (event: AuthAccessEvent) => void;

const listeners = new Set<AuthAccessListener>();

export function subscribeAuthAccessEvents(listener: AuthAccessListener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function reportAuthAccessEvent(event: AuthAccessEvent): void {
  listeners.forEach((listener) => {
    try {
      listener(event);
    } catch {
      // Never let a UI subscriber break API error propagation
    }
  });
}

export function parseAuthBlockReason(headerValue: string | null): AuthBlockReason | null {
  if (!headerValue) return null;
  const normalized = headerValue.trim().toLowerCase();
  if (normalized === 'crowdsec_ban') return 'crowdsec_ban';
  if (normalized === 'bad_origin') return 'bad_origin';
  if (normalized === 'integrity_failed') return 'integrity_failed';
  return null;
}
