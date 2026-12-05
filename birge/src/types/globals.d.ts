export {};

declare global {
  interface Window {
    __BIRGE_FORCE_WEBGL_MAP__?: boolean;
    Capacitor?: {
      getPlatform?: () => string;
      isNativePlatform?: () => boolean;
      Plugins?: Record<string, any> & {
        BirgeSecureStorage?: {
          get: (opts: { key: string }) => Promise<{ value: string | null }>;
          set: (opts: { key: string; value: string }) => Promise<void>;
          remove: (opts: { key: string }) => Promise<void>;
        };
      };
    };
    google?: any;
    AppleID?: any;
    webkitAudioContext?: typeof AudioContext;
  }

  interface Navigator {
    standalone?: boolean;
  }
}
