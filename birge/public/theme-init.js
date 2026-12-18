(function initBirgeTheme() {
  try {
    var saved = localStorage.getItem('birge_theme');
    var dark = saved
      ? saved === 'dark'
      : window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    if (dark) {
      document.documentElement.setAttribute('data-theme', 'dark');
    }
  } catch (_) {}
})();
