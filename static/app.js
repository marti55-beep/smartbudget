const root = document.documentElement;
document.getElementById('motyw').addEventListener('click', () => {
  const t = root.dataset.bsTheme === 'dark' ? 'light' : 'dark';
  try { localStorage.setItem('motyw', t); } catch (e) {}
  root.dataset.bsTheme = t;
  location.reload();
});
if (window.Chart) {
  Chart.defaults.color = getComputedStyle(document.body).color;
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.borderColor = 'rgba(128,128,128,.2)';
}
function wykres(id, type, labels, datasets, options) {
  const el = document.getElementById(id);
  if (el && window.Chart) new Chart(el, {type, data: {labels, datasets}, options: options || {}});
}
