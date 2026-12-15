// Small progressive enhancements. Every page still works with JavaScript off:
// the menu is always visible, shelves scroll by touch/trackpad, and delete
// forms submit without a confirmation prompt.

// Mobile menu toggle.
const toggle = document.querySelector(".nav-toggle");
const nav = document.getElementById("site-nav");
if (toggle && nav) {
  toggle.addEventListener("click", () => {
    const open = nav.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
  });
}

// Ask for confirmation before destructive actions (forms with data-confirm).
document.querySelectorAll("form[data-confirm]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
});

// Shelf arrows: scroll a row by most of its visible width, and hide an arrow
// when there is nothing more to scroll in that direction.
document.querySelectorAll(".shelf-body").forEach((body) => {
  const track = body.querySelector(".shelf-track");
  const prev = body.querySelector(".shelf-prev");
  const next = body.querySelector(".shelf-next");
  if (!track || !prev || !next) return;
  const update = () => {
    const max = track.scrollWidth - track.clientWidth - 2;
    prev.hidden = track.scrollLeft <= 2;
    next.hidden = track.scrollLeft >= max;
  };
  const step = (dir) => track.scrollBy({ left: dir * track.clientWidth * 0.85, behavior: "smooth" });
  prev.addEventListener("click", () => step(-1));
  next.addEventListener("click", () => step(1));
  track.addEventListener("scroll", update, { passive: true });
  window.addEventListener("resize", update);
  update();
});

// Move keyboard/screen-reader focus to the error summary after a failed submit.
const summary = document.querySelector(".error-summary[tabindex]");
if (summary) summary.focus();
