const rounds = [
  {
    clip: "car", level: "Easy", film: "Repo Man",
    choices: ["Repo Man", "After Hours", "Night on Earth"],
    description: "Two men in a car. The caption reads “No Christians, either.”"
  },
  {
    clip: "fork", level: "Medium", film: "Dirty Rotten Scoundrels",
    choices: ["Trading Places", "Dirty Rotten Scoundrels", "The Jerk"],
    description: "A warning about a cork, then a man in an eyepatch fiddles with his fork."
  },
  {
    clip: "overhead", level: "Medium", film: "Being John Malkovich",
    choices: ["Brazil", "Office Space", "Being John Malkovich"],
    description: "Two men duck beneath a low ceiling. One explains the low overhead."
  },
  {
    clip: "doorstep", level: "Hard", film: "Schizopolis",
    choices: ["Slacker", "The Daytrippers", "Schizopolis"],
    description: "A man in orange calls at the door. “Nose army. Um, nose army.”"
  },
  {
    clip: "kaiji", level: "Bonus", film: "Kaiji 2", remix: true,
    choices: ["Animal World", "Kaiji 2", "Battle Royale"],
    description: "A man reacts in front of flashing machines. Our caption reads IT saw the dependency tree."
  }
];
const byId = id => document.getElementById(id);
const video = byId("clue");
let round = 0;
let score = 0;
let answered = false;

function showRound() {
  const clue = rounds[round];
  answered = false;
  byId("round").textContent = `Round ${round + 1} of ${rounds.length}`;
  byId("difficulty").textContent = clue.level;
  byId("caption-kind").textContent = clue.remix ? "Our caption. Guess from the footage." : "Original dialogue";
  video.poster = "assets/" + clue.clip + ".jpg";
  video.src = "assets/" + clue.clip + ".mp4";
  video.setAttribute("aria-label", clue.description);
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) video.play().catch(() => {});
  byId("after").hidden = true;
  byId("verdict").textContent = "";
  byId("answers").replaceChildren();
  for (const film of clue.choices) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = film;
    button.onclick = () => answer(film);
    byId("answers").append(button);
  }
}

function answer(guess) {
  if (answered) return;
  answered = true;
  const clue = rounds[round];
  const right = guess === clue.film;
  if (right) score++;
  const last = round === rounds.length - 1;
  for (const button of byId("answers").children) {
    button.disabled = true;
    if (button.textContent === clue.film) button.classList.add("correct");
  }
  byId("verdict").textContent = (right ? "You got it! " : "That was ") + clue.film + "." +
    (last ? ` Final score: ${score} of ${rounds.length}.` : "");
  byId("keep").href = "assets/" + clue.clip + ".gif";
  byId("next").textContent = last ? "Play again" : "Next clip →";
  byId("after").hidden = false;
  byId("next").focus({preventScroll: true});
}
byId("next").onclick = () => {
  round = (round + 1) % rounds.length;
  if (round === 0) score = 0;
  showRound();
  byId("answers").firstElementChild.focus({preventScroll: true});
};
showRound();
