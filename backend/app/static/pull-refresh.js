// Один жест на дашборде запускает тот же сбор, что и кнопка на компьютере.
function enablePullRefresh(dashboard) {
    const mobile = matchMedia('(pointer: coarse) and (max-width: 940px)');
    const threshold = 80;
    const atTop = () => window.scrollY <= 1;
    let start = null;

    function reset() {
        start = null;
        dashboard.pull = 0;
    }

    function begin(event) {
        reset();
        if (!mobile.matches || dashboard.loading || !atTop() ||
            event.touches.length !== 1 || window.visualViewport?.scale > 1.01 ||
            document.querySelector('nav.open') ||
            event.target.closest?.('button, input, select, textarea, .table-wrap, .bottom-nav')) return;

        const { clientX, clientY } = event.touches[0];
        start = { clientX, clientY };
    }

    function move(event) {
        if (!start) return;
        if (event.touches.length !== 1 || !atTop()) return reset();
        const touch = event.touches[0];
        const dx = Math.abs(touch.clientX - start.clientX);
        const dy = touch.clientY - start.clientY;
        // Первые несколько пикселей ещё не определяют направление жеста.
        if (Math.max(dx, Math.abs(dy)) < 6) {
            dashboard.pull = 0;
            return;
        }
        if (dy <= dx) return reset();
        if (event.cancelable) event.preventDefault();
        dashboard.pull = Math.min(dy / threshold, 1);
    }

    function release() {
        const ready = dashboard.pull === 1;
        reset();
        if (ready) dashboard.fetchStarLine();
    }

    function syncMode() {
        reset();
        // В WebKit обработчик должен быть готов до первого касания.
        if (mobile.matches) document.addEventListener('touchmove', move, { passive: false });
        else document.removeEventListener('touchmove', move);
        document.documentElement.classList.toggle('pull-enabled', mobile.matches);
    }

    mobile.addEventListener('change', syncMode);
    document.addEventListener('touchstart', begin, { passive: true });
    document.addEventListener('touchend', release);
    document.addEventListener('touchcancel', reset);
    syncMode();
}
