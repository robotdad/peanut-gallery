const descriptions = {
  "wait-what": "An orange tabby caught in the act, captioned Wait, what?",
  "five-more-minutes": "A sleepy fried egg, captioned Five more minutes.",
  "im-out": "A flying saucer, captioned I’m out."
};
const image = document.querySelector("#scene");
const playback = document.querySelector("#playback");
const choices = document.querySelectorAll("[data-key]");
let selected = "wait-what";
let playing = !matchMedia("(prefers-reduced-motion: reduce)").matches;

function showSticker() {
  const path = "assets/" + selected;
  image.alt = descriptions[selected];
  image.src = path + (playing ? ".gif" : ".png");
  document.querySelector("#download").href = path + ".gif";
  playback.textContent = playing ? "Pause" : "Play";
  for (const button of choices) {
    button.setAttribute("aria-pressed", String(button.dataset.key === selected));
  }
}
for (const button of choices) {
  button.addEventListener("click", () => {
    selected = button.dataset.key;
    showSticker();
  });
}
playback.addEventListener("click", () => {
  playing = !playing;
  showSticker();
});
showSticker();
document.querySelector("#controls").hidden = false;
