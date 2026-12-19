import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { registerSW } from 'virtual:pwa-register';
import App from './App.tsx';
import {
  PreferencesProvider,
  applyInitialDocumentPreferences,
} from './contexts/PreferencesContext';
import { initBrowserTelemetry } from './telemetry/otel';
import './index.css';

applyInitialDocumentPreferences();
initBrowserTelemetry();
registerSW({ immediate: true });

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <PreferencesProvider>
      <App />
    </PreferencesProvider>
  </StrictMode>
);
