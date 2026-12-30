import { useState, useEffect, useRef } from 'react';
import { WifiOff, CheckCircle2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import './OfflineIndicator.css';

/**
 * OfflineIndicator — показывает toast-баннер когда пропадает интернет.
 * Слушает браузерные события `online` / `offline`.
 * Появляется снизу над навигацией с плавной анимацией.
 */
export default function OfflineIndicator() {
  const { t } = useTranslation();
  const [isOnline, setIsOnline] = useState(() =>
    typeof navigator !== 'undefined' ? navigator.onLine : true
  );
  const [visible, setVisible] = useState(() =>
    typeof navigator !== 'undefined' ? !navigator.onLine : false
  );
  const hideTimerRef = useRef(null);

  useEffect(() => {
    const handleOnline = () => {
      clearTimeout(hideTimerRef.current);
      setIsOnline(true);
      // Показываем "Снова в сети" на 2 сек, затем скрываем
      setVisible(true);
      hideTimerRef.current = setTimeout(() => setVisible(false), 2000);
    };

    const handleOffline = () => {
      clearTimeout(hideTimerRef.current);
      setIsOnline(false);
      setVisible(true);
    };

    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);

    return () => {
      clearTimeout(hideTimerRef.current);
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
    };
  }, []);

  if (!visible) return null;

  return (
    <>
      <div
        role="alert"
        aria-live="polite"
        style={{
          position: 'fixed',
          bottom: 'calc(108px + env(safe-area-inset-bottom, 0px))',
          left: '50%',
          transform: 'translateX(-50%)',
          zIndex: 9999,
          display: 'flex',
          alignItems: 'center',
          gap: 10,
          padding: '10px 20px',
          borderRadius: 50,
          background: isOnline
            ? 'linear-gradient(135deg, var(--primary), var(--primary-hover))'
            : 'var(--text-main)',
          color: 'var(--on-primary)',
          fontSize: '0.88rem',
          fontWeight: 600,
          boxShadow: '0 4px 24px var(--shadow-medium)',
          whiteSpace: 'nowrap',
          animation: 'offline-slide-up 0.3s ease',
          fontFamily: 'inherit',
        }}
      >
        {isOnline ? (
          <>
            <CheckCircle2 size={16} aria-hidden="true" />
            <span>{t('common.online_restored')}</span>
          </>
        ) : (
          <>
            <WifiOff size={16} aria-hidden="true" />
            <span>{t('common.no_internet')}</span>
          </>
        )}
      </div>

    </>
  );
}
