// "Show" and "Hide" beside the password. Without JavaScript the button stays hidden, and signing in works all the same.
const show = document.getElementById("show"), box = document.getElementById("password");
show.hidden = false;
show.addEventListener("click", () => {
  const hidden = box.type === "password";
  box.type = hidden ? "text" : "password";
  show.textContent = hidden ? "Hide" : "Show";
  box.focus();
});
