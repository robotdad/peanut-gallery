// Resolve before the first paint. System follows OS changes while the page is open.
(() => {
  const key = "gallery.appearance"
  const media = matchMedia("(prefers-color-scheme: dark)")
  let preference = "system"
  function apply(value) {
    preference = ["light","dark"].includes(value) ? value : "system"
    document.documentElement.dataset.theme = preference === "system"
      ? (media.matches ? "dark" : "light") : preference
    const picker = document.getElementById("theme")
    if (picker) picker.value = preference
  }
  try { apply(localStorage.getItem(key)) } catch { apply("system") }
  media.addEventListener("change", () => apply(preference))
  addEventListener("storage", event => {
    if (event.key === key || event.key === null) apply(event.newValue)
  })
  document.addEventListener("DOMContentLoaded", () => {
    // The favicon endpoint falls back to the built-in SVG. Only add custom art once.
    fetch("/brand").then(async response => {
      const image = await response.blob()
      if (!response.ok || image.type !== "image/png") return
      const badge = new Image()
      badge.alt = ""
      badge.className = "personal"
      badge.src = URL.createObjectURL(image)
      try {
        await badge.decode()
        document.querySelector(".logo").append(badge)
      } finally {
        URL.revokeObjectURL(badge.src)
      }
    }).catch(() => { /* Optional artwork never blocks the gallery. */ })
    const picker = document.getElementById("theme")
    picker.value = preference
    picker.onchange = () => {
      apply(picker.value)
      try { localStorage.setItem(key, preference) } catch { /* This tab still works. */ }
    }
  })
})()
