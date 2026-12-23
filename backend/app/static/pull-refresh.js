// Один жест на дашборде запускает тот же сбор, что и кнопка на компьютере.
function enablePullRefresh(dashboard) {
    if (!navigator.maxTouchPoints) return;
    const mobile = matchMedia('(pointer: coarse) and (max-width: 940px)');
    const threshold = 80;
    let start = null;

    function reset() {
        start = null;
        dashboard.pull = 0;
        document.removeEventListener('touchmove', move);
    }

    function begin(event) {
        reset();
        if (!mobile.matches || dashboard.loading || window.scrollY > 0 ||
            event.touches.length !== 1 || window.visualViewport?.scale > 1 ||
            document.querySelector('nav.open') ||
            event.target.closest('button, input, select, textarea, .table-wrap')) return;

        start = event.touches[0];
        // Блокировать прокрутку можно только для жеста, начавшегося наверху.
        document.addEventListener('touchmove', move, { passive: false });
    }

    function move(event) {
        if (!event.cancelable || event.touches.length !== 1 || window.scrollY > 0) return reset();
        const touch = event.touches[0];
        const dy = touch.clientY - start.clientY;
        if (dy <= Math.abs(touch.clientX - start.clientX)) return reset();
        event.preventDefault();
        dashboard.pull = Math.min(dy / threshold, 1);
    }

    function release() {
        const ready = dashboard.pull === 1;
        reset();
        if (ready) dashboard.fetchStarLine();
    }

    function syncMode() {
        reset();
        document.documentElement.classList.toggle('pull-enabled', mobile.matches);
    }

    mobile.addEventListener('change', syncMode);
    document.addEventListener('touchstart', begin, { passive: true });
    document.addEventListener('touchend', release);
    document.addEventListener('touchcancel', reset);
    syncMode();
}
