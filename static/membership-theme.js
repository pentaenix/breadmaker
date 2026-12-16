try {
    const theme = localStorage.getItem('breadmaker-theme');
    if (['light', 'dusk', 'dark'].includes(theme)) {
        document.documentElement.dataset.theme = theme;
    }
} catch {
    // The account stylesheet defaults to light when storage is unavailable.
}
