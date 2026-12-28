// Loops einer Werkseite: laufen, sobald sie im Bild sind, und zeigen die Runde an.
// Bei "Bewegung reduzieren" bleiben sie stehen, bis man sie startet.
(function () {
    const videos = Array.from(document.querySelectorAll('.work-loop video'));
    const button = document.querySelector('.work-loops-toggle');
    if (!videos.length || !button) return;
    // 5 Bilder pro Sekunde: Startfoto (5 Bilder), Runde 1-24 einzeln, dann jede vierte bis 100
    const FPS = 5;
    function round(t) {
        const f = Math.floor(t * FPS + 0.01);
        if (f < 5) return 'start photo';
        const r = f - 4;
        return 'round ' + (r <= 24 ? r : Math.min(100, 24 + (r - 24) * 4)) + ' / 100';
    }
    const visible = new Set();
    let paused = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const start = v => { v.play().catch(() => {}); };
    function label() {
        button.textContent = paused ? 'Play loops' : 'Pause loops';
        button.setAttribute('aria-pressed', String(paused));
    }
    videos.forEach(v => {
        const out = v.parentElement.querySelector('.work-loop-round');
        v.addEventListener('timeupdate', () => { out.textContent = round(v.currentTime); });
        v.addEventListener('click', () => { if (v.paused) start(v); else v.pause(); });
    });
    const seen = new IntersectionObserver(entries => entries.forEach(e => {
        if (e.isIntersecting) { visible.add(e.target); if (!paused) start(e.target); }
        else { visible.delete(e.target); e.target.pause(); }
    }), { rootMargin: '150px 0px' });
    videos.forEach(v => seen.observe(v));
    button.addEventListener('click', () => {
        paused = !paused;
        visible.forEach(v => { if (paused) v.pause(); else start(v); });
        label();
    });
    label();
})();
