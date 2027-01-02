import React, { useEffect, useRef, useState } from 'react';
import { Download, FileText, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useModalFocusTrap } from '../../hooks/useModalFocusTrap';
import { api } from '../../utils/api';
import { exportJsonFile, isNativeApp, openExternalUrl } from '../../utils/platform';

/**
 * Confirmation dialog for irreversible account deletion with focus trap and body scroll lock.
 * @param {{
 *   confirmed: boolean,
 *   deleting: boolean,
 *   error: string,
 *   onToggleConfirm: (checked: boolean) => void,
 *   onClose: () => void,
 *   onConfirm: () => void,
 * }} props
 */
export function DeleteAccountModal({ confirmed, deleting, error, onToggleConfirm, onClose, onConfirm }) {
  const { t } = useTranslation();
  const dialogRef = useRef(null);
  const cancelBtnRef = useRef(null);
  const canCloseRef = useRef(!deleting);

  useEffect(() => {
    canCloseRef.current = !deleting;
  }, [deleting]);

  useModalFocusTrap({
    containerRef: dialogRef,
    onClose,
    canCloseRef,
    initialFocusRef: cancelBtnRef,
  });

  return (
    <div
      className="delete-modal-overlay"
      onClick={() => !deleting && onClose()}
    >
      <div
        ref={dialogRef}
        className="delete-modal-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-account-title"
        aria-describedby="delete-account-desc"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 id="delete-account-title" className="delete-modal-title">
          {t('settings.delete_modal_title')}
        </h3>
        <p id="delete-account-desc" className="delete-modal-desc">
          {t('settings.delete_modal_desc')}
        </p>

        <label className="delete-confirm-checkbox" htmlFor="confirm-delete-account">
          <input
            id="confirm-delete-account"
            type="checkbox"
            checked={confirmed}
            onChange={(e) => onToggleConfirm(e.target.checked)}
            disabled={deleting}
          />
          <span>{t('settings.delete_confirm_checkbox')}</span>
        </label>

        {error && (
          <div className="privacy-feedback is-error" role="alert">
            {error}
          </div>
        )}

        <div className="delete-modal-actions">
          <button
            ref={cancelBtnRef}
            type="button"
            className="delete-cancel-btn"
            onClick={onClose}
            disabled={deleting}
          >
            {t('cancel')}
          </button>
          <button
            type="button"
            className="delete-confirm-btn"
            onClick={onConfirm}
            disabled={!confirmed || deleting}
            aria-busy={deleting}
          >
            {deleting ? t('settings.deleting') : t('settings.delete_confirm_btn')}
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * Privacy policy links, GDPR data export, and optional account deletion workflow.
 * @param {{ onAccountDeleted?: () => void, showDeleteButton?: boolean }} props
 */
export default function PrivacySection({ onAccountDeleted, showDeleteButton = true }) {
  const { t } = useTranslation();
  const [exporting, setExporting] = useState(false);
  const [privacyNotice, setPrivacyNotice] = useState({ type: '', text: '' });
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [deleteConfirmed, setDeleteConfirmed] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');

  const handleExportData = async () => {
    if (exporting) return;
    setExporting(true);
    setPrivacyNotice({ type: '', text: '' });
    try {
      const payload = await api.exportMyData();
      const dateStamp = new Date().toISOString().slice(0, 10);
      await exportJsonFile(`birge-data-export-${dateStamp}.json`, payload);
      setPrivacyNotice({ type: 'success', text: t('settings.export_success') });
    } catch (err) {
      setPrivacyNotice({ type: 'error', text: err?.message || t('settings.export_error') });
    } finally {
      setExporting(false);
    }
  };

  const handleDeleteAccount = async () => {
    if (!deleteConfirmed || deleting) return;
    setDeleting(true);
    setDeleteError('');
    try {
      await api.deleteAccount();
      setShowDeleteModal(false);
      onAccountDeleted?.();
    } catch (err) {
      const msg = err?.status === 409
        ? t('settings.delete_active_trip_error')
        : (err?.message || t('settings.delete_error'));
      setDeleteError(msg);
    } finally {
      setDeleting(false);
    }
  };

  return (
    <>
      <section className="settings-section glass-panel" aria-labelledby="settings-privacy-heading">
        <div className="section-title" id="settings-privacy-heading">
          <FileText size={18} color="var(--primary)" aria-hidden="true" />
          <span>{t('settings.privacy_section')}</span>
        </div>
        <p className="section-desc" style={{ marginTop: 0 }}>
          {t('settings.privacy_desc')}
        </p>
        <div className="privacy-links">
          <span className="privacy-links-intro">{t('settings.privacy_links_intro')}</span>
          <a
            href="/privacy.html"
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => {
              if (isNativeApp()) {
                e.preventDefault();
                void openExternalUrl('/privacy.html', { staticWebPath: true });
              }
            }}
          >
            {t('auth.legal_privacy')}
          </a>
          <a
            href="/terms.html"
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => {
              if (isNativeApp()) {
                e.preventDefault();
                void openExternalUrl('/terms.html', { staticWebPath: true });
              }
            }}
          >
            {t('auth.legal_terms')}
          </a>
        </div>

        <div className="privacy-actions">
          <button
            type="button"
            className="export-data-btn"
            onClick={handleExportData}
            disabled={exporting}
            aria-busy={exporting}
          >
            <Download size={17} aria-hidden="true" />
            <span>{exporting ? t('settings.exporting') : t('settings.export_data')}</span>
          </button>

          {showDeleteButton && (
            <button
              type="button"
              className="delete-account-trigger-btn"
              onClick={() => {
                setDeleteConfirmed(false);
                setDeleteError('');
                setShowDeleteModal(true);
              }}
            >
              <Trash2 size={17} aria-hidden="true" />
              <span>{t('settings.delete_account')}</span>
            </button>
          )}
        </div>

        {privacyNotice.text && (
          <div
            className={`privacy-feedback ${privacyNotice.type === 'success' ? 'is-success' : 'is-error'}`}
            role={privacyNotice.type === 'error' ? 'alert' : 'status'}
          >
            {privacyNotice.text}
          </div>
        )}
      </section>

      {showDeleteModal && (
        <DeleteAccountModal
          confirmed={deleteConfirmed}
          deleting={deleting}
          error={deleteError}
          onToggleConfirm={setDeleteConfirmed}
          onClose={() => setShowDeleteModal(false)}
          onConfirm={handleDeleteAccount}
        />
      )}
    </>
  );
}
