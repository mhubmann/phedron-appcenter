package com.phedron.orderhub;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyPermanentlyInvalidatedException;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import androidx.annotation.NonNull;
import androidx.biometric.BiometricManager;
import androidx.biometric.BiometricPrompt;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.FragmentActivity;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.nio.charset.StandardCharsets;
import java.security.KeyFactory;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.PublicKey;
import java.security.SecureRandom;
import java.security.spec.MGF1ParameterSpec;
import java.security.spec.X509EncodedKeySpec;
import java.util.Arrays;
import java.util.concurrent.atomic.AtomicBoolean;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.OAEPParameterSpec;
import javax.crypto.spec.PSource;
import javax.crypto.spec.SecretKeySpec;

/**
 * Hardware-backed Biometric Vault for Keycloak offline refresh tokens.
 *
 * Security model:
 * - Generates a non-exportable RSA-2048 OAEP key pair inside AndroidKeyStore with
 *   setUserAuthenticationRequired(true) and setInvalidatedByBiometricEnrollment(true).
 * - Seals the offline refresh token with a fresh ephemeral 256-bit AES-GCM key wrapped
 *   by the Keystore RSA PublicKey, allowing silent Keycloak refresh-token rotation
 *   (updateTokenEnvelope) without interrupting an active session.
 * - Unwrapping the AES key via the Keystore PrivateKey strictly requires a strong
 *   BiometricPrompt CryptoObject authorization on every unlock.
 * - Encrypted blobs live in MODE_PRIVATE SharedPreferences excluded from Android backup
 *   and device-to-device data extraction rules.
 */
@CapacitorPlugin(name = "BiometricVault")
public class BiometricVaultPlugin extends Plugin {

    private static final String KEY_ALIAS = "PHEDRON_OFFLINE_VAULT_RSA_V1";
    private static final String KEYSTORE_PROVIDER = "AndroidKeyStore";
    private static final String PREFS_NAME = "phedron_biometric_vault";
    private static final String PREF_WRAPPED_KEY = "wrapped_key";
    private static final String PREF_IV = "gcm_iv";
    private static final String PREF_CIPHERTEXT = "ciphertext";
    private static final String PREF_HINT_USERNAME = "hint_username";

    private static final String RSA_TRANSFORMATION = "RSA/ECB/OAEPWithSHA-256AndMGF1Padding";
    private static final String AES_TRANSFORMATION = "AES/GCM/NoPadding";
    private static final int AES_KEY_BYTES = 32;
    private static final int AES_GCM_TAG_BITS = 128;

    private static final OAEPParameterSpec OAEP_PARAM_SPEC = new OAEPParameterSpec(
        "SHA-256",
        "MGF1",
        MGF1ParameterSpec.SHA1,
        PSource.PSpecified.DEFAULT
    );

    private static final class VaultEnvelope {
        final String wrappedKeyB64;
        final String ivB64;
        final String ciphertextB64;

        VaultEnvelope(String wrappedKeyB64, String ivB64, String ciphertextB64) {
            this.wrappedKeyB64 = wrappedKeyB64;
            this.ivB64 = ivB64;
            this.ciphertextB64 = ciphertextB64;
        }
    }

    @PluginMethod
    public void isAvailable(PluginCall call) {
        Context context = getContext();
        BiometricManager bm = BiometricManager.from(context);
        int authStatus = bm.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG);
        boolean available = (authStatus == BiometricManager.BIOMETRIC_SUCCESS);

        SharedPreferences prefs = getVaultPrefs();
        boolean hasEnvelope = hasStoredEnvelope(prefs);
        boolean hasKey = false;
        if (hasEnvelope) {
            hasKey = isVaultKeyValid();
            if (!hasKey) {
                clearVaultInternal();
                hasEnvelope = false;
            }
        }

        JSObject ret = new JSObject();
        ret.put("available", available);
        ret.put("enrolled", available && hasEnvelope && hasKey);
        ret.put("biometryLabel", resolveBiometryLabel(context));
        ret.put("hintUsername", hasEnvelope ? prefs.getString(PREF_HINT_USERNAME, null) : null);
        ret.put("reason", mapBiometricReason(authStatus));
        call.resolve(ret);
    }

    @PluginMethod
    public void enrollToken(PluginCall call) {
        String token = call.getString("token");
        String hintUsername = call.getString("hintUsername", "");
        String title = nonEmptyOrDefault(call.getString("title"), "Enable Biometric Unlock");
        String subtitle = nonEmptyOrDefault(call.getString("subtitle"), "Verify your identity to protect offline access");
        String negativeButtonText = nonEmptyOrDefault(call.getString("negativeButtonText"), "Cancel");

        if (token == null || token.trim().isEmpty()) {
            call.reject("Refresh token is required for biometric enrollment.");
            return;
        }

        BiometricManager bm = BiometricManager.from(getContext());
        int authStatus = bm.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG);
        if (authStatus != BiometricManager.BIOMETRIC_SUCCESS) {
            call.reject("Strong biometric authentication is unavailable on this device (" + mapBiometricReason(authStatus) + ").");
            return;
        }

        FragmentActivity activity = getActivity();
        if (activity == null) {
            call.reject("Active Android activity is unavailable.");
            return;
        }

        try {
            deleteKeyStoreKey();
            generateVaultKeyPair();

            PublicKey publicKey = getKeyStorePublicKey();
            if (publicKey == null) {
                call.reject("Failed to create Android Keystore key pair.");
                return;
            }

            VaultEnvelope envelope = sealEnvelope(token, publicKey);
            Cipher verifyDecryptCipher = initPrivateDecryptCipher();

            showBiometricPrompt(
                activity,
                title,
                subtitle,
                negativeButtonText,
                verifyDecryptCipher,
                new BiometricPrompt.AuthenticationCallback() {
                    private final AtomicBoolean settled = new AtomicBoolean(false);

                    @Override
                    public void onAuthenticationSucceeded(@NonNull BiometricPrompt.AuthenticationResult result) {
                        if (!settled.compareAndSet(false, true)) return;
                        byte[] aesKeyBytes = null;
                        byte[] decryptedBytes = null;
                        try {
                            BiometricPrompt.CryptoObject cryptoObject = result.getCryptoObject();
                            Cipher authenticatedCipher = cryptoObject != null ? cryptoObject.getCipher() : null;
                            if (authenticatedCipher == null) {
                                deleteKeyStoreKey();
                                call.reject("Biometric crypto verification did not return an unlocked cipher.");
                                return;
                            }

                            byte[] wrappedKeyBytes = Base64.decode(envelope.wrappedKeyB64, Base64.NO_WRAP);
                            aesKeyBytes = authenticatedCipher.doFinal(wrappedKeyBytes);
                            decryptedBytes = decryptWithAesGcm(aesKeyBytes, envelope.ivB64, envelope.ciphertextB64);
                            String verifiedToken = new String(decryptedBytes, StandardCharsets.UTF_8);
                            if (!token.equals(verifiedToken)) {
                                deleteKeyStoreKey();
                                call.reject("Biometric verification integrity check failed.");
                                return;
                            }

                            persistEnvelope(envelope, hintUsername);
                            JSObject ret = new JSObject();
                            ret.put("enrolled", true);
                            call.resolve(ret);
                        } catch (Exception ex) {
                            clearVaultInternal();
                            call.reject("Failed to finalize biometric enrollment: " + safeErrorMessage(ex));
                        } finally {
                            zeroBytes(aesKeyBytes);
                            zeroBytes(decryptedBytes);
                        }
                    }

                    @Override
                    public void onAuthenticationError(int errorCode, @NonNull CharSequence errString) {
                        if (!settled.compareAndSet(false, true)) return;
                        deleteKeyStoreKey();
                        call.reject(errString.toString());
                    }

                    @Override
                    public void onAuthenticationFailed() {
                        // BiometricPrompt handles retry feedback natively; do not settle yet.
                    }
                }
            );
        } catch (Exception ex) {
            clearVaultInternal();
            call.reject("Unable to initialize biometric enrollment: " + safeErrorMessage(ex));
        }
    }

    @PluginMethod
    public void updateTokenEnvelope(PluginCall call) {
        String token = call.getString("token");
        String hintUsername = call.getString("hintUsername");

        if (token == null || token.trim().isEmpty()) {
            JSObject ret = new JSObject();
            ret.put("updated", false);
            call.resolve(ret);
            return;
        }

        SharedPreferences prefs = getVaultPrefs();
        if (!hasStoredEnvelope(prefs)) {
            JSObject ret = new JSObject();
            ret.put("updated", false);
            call.resolve(ret);
            return;
        }

        try {
            PublicKey publicKey = getKeyStorePublicKey();
            if (publicKey == null) {
                clearVaultInternal();
                JSObject ret = new JSObject();
                ret.put("updated", false);
                call.resolve(ret);
                return;
            }

            VaultEnvelope envelope = sealEnvelope(token, publicKey);
            String preservedHint = (hintUsername != null && !hintUsername.trim().isEmpty())
                ? hintUsername
                : prefs.getString(PREF_HINT_USERNAME, "");
            persistEnvelope(envelope, preservedHint);

            JSObject ret = new JSObject();
            ret.put("updated", true);
            call.resolve(ret);
        } catch (Exception ex) {
            call.reject("Failed to update vaulted offline token: " + safeErrorMessage(ex));
        }
    }

    @PluginMethod
    public void unlockToken(PluginCall call) {
        String title = nonEmptyOrDefault(call.getString("title"), "Unlock Phedron Order Hub");
        String subtitle = nonEmptyOrDefault(call.getString("subtitle"), "Authenticate with biometrics to resume your session");
        String negativeButtonText = nonEmptyOrDefault(call.getString("negativeButtonText"), "Sign in with SSO");

        SharedPreferences prefs = getVaultPrefs();
        if (!hasStoredEnvelope(prefs)) {
            call.reject("No enrolled biometric session found.");
            return;
        }

        String wrappedKeyB64 = prefs.getString(PREF_WRAPPED_KEY, null);
        String ivB64 = prefs.getString(PREF_IV, null);
        String ciphertextB64 = prefs.getString(PREF_CIPHERTEXT, null);
        String hintUsername = prefs.getString(PREF_HINT_USERNAME, null);

        if (wrappedKeyB64 == null || ivB64 == null || ciphertextB64 == null) {
            clearVaultInternal();
            call.reject("Biometric vault state is incomplete.");
            return;
        }

        FragmentActivity activity = getActivity();
        if (activity == null) {
            call.reject("Active Android activity is unavailable.");
            return;
        }

        try {
            Cipher decryptCipher = initPrivateDecryptCipher();
            showBiometricPrompt(
                activity,
                title,
                subtitle,
                negativeButtonText,
                decryptCipher,
                new BiometricPrompt.AuthenticationCallback() {
                    private final AtomicBoolean settled = new AtomicBoolean(false);

                    @Override
                    public void onAuthenticationSucceeded(@NonNull BiometricPrompt.AuthenticationResult result) {
                        if (!settled.compareAndSet(false, true)) return;
                        byte[] aesKeyBytes = null;
                        byte[] decryptedBytes = null;
                        try {
                            BiometricPrompt.CryptoObject cryptoObject = result.getCryptoObject();
                            Cipher authenticatedCipher = cryptoObject != null ? cryptoObject.getCipher() : null;
                            if (authenticatedCipher == null) {
                                call.reject("Biometric hardware cipher was not released.");
                                return;
                            }

                            byte[] wrappedKeyBytes = Base64.decode(wrappedKeyB64, Base64.NO_WRAP);
                            aesKeyBytes = authenticatedCipher.doFinal(wrappedKeyBytes);
                            decryptedBytes = decryptWithAesGcm(aesKeyBytes, ivB64, ciphertextB64);
                            String refreshToken = new String(decryptedBytes, StandardCharsets.UTF_8);

                            JSObject ret = new JSObject();
                            ret.put("token", refreshToken);
                            ret.put("hintUsername", hintUsername);
                            call.resolve(ret);
                        } catch (Exception ex) {
                            call.reject("Failed to decrypt biometric session token: " + safeErrorMessage(ex));
                        } finally {
                            zeroBytes(aesKeyBytes);
                            zeroBytes(decryptedBytes);
                        }
                    }

                    @Override
                    public void onAuthenticationError(int errorCode, @NonNull CharSequence errString) {
                        if (!settled.compareAndSet(false, true)) return;
                        call.reject(errString.toString());
                    }

                    @Override
                    public void onAuthenticationFailed() {
                        // Allow device prompt to continue until max attempts or cancel.
                    }
                }
            );
        } catch (KeyPermanentlyInvalidatedException invalidated) {
            clearVaultInternal();
            call.reject("Biometric enrollment on this device changed. Please sign in with SSO again.");
        } catch (Exception ex) {
            call.reject("Unable to start biometric unlock: " + safeErrorMessage(ex));
        }
    }

    @PluginMethod
    public void clear(PluginCall call) {
        clearVaultInternal();
        call.resolve();
    }

    private SharedPreferences getVaultPrefs() {
        return getContext().getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
    }

    private boolean hasStoredEnvelope(SharedPreferences prefs) {
        return (
            prefs.contains(PREF_WRAPPED_KEY) &&
            prefs.contains(PREF_IV) &&
            prefs.contains(PREF_CIPHERTEXT)
        );
    }

    private void persistEnvelope(VaultEnvelope envelope, String hintUsername) {
        SharedPreferences.Editor editor = getVaultPrefs().edit();
        editor.putString(PREF_WRAPPED_KEY, envelope.wrappedKeyB64);
        editor.putString(PREF_IV, envelope.ivB64);
        editor.putString(PREF_CIPHERTEXT, envelope.ciphertextB64);
        if (hintUsername != null && !hintUsername.trim().isEmpty()) {
            editor.putString(PREF_HINT_USERNAME, hintUsername.trim());
        } else {
            editor.remove(PREF_HINT_USERNAME);
        }
        editor.apply();
    }

    private void clearVaultInternal() {
        getVaultPrefs().edit().clear().apply();
        deleteKeyStoreKey();
    }

    private void deleteKeyStoreKey() {
        try {
            KeyStore ks = KeyStore.getInstance(KEYSTORE_PROVIDER);
            ks.load(null);
            if (ks.containsAlias(KEY_ALIAS)) {
                ks.deleteEntry(KEY_ALIAS);
            }
        } catch (Exception ignored) {
            // Best-effort keystore cleanup
        }
    }

    private boolean isVaultKeyValid() {
        try {
            initPrivateDecryptCipher();
            return true;
        } catch (Exception ex) {
            return false;
        }
    }

    private void generateVaultKeyPair() throws Exception {
        KeyPairGenerator kpg = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_RSA, KEYSTORE_PROVIDER);
        KeyGenParameterSpec.Builder specBuilder = new KeyGenParameterSpec.Builder(
            KEY_ALIAS,
            KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT
        )
            .setKeySize(2048)
            .setDigests(KeyProperties.DIGEST_SHA256, KeyProperties.DIGEST_SHA512)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_RSA_OAEP)
            .setUserAuthenticationRequired(true)
            .setInvalidatedByBiometricEnrollment(true);

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            specBuilder.setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG);
        } else {
            specBuilder.setUserAuthenticationValidityDurationSeconds(-1);
        }

        kpg.initialize(specBuilder.build());
        kpg.generateKeyPair();
    }

    private PublicKey getKeyStorePublicKey() throws Exception {
        KeyStore ks = KeyStore.getInstance(KEYSTORE_PROVIDER);
        ks.load(null);
        if (!ks.containsAlias(KEY_ALIAS)) {
            return null;
        }
        java.security.cert.Certificate cert = ks.getCertificate(KEY_ALIAS);
        if (cert == null) {
            return null;
        }
        PublicKey rawPublicKey = cert.getPublicKey();
        return KeyFactory.getInstance(rawPublicKey.getAlgorithm())
            .generatePublic(new X509EncodedKeySpec(rawPublicKey.getEncoded()));
    }

    private Cipher initPrivateDecryptCipher() throws Exception {
        KeyStore ks = KeyStore.getInstance(KEYSTORE_PROVIDER);
        ks.load(null);
        PrivateKey privateKey = (PrivateKey) ks.getKey(KEY_ALIAS, null);
        if (privateKey == null) {
            throw new IllegalStateException("Android Keystore private key missing.");
        }
        Cipher cipher = Cipher.getInstance(RSA_TRANSFORMATION);
        cipher.init(Cipher.DECRYPT_MODE, privateKey, OAEP_PARAM_SPEC);
        return cipher;
    }

    private VaultEnvelope sealEnvelope(String token, PublicKey publicKey) throws Exception {
        byte[] rawAesKey = new byte[AES_KEY_BYTES];
        byte[] plainBytes = token.getBytes(StandardCharsets.UTF_8);
        try {
            new SecureRandom().nextBytes(rawAesKey);
            SecretKeySpec aesKey = new SecretKeySpec(rawAesKey, "AES");

            Cipher aesCipher = Cipher.getInstance(AES_TRANSFORMATION);
            aesCipher.init(Cipher.ENCRYPT_MODE, aesKey);
            byte[] iv = aesCipher.getIV();
            byte[] ciphertext = aesCipher.doFinal(plainBytes);

            Cipher rsaCipher = Cipher.getInstance(RSA_TRANSFORMATION);
            rsaCipher.init(Cipher.ENCRYPT_MODE, publicKey, OAEP_PARAM_SPEC);
            byte[] wrappedKey = rsaCipher.doFinal(rawAesKey);

            return new VaultEnvelope(
                Base64.encodeToString(wrappedKey, Base64.NO_WRAP),
                Base64.encodeToString(iv, Base64.NO_WRAP),
                Base64.encodeToString(ciphertext, Base64.NO_WRAP)
            );
        } finally {
            zeroBytes(rawAesKey);
            zeroBytes(plainBytes);
        }
    }

    private byte[] decryptWithAesGcm(byte[] rawAesKey, String ivB64, String ciphertextB64) throws Exception {
        byte[] iv = Base64.decode(ivB64, Base64.NO_WRAP);
        byte[] ciphertext = Base64.decode(ciphertextB64, Base64.NO_WRAP);
        SecretKeySpec aesKey = new SecretKeySpec(rawAesKey, "AES");
        Cipher aesCipher = Cipher.getInstance(AES_TRANSFORMATION);
        aesCipher.init(Cipher.DECRYPT_MODE, aesKey, new GCMParameterSpec(AES_GCM_TAG_BITS, iv));
        return aesCipher.doFinal(ciphertext);
    }

    private void showBiometricPrompt(
        FragmentActivity activity,
        String title,
        String subtitle,
        String negativeButtonText,
        Cipher decryptCipher,
        BiometricPrompt.AuthenticationCallback callback
    ) {
        activity.runOnUiThread(() -> {
            BiometricPrompt prompt = new BiometricPrompt(
                activity,
                ContextCompat.getMainExecutor(getContext()),
                callback
            );
            BiometricPrompt.PromptInfo promptInfo = new BiometricPrompt.PromptInfo.Builder()
                .setTitle(title)
                .setSubtitle(subtitle)
                .setNegativeButtonText(negativeButtonText)
                .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
                .setConfirmationRequired(false)
                .build();
            prompt.authenticate(promptInfo, new BiometricPrompt.CryptoObject(decryptCipher));
        });
    }

    private static String resolveBiometryLabel(Context context) {
        PackageManager pm = context.getPackageManager();
        if (pm != null) {
            boolean hasFingerprint = pm.hasSystemFeature(PackageManager.FEATURE_FINGERPRINT);
            boolean hasFace = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && pm.hasSystemFeature(PackageManager.FEATURE_FACE);
            if (hasFingerprint && !hasFace) {
                return "Fingerprint";
            }
            if (hasFace && !hasFingerprint) {
                return "Face Unlock";
            }
        }
        return "Biometrics";
    }

    private static String mapBiometricReason(int authStatus) {
        switch (authStatus) {
            case BiometricManager.BIOMETRIC_SUCCESS:
                return null;
            case BiometricManager.BIOMETRIC_ERROR_NO_HARDWARE:
                return "no-hardware";
            case BiometricManager.BIOMETRIC_ERROR_HW_UNAVAILABLE:
                return "hardware-unavailable";
            case BiometricManager.BIOMETRIC_ERROR_NONE_ENROLLED:
                return "none-enrolled-on-device";
            case BiometricManager.BIOMETRIC_ERROR_SECURITY_UPDATE_REQUIRED:
                return "security-update-required";
            default:
                return "unavailable";
        }
    }

    private static String nonEmptyOrDefault(String value, String fallback) {
        return (value != null && !value.trim().isEmpty()) ? value.trim() : fallback;
    }

    private static String safeErrorMessage(Exception ex) {
        String msg = ex.getMessage();
        return (msg != null && !msg.trim().isEmpty()) ? msg : ex.getClass().getSimpleName();
    }

    private static void zeroBytes(byte[] data) {
        if (data != null) {
            Arrays.fill(data, (byte) 0);
        }
    }
}
