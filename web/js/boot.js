window.KEEN_V = '__V__';
if ('serviceWorker' in navigator) {
  const hadController = !!navigator.serviceWorker.controller;  // a first install must not reload the page
  navigator.serviceWorker.register('/sw.js').catch(() => {});
  let reloaded = false;
  navigator.serviceWorker.addEventListener('controllerchange', () => { if (hadController && !reloaded) { reloaded = true; location.reload(); } });
}
