const operation = document.querySelector("#movement-type");
const roles = new Map([
  ["#source-field", ["issue", "transfer"]],
  ["#destination-field", ["receipt", "transfer"]],
]);

function updateRoute() {
  for (const [selector, kinds] of roles) {
    const field = document.querySelector(selector);
    const enabled = kinds.includes(operation.value);
    field.hidden = !enabled;
    field.querySelector("select").disabled = !enabled;
  }
}

const items = document.querySelector("#lines");
const template = document.querySelector("#line-template");
document.querySelector("#add-line").addEventListener("click", () => {
  const item = template.content.cloneNode(true);
  const control = item.querySelector("select");
  items.append(item);
  control.focus();
});
items.addEventListener("click", (event) => {
  const button = event.target.closest(".remove-line");
  if (!button) return;
  const row = button.closest("tr");
  if (items.rows.length > 1) {
    const next = row.nextElementSibling || row.previousElementSibling;
    row.remove();
    next.querySelector("select").focus();
  } else {
    row.querySelector("select").value = "";
    row.querySelector("input").value = "";
    row.querySelector("select").focus();
  }
});
operation.addEventListener("change", updateRoute);
updateRoute();
document.documentElement.classList.add("has-js");
