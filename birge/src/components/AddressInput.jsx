import React, { useState, useRef, useEffect, useId } from 'react';
import { MapPin, Navigation } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api, tokenStorage } from '../utils/api';
import { findExactPlaceMatch, normalizePlace } from '../utils/places';

const filterPlaces = (places, query) => {
    const q = normalizePlace(query);
    if (!q) return [];
    const scored = [];
    for (const place of places) {
        const keys = [place.name, ...(place.aliases || [])].map(normalizePlace);
        let score = null;
        for (const key of keys) {
            if (!key || !key.includes(q)) continue;
            const candidate = key.startsWith(q) ? 0 : (key.includes(` ${q}`) ? 1 : 2);
            if (q.length <= 3 && candidate === 2) continue;
            score = score === null ? candidate : Math.min(score, candidate);
        }
        if (score !== null) {
            scored.push({
                score,
                label: place.name,
                lat: place.lat != null ? Number(place.lat) : null,
                lng: place.lng != null ? Number(place.lng) : null,
                source: 'hub_cache',
            });
        }
    }
    scored.sort((a, b) => a.score - b.score || a.label.length - b.label.length || a.label.localeCompare(b.label));
    const seen = new Set();
    const unique = [];
    for (const item of scored) {
        if (seen.has(item.label)) continue;
        seen.add(item.label);
        unique.push({ label: item.label, lat: item.lat, lng: item.lng, source: item.source });
        if (unique.length >= 5) break;
    }
    return unique;
};

const mergeSuggestions = (localItems, remoteItems) => {
    const merged = [];
    const seen = new Set();
    for (const item of [...localItems, ...remoteItems]) {
        const label = String(item?.label || '').trim();
        if (!label || seen.has(label)) continue;
        seen.add(label);
        merged.push({
            label,
            lat: item.lat != null ? Number(item.lat) : null,
            lng: item.lng != null ? Number(item.lng) : null,
            source: item.source || 'remote',
        });
        if (merged.length >= 5) break;
    }
    return merged;
};

export default function AddressInput({
    value,
    onChange,
    onSelectPlace,
    placeholder,
    iconColor = 'var(--primary)',
    name,
    invalid = false,
    describedBy = undefined,
    onGeolocate = null,
    geoLoading = false,
    geoLabel = '',
}) {
    const { t } = useTranslation();
    const [places, setPlaces] = useState([]);
    const [suggestions, setSuggestions] = useState([]);
    const [showDropdown, setShowDropdown] = useState(false);
    const [highlighted, setHighlighted] = useState(-1);
    const inputRef = useRef(null);
    const dropdownRef = useRef(null);
    const pointerDownInDropdownRef = useRef(false);
    const geoTimerRef = useRef(null);
    const geoRequestIdRef = useRef(0);
    const placesRef = useRef(places);
    placesRef.current = places;
    const listId = useId().replace(/:/g, '');
    const optionId = (index) => `${listId}-option-${index}`;

    useEffect(() => {
        return () => {
            clearTimeout(geoTimerRef.current);
            geoRequestIdRef.current += 1;
        };
    }, []);

    useEffect(() => {
        let cancelled = false;
        if (!tokenStorage.get() || typeof api.getPlaces !== 'function') return undefined;
        api.getPlaces()
            .then((rows) => {
                if (!cancelled && Array.isArray(rows)) setPlaces(rows);
            })
            .catch(() => {});
        return () => { cancelled = true; };
    }, []);

    const handleChange = (e) => {
        const val = e.target.value;
        onChange(val);
        onSelectPlace?.(findExactPlaceMatch(places, val));
        setHighlighted(-1);
        clearTimeout(geoTimerRef.current);
        geoRequestIdRef.current += 1;
        if (val.length >= 2) {
            const filtered = filterPlaces(places, val);
            setSuggestions(filtered);
            setShowDropdown(filtered.length > 0);

            if (val.trim().length >= 3 && tokenStorage.get() && typeof api.geocodeAddress === 'function') {
                const requestId = geoRequestIdRef.current;
                geoTimerRef.current = setTimeout(async () => {
                    try {
                        const remote = await api.geocodeAddress(val.trim(), 5);
                        if (requestId !== geoRequestIdRef.current) return;
                        if (!Array.isArray(remote) || remote.length === 0) return;
                        const latestLocal = filterPlaces(placesRef.current, val);
                        const merged = mergeSuggestions(latestLocal, remote);
                        setSuggestions(merged);
                        setShowDropdown(merged.length > 0);
                    } catch {
                        // Offline fallback already displayed.
                    }
                }, 300);
            }
        } else {
            setSuggestions([]);
            setShowDropdown(false);
        }
    };

    const handleSelect = (item) => {
        clearTimeout(geoTimerRef.current);
        geoRequestIdRef.current += 1;
        const label = typeof item === 'string' ? item : item.label;
        onChange(label);
        if (item && typeof item === 'object' && item.lat != null && item.lng != null) {
            onSelectPlace?.({ label, lat: Number(item.lat), lng: Number(item.lng) });
        } else {
            onSelectPlace?.(findExactPlaceMatch(places, label));
        }
        setShowDropdown(false);
        setHighlighted(-1);
        inputRef.current?.blur();
    };

    const handleKeyDown = (e) => {
        if (e.key === 'Escape') {
            setShowDropdown(false);
            setHighlighted(-1);
            return;
        }
        if (!suggestions.length) return;
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            setShowDropdown(true);
            setHighlighted((current) => {
                if (e.key === 'ArrowDown') return current < suggestions.length - 1 ? current + 1 : 0;
                return current > 0 ? current - 1 : suggestions.length - 1;
            });
            return;
        }
        if (e.key === 'Enter' && showDropdown && highlighted >= 0) {
            e.preventDefault();
            handleSelect(suggestions[highlighted]);
        }
    };

    // Закрываем при клике вне
    useEffect(() => {
        const handler = (e) => {
            if (!dropdownRef.current?.contains(e.target) && !inputRef.current?.contains(e.target)) {
                pointerDownInDropdownRef.current = false;
                setShowDropdown(false);
            }
        };
        const resetPointer = () => {
            pointerDownInDropdownRef.current = false;
        };
        document.addEventListener('pointerdown', handler);
        document.addEventListener('pointerup', resetPointer);
        document.addEventListener('pointercancel', resetPointer);
        return () => {
            document.removeEventListener('pointerdown', handler);
            document.removeEventListener('pointerup', resetPointer);
            document.removeEventListener('pointercancel', resetPointer);
        };
    }, []);

    const showGeoRow = typeof onGeolocate === 'function' && (!value || !value.trim());
    const canOpenDropdown = showDropdown && (suggestions.length > 0 || showGeoRow);

    return (
        <div style={{ position: 'relative', flex: 1 }}>
            <MapPin
                size={18}
                style={{
                    position: 'absolute', left: 11, top: '50%',
                    transform: 'translateY(-50%)', color: iconColor, pointerEvents: 'none', zIndex: 1
                }}
            />
            <input
                ref={inputRef}
                type="text"
                name={name}
                value={value}
                onChange={handleChange}
                onKeyDown={handleKeyDown}
                onFocus={() => {
                    if (suggestions.length > 0 || showGeoRow) setShowDropdown(true);
                }}
                role="combobox"
                aria-autocomplete="list"
                aria-expanded={canOpenDropdown}
                aria-controls={canOpenDropdown ? listId : undefined}
                aria-activedescendant={canOpenDropdown && highlighted >= 0 ? optionId(highlighted) : undefined}
                aria-label={placeholder || t('address.default_aria')}
                aria-invalid={invalid ? 'true' : 'false'}
                aria-describedby={describedBy}
                placeholder={placeholder}
                autoComplete="off"
                style={{
                    width: '100%',
                    padding: '13px 10px 13px 36px',
                    border: '1px solid var(--border-subtle)',
                    borderRadius: '12px',
                    fontSize: '1rem',
                    background: 'var(--bg-card)',
                    color: 'var(--text-main)',
                    outline: 'none',
                    transition: 'border-color 0.2s, background-color 0.2s',
                    boxSizing: 'border-box',
                }}
                onFocusCapture={(e) => { e.target.style.borderColor = iconColor; }}
                onBlur={(e) => {
                    e.target.style.borderColor = 'var(--border-subtle)';
                    // Guard against iOS Safari/WKWebView firing blur before synthesized click on dropdown options.
                    if (pointerDownInDropdownRef.current || dropdownRef.current?.contains(e.relatedTarget)) {
                        return;
                    }
                    setShowDropdown(false);
                }}
            />

            {canOpenDropdown && (
                <div
                    ref={dropdownRef}
                    id={listId}
                    role="listbox"
                    aria-label={t('address.suggestions_aria')}
                    style={{
                        position: 'absolute',
                        top: '100%',
                        left: 0,
                        right: 0,
                        maxHeight: '220px',
                        overflowY: 'auto',
                        WebkitOverflowScrolling: 'touch',
                        background: 'var(--bg-card)',
                        border: '1px solid var(--border-subtle)',
                        borderRadius: '14px',
                        boxShadow: 'var(--floating-shadow)',
                        zIndex: 999,
                        marginTop: '4px',
                    }}
                >
                    {showGeoRow && (
                        <button
                            type="button"
                            role="option"
                            tabIndex={-1}
                            aria-selected={false}
                            disabled={geoLoading}
                            onMouseDown={(e) => {
                                e.preventDefault();
                                pointerDownInDropdownRef.current = true;
                            }}
                            onPointerDown={() => {
                                pointerDownInDropdownRef.current = true;
                            }}
                            onClick={() => {
                                pointerDownInDropdownRef.current = false;
                                setShowDropdown(false);
                                inputRef.current?.blur();
                                onGeolocate();
                            }}
                            style={{
                                display: 'flex',
                                alignItems: 'center',
                                gap: '10px',
                                width: '100%',
                                minHeight: '44px',
                                padding: '11px 14px',
                                border: 'none',
                                background: 'transparent',
                                textAlign: 'left',
                                cursor: geoLoading ? 'wait' : 'pointer',
                                fontSize: '0.9rem',
                                fontWeight: 600,
                                color: 'var(--primary)',
                                borderBottom: suggestions.length > 0 ? '1px solid var(--border-subtle)' : 'none',
                            }}
                        >
                            <Navigation size={15} className={geoLoading ? 'spin' : ''} aria-hidden="true" />
                            <span>{geoLabel || t('map_picker.my_location')}</span>
                        </button>
                    )}
                    {suggestions.map((item, i) => (
                        <button
                            key={item.label}
                            id={optionId(i)}
                            type="button"
                            role="option"
                            tabIndex={-1}
                            aria-selected={highlighted === i}
                            onMouseDown={(e) => {
                                e.preventDefault();
                                pointerDownInDropdownRef.current = true;
                            }}
                            onPointerDown={() => {
                                pointerDownInDropdownRef.current = true;
                            }}
                            onClick={() => {
                                pointerDownInDropdownRef.current = false;
                                handleSelect(item);
                            }}
                            onMouseEnter={() => setHighlighted(i)}
                            onMouseLeave={() => setHighlighted(-1)}
                            style={{
                                display: 'flex',
                                alignItems: 'center',
                                gap: '10px',
                                width: '100%',
                                minHeight: '44px',
                                padding: '11px 14px',
                                border: 'none',
                                background: highlighted === i ? 'var(--bg-subtle)' : 'transparent',
                                textAlign: 'left',
                                cursor: 'pointer',
                                fontSize: '0.9rem',
                                color: 'var(--text-main)',
                                transition: 'background 0.15s',
                                borderBottom: i < suggestions.length - 1 ? '1px solid var(--border-subtle)' : 'none',
                            }}
                        >
                            <MapPin size={14} color={iconColor} />
                            {item.label}
                        </button>
                    ))}
                </div>
            )}
        </div>
    );
}
