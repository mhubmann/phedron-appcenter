import { useSyncExternalStore } from 'react';
import {
  getConnectionSnapshot,
  subscribeConnectionStatus,
  type ConnectionSnapshot,
} from '../utils/connectionStatus';

export function useConnectionStatus(): ConnectionSnapshot {
  return useSyncExternalStore(
    subscribeConnectionStatus,
    getConnectionSnapshot,
    getConnectionSnapshot
  );
}
