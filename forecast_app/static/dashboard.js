
// ---------- nút "Chức năng" ----------
(function () {
  const btn = $("toolsBtn");
  const menu = $("toolsMenu");
  if (!btn || !menu) return;
  const setOpen = (open) => {
    menu.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
  };
  btn.addEventListener("click", (e) => { e.stopPropagation(); setOpen(menu.hidden); });
  document.addEventListener("click", (e) => { if (!menu.hidden && !menu.contains(e.target)) setOpen(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !menu.hidden) { setOpen(false); btn.focus(); } });
  // "Cách hoạt động" ở phần mở đầu: mở luôn mục chi tiết
  const about = $("introAbout");
  if (about) about.addEventListener("click", () => { const d = $("about"); if (d) d.open = true; });
})();
