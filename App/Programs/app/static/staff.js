// The same file in every staff tool: the menu on a phone, and lists that turn into lines there. Every page also works without it.
document.documentElement.classList.add("script");
{
  const menu = document.querySelector(".menu"), open = document.querySelector("#open");
  if (menu && open) open.addEventListener("click", () => open.setAttribute("aria-expanded", menu.classList.toggle("show")));
  // Each cell gets the name of its column, which a phone shows in front of it. A table with the class "short" stays a table
  document.querySelectorAll("table.list:not(.stack):not(.short)").forEach(table => {
    const names = [...table.querySelectorAll("thead th")].map(one => one.textContent);
    table.querySelectorAll("tbody tr").forEach(row => [...row.cells].forEach((cell, at) => {
      if (!cell.textContent.trim() && !cell.children.length) { cell.textContent = ""; return; }
      const box = document.createElement("div");
      box.append(...cell.childNodes);
      cell.append(box);
      cell.dataset.name = names[at] || "";
    }));
    table.classList.add("stack");
  });
}
