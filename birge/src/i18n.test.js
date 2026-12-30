import { afterEach, describe, expect, it } from 'vitest';
import i18n from './i18n';
import ruTranslation from './locales/ru';
import kyTranslation from './locales/ky';

describe('i18n dictionaries and language switching', () => {
    afterEach(async () => {
        await i18n.changeLanguage('ru');
    });

    it('keeps identical non-empty key sets across ru and ky translations', () => {
        const ruKeys = Object.keys(ruTranslation).sort();
        const kyKeys = Object.keys(kyTranslation).sort();

        expect(kyKeys).toEqual(ruKeys);

        for (const key of ruKeys) {
            if (key === 'review.rating.0') continue;
            expect(ruTranslation[key], `Empty ru translation for ${key}`).toBeTruthy();
            expect(kyTranslation[key], `Empty ky translation for ${key}`).toBeTruthy();
        }
        expect(kyTranslation['review.ok']).not.toBe(kyTranslation['review.good']);
    });

    it('lazy-loads ky bundle, persists choice, and updates <html lang> when switching between ru and ky', async () => {
        await i18n.changeLanguage('ky');
        expect(document.documentElement.lang).toBe('ky');
        expect(localStorage.getItem('i18nextLng')).toBe('ky');
        expect(i18n.t('dash.find_driver')).toBe('Айдоочу табуу');

        await i18n.changeLanguage('ru');
        expect(document.documentElement.lang).toBe('ru');
        expect(localStorage.getItem('i18nextLng')).toBe('ru');
    });
});
