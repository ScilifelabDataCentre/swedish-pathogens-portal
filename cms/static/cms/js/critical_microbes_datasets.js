/**
 * Filter buttons for the available datasets table on the CRITICAL Microbes dashboard.
 *
 * - "All" / "None" tick or untick every box in their group.
 * - "Reset" ticks every box and clears the search.
 *
 * Expects the table controls (#data-table-available-datasets-controls) holding the search input,
 * a data-reset button and role="group" elements with data-tick buttons and checkboxes.
 */
(function () {
    "use strict";

    const controls = document.getElementById("data-table-available-datasets-controls");
    if (!controls) {
        return;
    }
    const content = document.getElementById("data-table-available-datasets-content");

    // Set the boxes to `checked` and return whether any changed.
    const setBoxes = (boxes, checked) => {
        let changed = false;
        boxes.forEach((box) => {
            if (box.checked !== checked) {
                box.checked = checked;
                changed = true;
            }
        });
        return changed;
    };
    
    controls.addEventListener("click", (event) => {
        const button = event.target.closest("[data-tick], [data-reset]");
        if (!button) {
            return;
        }
        let changed;
        if (button.hasAttribute("data-reset")) {
            changed = setBoxes(controls.querySelectorAll("input[type=checkbox]"), true);
            const search = controls.querySelector("input[type=search]");
            if (search.value) {
                search.value = "";
                changed = true;
            }
        } else {
            const boxes = button.closest("[role=group]").querySelectorAll("input[type=checkbox]");
            changed = setBoxes(boxes, button.dataset.tick === "all");
        }
        if (changed) {
            controls.dispatchEvent(new Event("input"));
        }
    });

    controls.addEventListener("htmx:beforeRequest", (event) => {
        const ticked = (name) => controls.querySelector(`input[name=${name}]:checked`);
        if (!ticked("provider") || !ticked("category")) {
            event.preventDefault();
            content.innerHTML =
                '<p class="py-12 text-center text-error">You must select at least one provider and one category.</p>';
        }
    });
})();
