# Add project specific ProGuard rules here.
# Keep Capacitor custom plugin classes and @PluginMethod entrypoints under R8 minification.
-keep class com.phedron.orderhub.BiometricVaultPlugin { *; }
-keepclassmembers class com.phedron.orderhub.BiometricVaultPlugin {
    @com.getcapacitor.PluginMethod <methods>;
}
-keep @com.getcapacitor.annotation.CapacitorPlugin class * { *; }
