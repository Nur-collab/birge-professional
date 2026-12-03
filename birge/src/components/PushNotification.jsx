import React, { useEffect, useRef, useState } from 'react';
import { Bell } from 'lucide-react';
import './PushNotification.css';

export default function PushNotification({ title, message, show, onClose }) {
    const [animClass, setAnimClass] = useState('slide-out');
    const closeTimerRef = useRef(null);

    useEffect(() => {
        clearTimeout(closeTimerRef.current);
        if (show) {
            setAnimClass('slide-in');
            const timer = setTimeout(() => {
                setAnimClass('slide-out');
                closeTimerRef.current = setTimeout(onClose, 300); // Wait for anim
            }, 4000);
            return () => {
                clearTimeout(timer);
                clearTimeout(closeTimerRef.current);
            };
        }
        return undefined;
    }, [show, onClose]);

    if (!show && animClass === 'slide-out') return null;

    return (
        <div className={`push-notification ${animClass}`} role="status" aria-live="polite" aria-atomic="true">
            <div className="push-icon" aria-hidden="true">
                <Bell size={20} color='var(--on-primary)' />
            </div>
            <div className="push-content">
                <h4>{title}</h4>
                <p>{message}</p>
            </div>

        </div>
    );
}
