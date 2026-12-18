import { useCallback, useState } from 'react';
import { showSystemNotificationSafely } from '../utils/platform';

export default function useNotifications() {
  const [notification, setNotification] = useState({ show: false, title: '', message: '', variant: 'info' });

  const showNotification = useCallback((title, message, variant = 'info') => {
    setNotification({ show: true, title, message, variant });
    showSystemNotificationSafely(title, { body: message });
  }, []);

  const closeNotification = useCallback(() => {
    setNotification((prev) => ({ ...prev, show: false }));
  }, []);

  return { notification, showNotification, closeNotification };
}
