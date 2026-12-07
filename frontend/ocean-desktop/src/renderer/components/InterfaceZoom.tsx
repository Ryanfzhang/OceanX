import {useCallback, useLayoutEffect, useState} from 'react';
import type {DesktopZoom} from '../../shared/bridge.js';
import {useUiLanguage} from '../i18n.js';

const ZOOM_KEY = 'oceanx.interface-zoom-percent.v1';
const PRESETS = [75, 90, 100, 110, 125, 150];
const MIN = PRESETS[0];
const MAX = PRESETS[PRESETS.length - 1];

function savedPercent(): number {
  try {
    const value = Number(localStorage.getItem(ZOOM_KEY));
    if (value >= MIN && value <= MAX) return value;
  } catch { /* Preferences may be unavailable. */ }
  return 100;
}

export function InterfaceZoom({zoom}: {zoom: DesktopZoom}): React.JSX.Element {
  const {text} = useUiLanguage();
  const [percent, setPercent] = useState(savedPercent);
  const apply = useCallback((value: number) => {
    const bounded = Math.min(MAX, Math.max(MIN, value));
    if (Math.abs(zoom.getZoomFactor() * 100 - bounded) > 0.001) zoom.setZoomFactor(bounded / 100);
    setPercent(Math.round(bounded));
    try { localStorage.setItem(ZOOM_KEY, String(Math.round(bounded))); } catch { /* Zoom still applies for this session. */ }
  }, [zoom]);

  useLayoutEffect(() => {
    apply(savedPercent());
    // Chromium delivers trackpad pinches as Ctrl-wheel events. Interactive plots handle their own gestures.
    const pinch = (event: WheelEvent) => {
      if (!event.ctrlKey || !event.deltaY || event.defaultPrevented) return;
      if (event.target instanceof Element && event.target.closest('.spatial-map-canvas, .scientific-panel-canvas')) return;
      event.preventDefault();
      const unit = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? 16
        : event.deltaMode === WheelEvent.DOM_DELTA_PAGE ? window.innerHeight : 1;
      apply(zoom.getZoomFactor() * 100 * Math.exp(-event.deltaY * unit / 100));
    };
    // Electron's View menu and its shortcuts can also change the page zoom.
    const sync = () => apply(zoom.getZoomFactor() * 100);
    window.addEventListener('wheel', pinch, {passive: false});
    window.addEventListener('resize', sync);
    return () => {
      window.removeEventListener('wheel', pinch);
      window.removeEventListener('resize', sync);
    };
  }, [apply, zoom]);

  const label = text('Interface zoom', '界面缩放');
  const choices = PRESETS.includes(percent) ? PRESETS : [...PRESETS, percent].sort((a, b) => a - b);
  return <select className="interface-zoom" aria-label={label} title={label} value={percent}
    onChange={(event) => apply(Number(event.target.value))}>
    {choices.map((value) => <option key={value} value={value}>{value}%</option>)}
  </select>;
}
