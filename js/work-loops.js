// Startet und stoppt die Loops einer Werkseite. Bei "Bewegung reduzieren" bleiben sie stehen.
(function () {
    const videos = Array.from(document.querySelectorAll('.work-loop video'));
    const button = document.querySelector('.work-loops-toggle');
    if (!videos.length || !button) return;
    let paused = false;
    function set(p) {
        paused = p;
        videos.forEach(v => { if (p) v.pause(); else v.play().catch(() => {}); });
        button.textContent = p ? 'Play loops' : 'Pause loops';
        button.setAttribute('aria-pressed', String(p));
    }
    button.addEventListener('click', () => set(!paused));
    videos.forEach(v => v.addEventListener('click', () => { if (v.paused) v.play().catch(() => {}); else v.pause(); }));
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) set(true);
})();
