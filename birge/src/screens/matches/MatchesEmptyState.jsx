import React, { useEffect, useRef, useState } from 'react';
import { Clock, MessageCircle, Share2, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import StatePanel from '../../components/StatePanel';
import { localDateStr } from '../../utils/date';
import { copyToClipboardSafely } from '../../utils/platform';

export default function MatchesEmptyState({
  isDriver,
  myTripId,
  driverUnread,
  searchCriteria,
  onOpenDriverInquiry,
  onSaveAndWait,
  onOpenFeed,
  onCancel,
  inquiryModal,
}) {
  const { t } = useTranslation();
  const [shareCopied, setShareCopied] = useState(false);
  const shareTimerRef = useRef(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearTimeout(shareTimerRef.current);
    };
  }, []);

  const handleShareRoute = async () => {
    const shareText = t('matches.share_text', {
      from: searchCriteria?.from || '',
      to: searchCriteria?.to || '',
      date: searchCriteria?.date || localDateStr(),
      time: searchCriteria?.time || '',
    });
    if (typeof navigator !== 'undefined' && typeof navigator.share === 'function') {
      try {
        await navigator.share({ title: 'BIRGE', text: shareText });
        return;
      } catch {
        // Fall back to clipboard when share dialog is dismissed or unavailable.
      }
    }
    const ok = await copyToClipboardSafely(shareText);
    if (ok && mountedRef.current) {
      setShareCopied(true);
      clearTimeout(shareTimerRef.current);
      shareTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setShareCopied(false);
      }, 2500);
    }
  };

  return (
    <div className="matches screen-content">
      {isDriver && myTripId && (
        <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 8 }}>
          <button type="button" onClick={() => onOpenDriverInquiry()} className="matches-cancel">
            <MessageCircle size={14} aria-hidden="true" />
            <span>{t('matches.questions_btn')}</span>
            {driverUnread?.count > 0 && (
              <span className="inquiry-unread-pill">
                {driverUnread.lastSenderName ? `${driverUnread.lastSenderName} (${driverUnread.count})` : driverUnread.count}
              </span>
            )}
          </button>
        </div>
      )}
      <StatePanel
        icon={<Clock size={22} />}
        title={t('matches.empty')}
        text={t('matches.empty_desc')}
        action={(
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'center' }}>
            {typeof onSaveAndWait === 'function' && (
              <button type="button" onClick={onSaveAndWait} className="primary-btn state-panel-action">
                {t('matches.save_and_wait')}
              </button>
            )}
            {typeof onOpenFeed === 'function' && (
              <button type="button" onClick={onOpenFeed} className="secondary-btn state-panel-action">
                {t('matches.open_feed')}
              </button>
            )}
            <button
              type="button"
              className="secondary-btn state-panel-action"
              onClick={handleShareRoute}
            >
              <Share2 size={15} aria-hidden="true" />
              {shareCopied ? t('matches.share_copied') : t('matches.share_route')}
            </button>
            <button type="button" onClick={onCancel} className="secondary-btn state-panel-action">
              <X size={15} aria-hidden="true" />
              {t('matches.cancel_search')}
            </button>
          </div>
        )}
      />
      {inquiryModal}
    </div>
  );
}
