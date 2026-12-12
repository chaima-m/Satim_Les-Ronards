import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'com.satim.supervision',
  appName: 'SATIM',
  webDir: 'android-web',
  // The Android build packages the same client bundle used by the web app.
  server: { cleartext: true, androidScheme: 'http' },
};

export default config;
