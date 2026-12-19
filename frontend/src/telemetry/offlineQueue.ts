export interface OtlpAnyValue {
  stringValue?: string;
  boolValue?: boolean;
  intValue?: string;
  doubleValue?: number;
}

export interface OtlpAttribute {
  key: string;
  value: OtlpAnyValue;
}

export interface OtlpSpanEvent {
  name: string;
  timeUnixNano: string;
  attributes: OtlpAttribute[];
}

export interface OtlpSpan {
  traceId: string;
  spanId: string;
  parentSpanId?: string;
  name: string;
  kind: number;
  startTimeUnixNano: string;
  endTimeUnixNano: string;
  attributes: OtlpAttribute[];
  status?: {
    code: number;
    message?: string;
  };
  events?: OtlpSpanEvent[];
}

export interface QueuedSpanEntry {
  id: number;
  createdAt: number;
  span: OtlpSpan;
}

interface StoredSpanRecord {
  id?: number;
  createdAt: number;
  span: OtlpSpan;
}

const DB_NAME = 'phedron_otel_queue';
const DB_VERSION = 1;
const STORE_NAME = 'spans';
export const MAX_QUEUED_SPANS = 500;
export const MAX_SPAN_AGE_MS = 24 * 60 * 60 * 1000;

let memoryFallbackId = 1;
let memoryFallbackQueue: QueuedSpanEntry[] = [];
let dbPromise: Promise<IDBDatabase | null> | null = null;

function isIndexedDbSupported(): boolean {
  return typeof window !== 'undefined' && typeof window.indexedDB !== 'undefined';
}

function openQueueDb(): Promise<IDBDatabase | null> {
  if (!isIndexedDbSupported()) {
    return Promise.resolve(null);
  }
  if (dbPromise) return dbPromise;

  dbPromise = new Promise((resolve) => {
    try {
      const request = window.indexedDB.open(DB_NAME, DB_VERSION);
      request.onupgradeneeded = () => {
        const db = request.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) {
          db.createObjectStore(STORE_NAME, { keyPath: 'id', autoIncrement: true });
        }
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => resolve(null);
      request.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
  return dbPromise;
}

function pruneMemoryQueue(now = Date.now()): void {
  const cutoff = now - MAX_SPAN_AGE_MS;
  memoryFallbackQueue = memoryFallbackQueue.filter((item) => item.createdAt >= cutoff);
  if (memoryFallbackQueue.length > MAX_QUEUED_SPANS) {
    memoryFallbackQueue = memoryFallbackQueue.slice(memoryFallbackQueue.length - MAX_QUEUED_SPANS);
  }
}

export async function enqueueSpan(span: OtlpSpan): Promise<void> {
  const now = Date.now();
  const db = await openQueueDb();
  if (!db) {
    memoryFallbackQueue.push({ id: memoryFallbackId++, createdAt: now, span });
    pruneMemoryQueue(now);
    return;
  }

  await new Promise<void>((resolve) => {
    try {
      const tx = db.transaction(STORE_NAME, 'readwrite');
      const store = tx.objectStore(STORE_NAME);
      const record: StoredSpanRecord = { createdAt: now, span };
      store.add(record);

      const cutoff = now - MAX_SPAN_AGE_MS;
      const getAllReq = store.getAll();
      getAllReq.onsuccess = () => {
        const all = (getAllReq.result as StoredSpanRecord[]) || [];
        const expiredIds: number[] = [];
        const valid: StoredSpanRecord[] = [];
        for (const item of all) {
          if (typeof item.id !== 'number') continue;
          if (item.createdAt < cutoff) {
            expiredIds.push(item.id);
          } else {
            valid.push(item);
          }
        }
        for (const id of expiredIds) {
          store.delete(id);
        }
        if (valid.length > MAX_QUEUED_SPANS) {
          const overflow = valid.length - MAX_QUEUED_SPANS;
          valid.sort((a, b) => (a.id ?? 0) - (b.id ?? 0));
          for (let i = 0; i < overflow; i += 1) {
            const removeId = valid[i]?.id;
            if (typeof removeId === 'number') {
              store.delete(removeId);
            }
          }
        }
      };

      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
      tx.onabort = () => resolve();
    } catch {
      memoryFallbackQueue.push({ id: memoryFallbackId++, createdAt: now, span });
      pruneMemoryQueue(now);
      resolve();
    }
  });
}

export async function peekSpanBatch(limit: number): Promise<QueuedSpanEntry[]> {
  const now = Date.now();
  const cutoff = now - MAX_SPAN_AGE_MS;
  const db = await openQueueDb();
  if (!db) {
    pruneMemoryQueue(now);
    return memoryFallbackQueue.slice(0, limit);
  }

  return new Promise<QueuedSpanEntry[]>((resolve) => {
    try {
      const tx = db.transaction(STORE_NAME, 'readwrite');
      const store = tx.objectStore(STORE_NAME);
      const getAllReq = store.getAll();
      const batch: QueuedSpanEntry[] = [];

      getAllReq.onsuccess = () => {
        const all = ((getAllReq.result as StoredSpanRecord[]) || []).sort(
          (a, b) => (a.id ?? 0) - (b.id ?? 0)
        );
        for (const item of all) {
          if (typeof item.id !== 'number') continue;
          if (item.createdAt < cutoff) {
            store.delete(item.id);
            continue;
          }
          if (batch.length < limit) {
            batch.push({ id: item.id, createdAt: item.createdAt, span: item.span });
          }
        }
      };

      tx.oncomplete = () => resolve(batch);
      tx.onerror = () => resolve([]);
      tx.onabort = () => resolve([]);
    } catch {
      pruneMemoryQueue(now);
      resolve(memoryFallbackQueue.slice(0, limit));
    }
  });
}

export async function deleteSpanEntries(ids: number[]): Promise<void> {
  if (ids.length === 0) return;
  const idSet = new Set(ids);
  const db = await openQueueDb();
  if (!db) {
    memoryFallbackQueue = memoryFallbackQueue.filter((item) => !idSet.has(item.id));
    return;
  }

  await new Promise<void>((resolve) => {
    try {
      const tx = db.transaction(STORE_NAME, 'readwrite');
      const store = tx.objectStore(STORE_NAME);
      for (const id of ids) {
        store.delete(id);
      }
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
      tx.onabort = () => resolve();
    } catch {
      memoryFallbackQueue = memoryFallbackQueue.filter((item) => !idSet.has(item.id));
      resolve();
    }
  });
}
