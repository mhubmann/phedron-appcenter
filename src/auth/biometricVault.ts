import { Capacitor, registerPlugin } from '@capacitor/core';

export interface BiometricAvailability {
  supported: boolean;
  enrolled: boolean;
  biometryLabel: string;
  hintUsername: string | null;
  reason: string | null;
}

interface BiometricVaultPlugin {
  isAvailable(): Promise<{
    available: boolean;
    enrolled: boolean;
    biometryLabel?: string;
    hintUsername?: string | null;
    reason?: string | null;
  }>;
  enrollToken(options: {
    token: string;
    hintUsername: string;
    title: string;
    subtitle: string;
    negativeButtonText: string;
  }): Promise<{
    enrolled: boolean;
    invalidated?: boolean;
  }>;
  updateTokenEnvelope(options: {
    token: string;
    hintUsername?: string;
  }): Promise<{
    updated: boolean;
  }>;
  unlockToken(options: {
    title: string;
    subtitle: string;
    negativeButtonText: string;
  }): Promise<{
    token: string;
    hintUsername?: string | null;
  }>;
  clear(): Promise<void>;
}

const NativeBiometricVault = registerPlugin<BiometricVaultPlugin>('BiometricVault');

export function isNativeWrapperApp(): boolean {
  return Capacitor.isNativePlatform();
}

export async function getBiometricVaultStatus(): Promise<BiometricAvailability> {
  if (!isNativeWrapperApp()) {
    return {
      supported: false,
      enrolled: false,
      biometryLabel: 'Biometrics',
      hintUsername: null,
      reason: 'web-browser',
    };
  }

  try {
    const res = await NativeBiometricVault.isAvailable();
    return {
      supported: Boolean(res.available),
      enrolled: Boolean(res.enrolled),
      biometryLabel: res.biometryLabel || 'Biometrics',
      hintUsername: res.hintUsername ?? null,
      reason: res.reason ?? null,
    };
  } catch (err) {
    return {
      supported: false,
      enrolled: false,
      biometryLabel: 'Biometrics',
      hintUsername: null,
      reason: err instanceof Error ? err.message : 'unavailable',
    };
  }
}

export async function enrollOfflineTokenWithBiometrics(params: {
  refreshToken: string;
  hintUsername: string;
  title: string;
  subtitle: string;
  negativeButtonText: string;
}): Promise<boolean> {
  if (!isNativeWrapperApp()) {
    throw new Error('Hardware biometric vault is only available in the native mobile wrapper.');
  }
  const result = await NativeBiometricVault.enrollToken({
    token: params.refreshToken,
    hintUsername: params.hintUsername,
    title: params.title,
    subtitle: params.subtitle,
    negativeButtonText: params.negativeButtonText,
  });
  return Boolean(result.enrolled);
}

export async function rotateVaultedOfflineToken(params: {
  refreshToken: string;
  hintUsername?: string;
}): Promise<void> {
  if (!isNativeWrapperApp()) return;
  try {
    await NativeBiometricVault.updateTokenEnvelope({
      token: params.refreshToken,
      hintUsername: params.hintUsername,
    });
  } catch {
    // Non-fatal: vault keeps prior envelope if not currently enrolled
  }
}

export async function unlockOfflineTokenWithBiometrics(params: {
  title: string;
  subtitle: string;
  negativeButtonText: string;
}): Promise<{ refreshToken: string; hintUsername: string | null }> {
  if (!isNativeWrapperApp()) {
    throw new Error('Hardware biometric unlock is only available in the native mobile wrapper.');
  }
  const result = await NativeBiometricVault.unlockToken(params);
  if (!result.token) {
    throw new Error('Biometric vault returned an empty token.');
  }
  return {
    refreshToken: result.token,
    hintUsername: result.hintUsername ?? null,
  };
}

export async function clearBiometricVault(): Promise<void> {
  if (!isNativeWrapperApp()) return;
  try {
    await NativeBiometricVault.clear();
  } catch {
    // Best-effort clear on logout/reset
  }
}
