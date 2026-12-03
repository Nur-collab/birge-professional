export {};

declare global {
  interface Window {
    __BIRGE_FORCE_WEBGL_MAP__?: boolean;
    Capacitor?: {
      getPlatform?: () => string;
      isNativePlatform?: () => boolean;
      Plugins?: Record<string, any>;
    };
    google?: any;
    AppleID?: any;
    webkitAudioContext?: typeof AudioContext;
  }

  interface Navigator {
    standalone?: boolean;
  }
}
