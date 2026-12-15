try {
  const saved = localStorage.getItem("theme");
  document.documentElement.dataset.theme = saved === "dark" || (!saved && matchMedia("(prefers-color-scheme: dark)").matches) ? "dark" : "light";
  if (localStorage.getItem("compact") === "true") document.documentElement.classList.add("compact");
} catch { /* Browser storage is optional. */ }
