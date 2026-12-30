import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import ruTranslation from './locales/ru';

// Keep Russian eager for instant first paint; lazy-load Kyrgyz only when needed.
const LOCALE_LOADERS = {
    ky: () => import('./locales/ky'),
};

export const resources = {
    ru: {
        translation: ruTranslation,
    },
};

const pendingLoads = new Map();
let langChangeSeq = 0;

const ensureLocaleBundle = async (lng) => {
    const normalized = lng === 'ky' ? 'ky' : 'ru';
    if (normalized === 'ru' || i18n.hasResourceBundle(normalized, 'translation')) {
        return normalized;
    }
    const loader = LOCALE_LOADERS[normalized];
    if (!loader) {
        return 'ru';
    }
    let promise = pendingLoads.get(normalized);
    if (!promise) {
        promise = loader()
            .then((mod) => {
                const bundle = mod?.default || mod;
                i18n.addResourceBundle(normalized, 'translation', bundle, true, true);
                return normalized;
            })
            .catch(() => 'ru')
            .finally(() => {
                pendingLoads.delete(normalized);
            });
        pendingLoads.set(normalized, promise);
    }
    return promise;
};

let savedLng = 'ru';
try {
    savedLng = localStorage.getItem('i18nextLng') === 'ky' ? 'ky' : 'ru';
} catch (_) {
    // Storage may be unavailable in restricted contexts.
}

const applyDocumentLang = (lng) => {
    if (typeof document !== 'undefined') {
        document.documentElement.lang = lng === 'ky' ? 'ky' : 'ru';
    }
};

i18n.on('languageChanged', applyDocumentLang);

i18n
    .use(initReactI18next)
    .init({
        resources,
        lng: 'ru',
        fallbackLng: 'ru',
        interpolation: {
            escapeValue: false,
        },
    });

const originalChangeLanguage = i18n.changeLanguage.bind(i18n);
i18n.changeLanguage = async (lng, callback) => {
    const target = lng === 'ky' ? 'ky' : 'ru';
    const seq = ++langChangeSeq;
    const loaded = await ensureLocaleBundle(target);
    if (seq !== langChangeSeq) {
        if (typeof callback === 'function') callback(null, i18n.t);
        return i18n.t;
    }
    try {
        localStorage.setItem('i18nextLng', loaded);
    } catch (_) {
        // Storage may be unavailable in restricted contexts.
    }
    return originalChangeLanguage(loaded, callback);
};

applyDocumentLang('ru');
if (savedLng === 'ky') {
    void i18n.changeLanguage('ky');
}

export default i18n;
